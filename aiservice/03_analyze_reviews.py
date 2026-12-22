"""Stage 3: Batch inference on store_info1.json with fine-tuned KcELECTRA."""
# ============================================================================
# [3단계: JSON 일괄 추론] 03_analyze_reviews.py
# - 역할: fineTuningKc_2.py로 학습·저장한 KcELECTRA 모델(./kcelectra-base-v2022)로
#         store_info1.json 내 리뷰를 일괄 추론하고 매장별 속성 요약 리포트를 생성합니다.
# - 필요 패키지: pip install numpy pandas tqdm transformers torch
# ============================================================================

import argparse
import hashlib
import json
import os
import random
import re
import sys
from collections import defaultdict
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from tqdm import tqdm
from transformers import AutoTokenizer, ElectraConfig, ElectraModel

DEFAULT_MODEL_NAME = "beomi/KcELECTRA-base-v2022"
DEFAULT_MODEL_DIR = "./kcelectra-base-v2022"
DEFAULT_INPUT_JSON = "store_info1.json"
DEFAULT_OUTPUT_DIR = "outputs/analysis"
DEFAULT_MAX_LEN = 256
TEXT_VALID_PATTERN = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9]")


# ==========================================
# 유틸리티 함수
# ==========================================
def set_seed(seed: int = 42) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def get_compute_device() -> torch.device:
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def supports_native_bf16(device: torch.device) -> bool:
    if device.type != "cuda":
        return False
    return hasattr(torch.cuda, "is_bf16_supported") and torch.cuda.is_bf16_supported()


def load_json(path: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except UnicodeDecodeError:
        with open(path, "r", encoding="cp949") as f:
            return json.load(f)


def save_json(path: str, data: Any) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def is_valid_review_text(raw_text: Any, skip_symbol_only: bool = True) -> Tuple[bool, str]:
    if raw_text is None:
        return False, ""
    text = str(raw_text).strip()
    if not text or text == "NoneData":
        return False, ""
    if skip_symbol_only and not TEXT_VALID_PATTERN.search(text):
        return False, ""
    return True, text


# ==========================================
# fineTuningKc_2.py와 동일한 Multi-Head 모델 정의
# ==========================================
class KcElectraMultiAspectClassifier(nn.Module):
    def __init__(self, model_config: ElectraConfig, num_classes_map: Dict[str, int], dropout_rate: float = 0.2):
        super().__init__()
        self.config = model_config
        # best_model.pt에 백본(electra) + 헤드(heads) 전체 가중치가 들어 있으므로 구조만 생성
        self.electra = ElectraModel(self.config)
        self.dropout = nn.Dropout(dropout_rate)
        self.heads = nn.ModuleDict(
            {
                col: nn.Linear(self.config.hidden_size, num_classes)
                for col, num_classes in num_classes_map.items()
            }
        )

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> Dict[str, torch.Tensor]:
        outputs = self.electra(input_ids=input_ids, attention_mask=attention_mask)
        cls_output = self.dropout(outputs.last_hidden_state[:, 0, :])
        logits = {col: head(cls_output) for col, head in self.heads.items()}
        return logits


# ==========================================
# store_info1.json 파싱
# ==========================================
def load_reviews_from_store_json(
    json_path: str,
    skip_symbol_only: bool = True,
) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    raw_data = load_json(json_path)
    if isinstance(raw_data, dict):
        raw_data = [raw_data]
    if not isinstance(raw_data, list):
        raise ValueError(f"지원하지 않는 JSON 형식입니다(list 또는 dict 필요): {json_path}")

    stores_meta: Dict[str, Dict[str, Any]] = {}
    reviews: List[Dict[str, Any]] = []

    for store_idx, store in enumerate(raw_data):
        home = store.get("home") or {}
        place_id = str(home.get("place_id") or f"unknown_{store_idx}")
        restaurant_name = str(home.get("name") or f"이름없음_{store_idx}")
        category = str(home.get("category") or "")
        address = str(home.get("address") or "")

        review_list = store.get("review") or []
        if not isinstance(review_list, list):
            review_list = []

        valid_count = 0
        skipped_count = 0

        for rev_idx, rev in enumerate(review_list):
            if not isinstance(rev, dict):
                skipped_count += 1
                continue

            is_valid, text = is_valid_review_text(
                rev.get("review_text"),
                skip_symbol_only=skip_symbol_only,
            )
            if not is_valid:
                skipped_count += 1
                continue

            valid_count += 1
            reviews.append(
                {
                    "review_id": f"{place_id}_{rev_idx}",
                    "text_hash": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
                    "place_id": place_id,
                    "restaurant_name": restaurant_name,
                    "category": category,
                    "user": str(rev.get("user") or ""),
                    "rating": str(rev.get("rating") or ""),
                    "reaction": str(rev.get("reaction") or ""),
                    "review_date": str(rev.get("review_date") or ""),
                    "text": text,
                }
            )

        if place_id not in stores_meta:
            stores_meta[place_id] = {
                "place_id": place_id,
                "restaurant_name": restaurant_name,
                "category": category,
                "address": address,
                "total_raw_reviews": len(review_list),
                "valid_reviews": valid_count,
                "skipped_reviews": skipped_count,
            }
        else:
            stores_meta[place_id]["total_raw_reviews"] += len(review_list)
            stores_meta[place_id]["valid_reviews"] += valid_count
            stores_meta[place_id]["skipped_reviews"] += skipped_count

    return stores_meta, reviews


# ==========================================
# CLI 인자 파서
# ==========================================
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Stage 3: Analyze store_info1.json reviews with fine-tuned KcELECTRA."
    )
    parser.add_argument(
        "--input-json",
        type=str,
        default=DEFAULT_INPUT_JSON,
        help="Input JSON path (default: store_info1.json)",
    )
    parser.add_argument(
        "--model-dir",
        type=str,
        default=DEFAULT_MODEL_DIR,
        help="Directory containing best_model.pt, label_maps.json, and tokenizer files",
    )
    parser.add_argument(
        "--model-name",
        type=str,
        default=DEFAULT_MODEL_NAME,
        help="Base HF model name used to load ElectraConfig (fallback for tokenizer)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to save prediction and summary files",
    )
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--max-len", type=int, default=DEFAULT_MAX_LEN)
    parser.add_argument(
        "--include-symbol-only",
        action="store_true",
        help="Include symbol/emoji-only reviews such as '.', '^^' in inference",
    )
    return parser.parse_args()


# ==========================================
# 메인 실행 함수
# ==========================================
def main() -> None:
    args = parse_args()
    set_seed(42)

    if not os.path.exists(args.input_json):
        print(f"[ERROR] 입력 JSON 파일을 찾을 수 없습니다: {args.input_json}")
        sys.exit(1)

    label_maps_path = os.path.join(args.model_dir, "label_maps.json")
    weights_path = os.path.join(args.model_dir, "best_model.pt")

    if not os.path.exists(label_maps_path):
        print(
            f"[ERROR] 라벨 매핑 파일을 찾을 수 없습니다: {label_maps_path}\n"
            "        fineTuningKc_2.py를 먼저 실행해 모델과 label_maps.json을 저장하세요."
        )
        sys.exit(1)

    if not os.path.exists(weights_path):
        print(
            f"[ERROR] 모델 가중치 파일을 찾을 수 없습니다: {weights_path}\n"
            "        fineTuningKc_2.py를 먼저 실행해 best_model.pt를 저장하세요."
        )
        sys.exit(1)

    label_maps = load_json(label_maps_path)
    label2id_map: Dict[str, Dict[str, int]] = label_maps["LABEL2ID_MAP"]
    num_classes_map: Dict[str, int] = {
        col: int(cnt) for col, cnt in label_maps["NUM_CLASSES_MAP"].items()
    }
    target_cols: List[str] = list(label2id_map.keys())
    id2label_map: Dict[str, Dict[int, str]] = {
        col: {int(v): k for k, v in mapping.items()}
        for col, mapping in label2id_map.items()
    }

    stores_meta, reviews = load_reviews_from_store_json(
        args.input_json,
        skip_symbol_only=(not args.include_symbol_only),
    )

    total_raw = sum(m["total_raw_reviews"] for m in stores_meta.values())
    total_skipped = sum(m["skipped_reviews"] for m in stores_meta.values())
    print(
        f"[Input] {args.input_json} | 매장 {len(stores_meta)}곳 | "
        f"원본 리뷰 {total_raw}건 | 추론 대상 {len(reviews)}건 | 스킵 {total_skipped}건"
    )

    predictions: List[Dict[str, Any]] = []

    if reviews:
        device = get_compute_device()
        use_bf16 = supports_native_bf16(device)

        # fineTuningKc_2.py에서 SAVE_DIR에 저장한 토크나이저를 우선 사용
        try:
            tokenizer = AutoTokenizer.from_pretrained(args.model_dir)
            print(f"[Tokenizer] Loaded from {args.model_dir}")
        except Exception:
            tokenizer = AutoTokenizer.from_pretrained(args.model_name)
            print(f"[Tokenizer] Fallback loaded from {args.model_name}")

        config_source = (
            args.model_dir
            if os.path.exists(os.path.join(args.model_dir, "config.json"))
            else args.model_name
        )
        electra_config = ElectraConfig.from_pretrained(config_source)
        model = KcElectraMultiAspectClassifier(
            model_config=electra_config,
            num_classes_map=num_classes_map,
            dropout_rate=0.2,
        ).to(device)

        state_dict = torch.load(weights_path, map_location=device, weights_only=True)
        model.load_state_dict(state_dict, strict=True)
        model.eval()
        print(f"[Model] Loaded weights from {weights_path} (device={device}, bf16={use_bf16})")

        for start in tqdm(range(0, len(reviews), args.batch_size), desc="Analyzing reviews"):
            batch_recs = reviews[start : start + args.batch_size]
            enc = tokenizer(
                [r["text"] for r in batch_recs],
                truncation=True,
                padding="max_length",
                max_length=args.max_len,
                return_tensors="pt",
            )
            input_ids = enc["input_ids"].to(device)
            attention_mask = enc["attention_mask"].to(device)

            with torch.no_grad():
                with torch.amp.autocast(
                    device_type=device.type,
                    dtype=torch.bfloat16,
                    enabled=(device.type == "cuda" and use_bf16),
                ):
                    logits = model(input_ids, attention_mask)

            probs_by_aspect = {
                col: torch.softmax(logits[col].float(), dim=-1).cpu()
                for col in target_cols
            }

            for idx, rec in enumerate(batch_recs):
                pred_labels = {}
                pred_confs = {}
                for col in target_cols:
                    p = probs_by_aspect[col][idx]
                    cls_id = int(torch.argmax(p).item())
                    pred_labels[col] = id2label_map[col][cls_id]
                    pred_confs[col] = round(float(p[cls_id].item()), 4)

                predictions.append(
                    {
                        "review_id": rec["review_id"],
                        "text_hash": rec["text_hash"],
                        "place_id": rec["place_id"],
                        "restaurant_name": rec["restaurant_name"],
                        "category": rec["category"],
                        "user": rec["user"],
                        "rating": rec["rating"],
                        "review_date": rec["review_date"],
                        "reaction": rec["reaction"],
                        "text": rec["text"],
                        "predictions": pred_labels,
                        "confidence": pred_confs,
                    }
                )

    # ==========================================
    # 결과 파일 저장 (predictions.jsonl / predictions.csv)
    # ==========================================
    os.makedirs(args.output_dir, exist_ok=True)
    pred_jsonl = os.path.join(args.output_dir, "predictions.jsonl")
    pred_csv = os.path.join(args.output_dir, "predictions.csv")

    with open(pred_jsonl, "w", encoding="utf-8") as f:
        for row in predictions:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    flat_rows = []
    for row in predictions:
        flat: Dict[str, Any] = {
            "review_id": row["review_id"],
            "place_id": row["place_id"],
            "restaurant_name": row["restaurant_name"],
            "category": row["category"],
            "user": row["user"],
            "rating": row["rating"],
            "review_date": row["review_date"],
            "text": row["text"],
            "reaction": row["reaction"],
        }
        for col in target_cols:
            flat[f"{col}_label"] = row["predictions"][col]
            flat[f"{col}_conf"] = row["confidence"][col]
        flat_rows.append(flat)

    pred_columns = [
        "review_id", "place_id", "restaurant_name", "category",
        "user", "rating", "review_date", "text", "reaction",
    ]
    for col in target_cols:
        pred_columns.extend([f"{col}_label", f"{col}_conf"])
    pd.DataFrame(flat_rows, columns=pred_columns).to_csv(pred_csv, index=False, encoding="utf-8-sig")

    # ==========================================
    # 매장별 집계 (restaurant_summary.json / restaurant_summary.csv)
    # ==========================================
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in predictions:
        grouped[row["place_id"]].append(row)

    # CSV 펼침용 전체 유효 라벨 목록 (알 수 없음 제외)
    all_non_unknown_labels: List[str] = []
    for col in target_cols:
        unknown_label = id2label_map[col].get(0, "알 수 없음")
        for lbl in label2id_map[col].keys():
            if lbl != unknown_label and lbl not in all_non_unknown_labels:
                all_non_unknown_labels.append(lbl)

    summary_json: Dict[str, Any] = {}
    summary_rows: List[Dict[str, Any]] = []
    name_counts: Dict[str, int] = defaultdict(int)
    for meta in stores_meta.values():
        name_counts[meta["restaurant_name"]] += 1

    for place_id, meta in stores_meta.items():
        rest_name = meta["restaurant_name"]
        summary_key = f"{rest_name} ({place_id})" if name_counts[rest_name] > 1 else rest_name
        rows = grouped.get(place_id, [])
        valid_total = len(rows)

        rest_summary: Dict[str, Any] = {
            "place_id": place_id,
            "restaurant_name": rest_name,
            "category": meta["category"],
            "address": meta["address"],
            "total_raw_reviews": meta["total_raw_reviews"],
            "valid_reviews": valid_total,
            "skipped_reviews": meta["skipped_reviews"],
            "aspects": {},
        }

        for col in target_cols:
            unknown_label = id2label_map[col].get(0, "알 수 없음")
            class_labels = list(label2id_map[col].keys())
            non_unknown_labels = [lbl for lbl in class_labels if lbl != unknown_label]

            counts = {lbl: 0 for lbl in class_labels}
            for r in rows:
                pred_lbl = r["predictions"][col]
                counts[pred_lbl] = counts.get(pred_lbl, 0) + 1

            unknown_count = counts.get(unknown_label, 0)
            mentioned = sum(counts.get(lbl, 0) for lbl in non_unknown_labels)
            mention_rate = round(mentioned / valid_total, 4) if valid_total > 0 else 0.0
            ratios_among_mentioned = {
                lbl: (round(counts[lbl] / mentioned, 4) if mentioned > 0 else 0.0)
                for lbl in non_unknown_labels
            }

            rest_summary["aspects"][col] = {
                "unknown_count": unknown_count,
                "mentioned_count": mentioned,
                "mention_rate": mention_rate,
                "counts": counts,
                "ratios_among_mentioned": ratios_among_mentioned,
            }

            csv_row: Dict[str, Any] = {
                "place_id": place_id,
                "restaurant_name": rest_name,
                "category": meta["category"],
                "address": meta["address"],
                "total_raw_reviews": meta["total_raw_reviews"],
                "valid_reviews": valid_total,
                "skipped_reviews": meta["skipped_reviews"],
                "aspect": col,
                "unknown_count": unknown_count,
                "mentioned_count": mentioned,
                "mention_rate": mention_rate,
            }
            for lbl in all_non_unknown_labels:
                if lbl in non_unknown_labels:
                    csv_row[f"{lbl}_count"] = counts[lbl]
                    csv_row[f"{lbl}_ratio"] = ratios_among_mentioned[lbl]
                else:
                    csv_row[f"{lbl}_count"] = None
                    csv_row[f"{lbl}_ratio"] = None
            summary_rows.append(csv_row)

        summary_json[summary_key] = rest_summary

    sum_json_path = os.path.join(args.output_dir, "restaurant_summary.json")
    sum_csv_path = os.path.join(args.output_dir, "restaurant_summary.csv")
    save_json(sum_json_path, summary_json)
    pd.DataFrame(summary_rows).to_csv(sum_csv_path, index=False, encoding="utf-8-sig")

    # ==========================================
    # 콘솔 요약 출력
    # ==========================================
    print(f"\n[Summary] Analyzed {len(predictions)} valid reviews across {len(stores_meta)} restaurants:")
    for summary_key, info in summary_json.items():
        print(
            f"\n=== {summary_key} "
            f"(유효 {info['valid_reviews']}건 / 원본 {info['total_raw_reviews']}건 / 스킵 {info['skipped_reviews']}건) ==="
        )
        if info["valid_reviews"] == 0:
            print("  - 유효한 리뷰 텍스트가 없습니다.")
            continue

        for col in target_cols:
            st = info["aspects"][col]
            if st["mentioned_count"] == 0:
                print(f"  - {col:4s}: 언급 없음")
            else:
                detail = ", ".join(
                    f"{lbl} {ratio * 100:.1f}%({st['counts'][lbl]})"
                    for lbl, ratio in st["ratios_among_mentioned"].items()
                )
                print(
                    f"  - {col:4s}: 언급 {st['mentioned_count']}/{info['valid_reviews']} "
                    f"({detail})"
                )

    print(f"\n[Saved] {pred_jsonl}, {pred_csv}, {sum_json_path}, {sum_csv_path}")


if __name__ == "__main__":
    main()
