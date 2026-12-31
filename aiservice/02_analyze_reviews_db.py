"""Stage 3: Batch inference on MySQL reviews with fine-tuned KcELECTRA and DB UPSERT."""
# ============================================================================
# - 역할: MySQL(restaurant_db)에서 리뷰를 조회해 01_fine_tuning_Kc.py로 학습한
#         KcELECTRA 모델(./kcelectra-base-v2022)로 6개 속성을 일괄 추론하고,
#         결과(6개 속성 라벨 및 확신도 *_conf)를 review_predictions 테이블에 UPSERT 및 JSON/CSV로 저장합니다.
#         (결측치/기호만 있는 스킵 리뷰는 blacklist.json으로 별도 저장)
# - 필요 패키지: pip install numpy pandas tqdm transformers torch pymysql python-dotenv
# 50행 테스트 실행 python 02_analyze_reviews_db.py --limit 50
# 특정 매장만 분석 python 02_analyze_reviews_db.py --place-id 12345678
# 전체 분석 python 02_analyze_reviews_db.py --batch-size 32
# ============================================================================

import argparse
import hashlib
import json
import os
import random
import re
import sys
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import pymysql
import pymysql.cursors
import torch
import torch.nn as nn
from dotenv import load_dotenv
from tqdm import tqdm
from transformers import AutoTokenizer, ElectraConfig, ElectraModel

DEFAULT_MODEL_NAME = "beomi/KcELECTRA-base-v2022"
DEFAULT_MODEL_DIR = "./kcelectra-base-v2022"
DEFAULT_OUTPUT_DIR = "outputs"
DEFAULT_ENV_FILE = ".env"
DEFAULT_MAX_LEN = 256
PREDICTIONS_TABLE = "review_predictions"
TEXT_VALID_PATTERN = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9]")

# label_maps.json 한글 속성명 -> review_predictions 테이블 컬럼명 매핑
ASPECT_TO_DB_COL: Dict[str, str] = {
    "맛": "taste_label",
    "가성비": "value_label",
    "위생": "hygiene_label",
    "서비스": "service_label",
    "인원": "party_size_label",
    "분위기": "atmosphere_label",
}

# label_maps.json 한글 속성명 -> review_predictions 확신도 컬럼명 매핑
ASPECT_TO_CONF_COL: Dict[str, str] = {
    "맛": "taste_conf",
    "가성비": "value_conf",
    "위생": "hygiene_conf",
    "서비스": "service_conf",
    "인원": "party_size_conf",
    "분위기": "atmosphere_conf",
}

CREATE_PREDICTIONS_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {PREDICTIONS_TABLE} (
    review_id INT PRIMARY KEY,
    taste_label VARCHAR(20) NOT NULL,
    taste_conf DOUBLE NULL,
    value_label VARCHAR(20) NOT NULL,
    value_conf DOUBLE NULL,
    hygiene_label VARCHAR(20) NOT NULL,
    hygiene_conf DOUBLE NULL,
    service_label VARCHAR(20) NOT NULL,
    service_conf DOUBLE NULL,
    party_size_label VARCHAR(20) NOT NULL,
    party_size_conf DOUBLE NULL,
    atmosphere_label VARCHAR(20) NOT NULL,
    atmosphere_conf DOUBLE NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (review_id) REFERENCES reviews(review_id)
) CHARACTER SET utf8mb4
"""

MODIFIER_RE = re.compile(
    r"[\U0001F3FB-\U0001F3FF\u200D\uFE0E\uFE0F\u20E3\u0300-\u036F]+"
)
NEW_EMOJI_ZWJ_SEQ_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF][\U0001F3FB-\U0001F3FF\uFE0F]*"
    r"(?:\u200D[\U0001FA70-\U0001FAFF\U0001F979\u2194\u2195\u2640\u2642][\uFE0F]*)+"
)
NEW_EMOJI_RE = re.compile(
    r"[\U0001FA70-\U0001FAFF\U0001F979\U0001F90C-\U0001F90F\U0001F9E1]+"
)
ALL_EMOJI_ZWJ_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF][\U0001F3FB-\U0001F3FF\uFE0F]*"
    r"(?:\u200D[\U0001F000-\U0001FAFF\u2194\u2195\u2600-\u27BF][\uFE0F]*)+"
)
ALL_EMOJI_RE = re.compile(
    r"[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF\U0001F000-\U0001F0FF"
    r"\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF]+"
)
MULTI_SPACE_RE = re.compile(r"[ \t]+")
PUNCT_SPACE_RE = re.compile(r"\s+([.,!?~])")


def clean_review_text(text: str, mode: str = "new_only") -> str:
    """KcELECTRA 토크나이징 전 신형 이모지(또는 전체 이모지)를 제거합니다."""
    if not isinstance(text, str):
        return ""
    if mode == "new_only":
        s = NEW_EMOJI_ZWJ_SEQ_RE.sub(" ", text)
        s = NEW_EMOJI_RE.sub(" ", s)
        s = MODIFIER_RE.sub("", s)
    elif mode == "all_emoji":
        s = ALL_EMOJI_ZWJ_RE.sub(" ", text)
        s = ALL_EMOJI_RE.sub(" ", s)
        s = MODIFIER_RE.sub("", s)
    else:
        raise ValueError(f"Unknown mode: {mode}")

    lines = [
        PUNCT_SPACE_RE.sub(r"\1", MULTI_SPACE_RE.sub(" ", line).strip())
        for line in s.splitlines()
    ]
    cleaned = "\n".join(lines).strip()
    return cleaned if cleaned else text.strip()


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


def to_str(value: Any) -> str:
    return "" if value is None else str(value)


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
# 01_fine_tuning_Kc.py와 동일한 Multi-Head 모델 정의
# ==========================================
class KcElectraMultiAspectClassifier(nn.Module):
    def __init__(
        self,
        model_config: ElectraConfig,
        num_classes_map: Dict[str, int],
        dropout_rate: float = 0.2,
    ):
        super().__init__()
        self.config = model_config
        self.electra = ElectraModel(self.config)
        self.dropout = nn.Dropout(dropout_rate)
        self.heads = nn.ModuleDict(
            {
                col: nn.Linear(self.config.hidden_size, num_classes)
                for col, num_classes in num_classes_map.items()
            }
        )

    def forward(
        self, input_ids: torch.Tensor, attention_mask: torch.Tensor
    ) -> Dict[str, torch.Tensor]:
        outputs = self.electra(input_ids=input_ids, attention_mask=attention_mask)
        cls_output = self.dropout(outputs.last_hidden_state[:, 0, :])
        return {col: head(cls_output) for col, head in self.heads.items()}


# ==========================================
# MySQL 연결 / 조회 / 테이블 생성 / UPSERT
# ==========================================
def load_db_config(env_file: str) -> Dict[str, Any]:
    load_dotenv(env_file)
    raw_port = os.getenv("dbport", "3306").strip() or "3306"
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError(f"dbport 값이 정수가 아닙니다: {raw_port!r}") from exc

    db_config: Dict[str, Any] = {
        "host": os.getenv("host", "").strip(),
        "port": port,
        "user": os.getenv("user", "").strip(),
        "password": os.getenv("password", ""),
        "database": os.getenv("dbname", "restaurant_db").strip(),
    }
    if not db_config["host"] or not db_config["user"] or not db_config["database"]:
        raise ValueError(f"{env_file} 파일에 host, user, dbname를 설정하세요.")
    return db_config


def connect_mysql(
    db_config: Dict[str, Any],
    read_timeout: int = 120,
    write_timeout: int = 120,
) -> pymysql.connections.Connection:
    return pymysql.connect(
        host=db_config["host"],
        port=db_config["port"],
        user=db_config["user"],
        password=db_config["password"],
        database=db_config["database"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=10,
        read_timeout=read_timeout,
        write_timeout=write_timeout,
    )


def ensure_predictions_table(db_config: Dict[str, Any]) -> None:
    conn = connect_mysql(db_config)
    try:
        with conn.cursor() as cursor:
            cursor.execute(CREATE_PREDICTIONS_TABLE_SQL)
            cursor.execute(f"SHOW COLUMNS FROM `{PREDICTIONS_TABLE}`")
            existing_cols = {row["Field"].lower() for row in cursor.fetchall()}

            alter_clauses: List[str] = []
            added_cols: List[str] = []
            for aspect, conf_col in ASPECT_TO_CONF_COL.items():
                if conf_col.lower() not in existing_cols:
                    label_col = ASPECT_TO_DB_COL[aspect]
                    if label_col.lower() in existing_cols:
                        alter_clauses.append(
                            f"ADD COLUMN {conf_col} DOUBLE NULL AFTER {label_col}"
                        )
                    else:
                        alter_clauses.append(f"ADD COLUMN {conf_col} DOUBLE NULL")
                    added_cols.append(conf_col)

            if alter_clauses:
                cursor.execute(
                    f"ALTER TABLE `{PREDICTIONS_TABLE}` " + ", ".join(alter_clauses)
                )
                print(
                    f"[Schema] {PREDICTIONS_TABLE} 테이블에 확신도 컬럼 추가 완료: "
                    + ", ".join(added_cols)
                )
        conn.commit()
    except pymysql.err.OperationalError as exc:
        if exc.args and exc.args[0] == 1142:
            print(
                f"[ERROR] {PREDICTIONS_TABLE} 테이블 생성/수정 권한이 없습니다. "
                "관리자 계정으로 테이블 또는 *_conf 컬럼을 먼저 추가한 뒤 다시 실행하세요."
            )
        raise
    finally:
        conn.close()


def load_reviews_from_mysql(
    db_config: Dict[str, Any],
    skip_symbol_only: bool = True,
    place_id_filter: Optional[str] = None,
    only_unpredicted: bool = False,
    limit: Optional[int] = None,
) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    # 실제 DESCRIBE 결과에 맞춰 테이블명·컬럼명만 조정하세요 (AS 뒤 별칭은 유지).
    # reviews 테이블에 user, reaction 컬럼이 있다면 SELECT 절에 r.user, r.reaction을 추가하세요.
    sql = """
        SELECT
            s.restaurant_id,
            s.place_id,
            s.name AS restaurant_name,
            s.category,
            s.address,
            r.review_id,
            r.review_text,
            r.rating,
            r.review_date
        FROM restaurants AS s
        LEFT JOIN reviews AS r
            ON r.restaurant_id = s.restaurant_id
    """
    conditions: List[str] = []
    params: List[Any] = []

    if only_unpredicted:
        conf_null_cond = " OR ".join(
            f"rp.{conf_col} IS NULL" for conf_col in ASPECT_TO_CONF_COL.values()
        )
        sql += f"""
        LEFT JOIN {PREDICTIONS_TABLE} AS rp
            ON rp.review_id = r.review_id
        """
        conditions.append("r.review_id IS NOT NULL")
        conditions.append(f"(rp.review_id IS NULL OR {conf_null_cond})")

    if place_id_filter:
        conditions.append("s.place_id = %s")
        params.append(place_id_filter)

    if conditions:
        sql += " WHERE " + " AND ".join(conditions)

    sql += " ORDER BY s.restaurant_id, r.review_id"

    if limit is not None and limit > 0:
        sql += " LIMIT %s"
        params.append(int(limit))

    conn = connect_mysql(db_config)
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, params)
            rows = cursor.fetchall()
    finally:
        # GPU/CPU 추론 중 MySQL 연결 유휴 타임아웃 방지를 위해 즉시 종료
        conn.close()

    stores_meta: Dict[str, Dict[str, Any]] = {}
    reviews: List[Dict[str, Any]] = []
    skipped_reviews: List[Dict[str, Any]] = []

    for row in rows:
        raw_place_id = row.get("place_id")
        if raw_place_id is None or str(raw_place_id).strip() == "":
            raw_place_id = row.get("restaurant_id")
        place_id = to_str(raw_place_id) or "unknown"
        restaurant_name = to_str(row.get("restaurant_name")) or f"이름없음_{place_id}"
        category = to_str(row.get("category"))
        address = to_str(row.get("address"))

        if place_id not in stores_meta:
            stores_meta[place_id] = {
                "restaurant_id": row.get("restaurant_id"),
                "place_id": place_id,
                "restaurant_name": restaurant_name,
                "category": category,
                "address": address,
                "total_raw_reviews": 0,
                "valid_reviews": 0,
                "skipped_reviews": 0,
            }

        # LEFT JOIN 결과 리뷰가 없는 매장
        raw_review_id = row.get("review_id")
        if raw_review_id is None:
            continue

        stores_meta[place_id]["total_raw_reviews"] += 1

        is_valid, text = is_valid_review_text(
            row.get("review_text"),
            skip_symbol_only=skip_symbol_only,
        )
        if not is_valid:
            stores_meta[place_id]["skipped_reviews"] += 1
            raw_text = row.get("review_text")
            if raw_text is None or str(raw_text).strip() == "":
                reason = "empty_or_null"
            elif str(raw_text).strip() == "NoneData":
                reason = "NoneData"
            else:
                reason = "symbol_only"

            skipped_reviews.append(
                {
                    "review_id": to_str(raw_review_id),
                    "place_id": place_id,
                    "restaurant_id": row.get("restaurant_id"),
                    "restaurant_name": restaurant_name,
                    "category": category,
                    "rating": to_str(row.get("rating")),
                    "review_date": to_str(row.get("review_date")),
                    "raw_text": None if raw_text is None else str(raw_text),
                    "reason": reason,
                }
            )
            continue

        stores_meta[place_id]["valid_reviews"] += 1
        reviews.append(
            {
                "db_review_id": raw_review_id,
                "review_id": to_str(raw_review_id),
                "text_hash": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
                "place_id": place_id,
                "restaurant_name": restaurant_name,
                "category": category,
                "user": to_str(row.get("user")),
                "rating": to_str(row.get("rating")),
                "reaction": to_str(row.get("reaction")),
                "review_date": to_str(row.get("review_date")),
                "text": text,
            }
        )

    return stores_meta, reviews, skipped_reviews


def save_predictions_to_mysql(
    db_config: Dict[str, Any],
    upsert_rows: List[Tuple[Any, ...]],
    db_batch_size: int = 500,
) -> int:
    if not upsert_rows:
        return 0

    db_cols: List[str] = []
    for aspect in ASPECT_TO_DB_COL:
        db_cols.append(ASPECT_TO_DB_COL[aspect])
        db_cols.append(ASPECT_TO_CONF_COL[aspect])
    insert_cols = ["review_id"] + db_cols
    placeholders = ", ".join(["%s"] * len(insert_cols))
    update_clause = ",\n            ".join(
        f"{col} = VALUES({col})" for col in db_cols
    )
    sql = f"""
        INSERT INTO {PREDICTIONS_TABLE} ({", ".join(insert_cols)})
        VALUES ({placeholders})
        ON DUPLICATE KEY UPDATE
            {update_clause}
    """

    saved_count = 0
    conn = connect_mysql(db_config)
    try:
        with conn.cursor() as cursor:
            for start in tqdm(
                range(0, len(upsert_rows), db_batch_size),
                desc="Upserting to MySQL",
            ):
                batch = upsert_rows[start : start + db_batch_size]
                cursor.executemany(sql, batch)
                conn.commit()
                saved_count += len(batch)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return saved_count


# ==========================================
# 리포트 파일 저장 및 콘솔 요약 출력
# ==========================================
def save_analysis_files(
    output_dir: str,
    stores_meta: Dict[str, Dict[str, Any]],
    predictions: List[Dict[str, Any]],
    target_cols: List[str],
    label2id_map: Dict[str, Dict[str, int]],
    id2label_map: Dict[str, Dict[int, str]],
) -> Tuple[Dict[str, Any], Tuple[str, str, str, str]]:
    os.makedirs(output_dir, exist_ok=True)
    pred_jsonl = os.path.join(output_dir, "predictions.jsonl")
    pred_csv = os.path.join(output_dir, "predictions.csv")

    with open(pred_jsonl, "w", encoding="utf-8") as f:
        for row in predictions:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    flat_rows: List[Dict[str, Any]] = []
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
    pd.DataFrame(flat_rows, columns=pred_columns).to_csv(
        pred_csv, index=False, encoding="utf-8-sig"
    )

    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in predictions:
        grouped[row["place_id"]].append(row)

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
        summary_key = (
            f"{rest_name} ({place_id})" if name_counts[rest_name] > 1 else rest_name
        )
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

    sum_json_path = os.path.join(output_dir, "restaurant_summary.json")
    sum_csv_path = os.path.join(output_dir, "restaurant_summary.csv")
    save_json(sum_json_path, summary_json)

    summary_columns = [
        "place_id", "restaurant_name", "category", "address",
        "total_raw_reviews", "valid_reviews", "skipped_reviews",
        "aspect", "unknown_count", "mentioned_count", "mention_rate",
    ]
    for lbl in all_non_unknown_labels:
        summary_columns.extend([f"{lbl}_count", f"{lbl}_ratio"])
    pd.DataFrame(summary_rows, columns=summary_columns).to_csv(
        sum_csv_path, index=False, encoding="utf-8-sig"
    )

    return summary_json, (pred_jsonl, pred_csv, sum_json_path, sum_csv_path)


def print_console_summary(
    stores_meta: Dict[str, Dict[str, Any]],
    predictions: List[Dict[str, Any]],
    target_cols: List[str],
    id2label_map: Dict[str, Dict[int, str]],
) -> None:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in predictions:
        grouped[row["place_id"]].append(row)

    name_counts: Dict[str, int] = defaultdict(int)
    for meta in stores_meta.values():
        name_counts[meta["restaurant_name"]] += 1

    print(
        f"\n[Summary] Analyzed {len(predictions)} valid reviews "
        f"across {len(stores_meta)} restaurants:"
    )
    for place_id, meta in stores_meta.items():
        rest_name = meta["restaurant_name"]
        summary_key = (
            f"{rest_name} ({place_id})" if name_counts[rest_name] > 1 else rest_name
        )
        rows = grouped.get(place_id, [])
        valid_total = len(rows)

        print(
            f"\n=== {summary_key} "
            f"(유효 {valid_total}건 / 원본 {meta['total_raw_reviews']}건 / "
            f"스킵 {meta['skipped_reviews']}건) ==="
        )
        if valid_total == 0:
            print("  - 유효한 리뷰 텍스트가 없습니다.")
            continue

        for col in target_cols:
            unknown_label = id2label_map[col].get(0, "알 수 없음")
            counts: Dict[str, int] = defaultdict(int)
            for r in rows:
                counts[r["predictions"][col]] += 1

            non_unknown = [lbl for lbl in id2label_map[col].values() if lbl != unknown_label]
            mentioned = sum(counts.get(lbl, 0) for lbl in non_unknown)
            if mentioned == 0:
                print(f"  - {col:4s}: 언급 없음")
            else:
                detail = ", ".join(
                    f"{lbl} {(counts[lbl] / mentioned) * 100:.1f}%({counts[lbl]})"
                    for lbl in non_unknown
                )
                print(f"  - {col:4s}: 언급 {mentioned}/{valid_total} ({detail})")


# ==========================================
# CLI 인자 파서
# ==========================================
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Stage 3: Read reviews from MySQL, run KcELECTRA multi-aspect inference, "
            "and UPSERT predictions back into MySQL."
        )
    )
    parser.add_argument(
        "--env-file",
        type=str,
        default=DEFAULT_ENV_FILE,
        help="Path to .env file containing DB connection settings (default: .env)",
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
        help="Base HF model name used as fallback for config/tokenizer",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to save local JSON/CSV prediction and summary files",
    )
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument(
        "--db-batch-size",
        type=int,
        default=500,
        help="Number of rows per MySQL UPSERT batch commit (default: 500)",
    )
    parser.add_argument("--max-len", type=int, default=DEFAULT_MAX_LEN)
    parser.add_argument(
        "--place-id",
        type=str,
        default=None,
        help="Optional: analyze only a single restaurant by place_id",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional: limit total fetched rows for quick testing",
    )
    parser.add_argument(
        "--only-unpredicted",
        action="store_true",
        help="Analyze only reviews not yet in review_predictions or missing *_conf values",
    )
    parser.add_argument(
        "--include-symbol-only",
        action="store_true",
        help="Include symbol/emoji-only reviews such as '.', '^^' in inference",
    )
    parser.add_argument(
        "--skip-db-write",
        action="store_true",
        help="Skip UPSERT to MySQL (dry run with local files only)",
    )
    parser.add_argument(
        "--skip-files",
        action="store_true",
        help="Skip saving local JSON/CSV output files",
    )
    return parser.parse_args()


# ==========================================
# 메인 실행 함수
# ==========================================
def main() -> None:
    args = parse_args()
    set_seed(42)

    if args.batch_size <= 0:
        print("[ERROR] --batch-size는 1 이상이어야 합니다.")
        sys.exit(1)
    if args.db_batch_size <= 0:
        print("[ERROR] --db-batch-size는 1 이상이어야 합니다.")
        sys.exit(1)

    try:
        db_config = load_db_config(args.env_file)
    except ValueError as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)

    label_maps_path = os.path.join(args.model_dir, "label_maps.json")
    weights_path = os.path.join(args.model_dir, "best_model.pt")

    if not os.path.exists(label_maps_path):
        print(
            f"[ERROR] 라벨 매핑 파일을 찾을 수 없습니다: {label_maps_path}\n"
            "        01_fine_tuning_Kc.py를 먼저 실행해 모델과 label_maps.json을 저장하세요."
        )
        sys.exit(1)

    if not os.path.exists(weights_path):
        print(
            f"[ERROR] 모델 가중치 파일을 찾을 수 없습니다: {weights_path}\n"
            "        01_fine_tuning_Kc.py를 먼저 실행해 best_model.pt를 저장하세요."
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

    if not args.skip_db_write:
        missing_aspects = [col for col in ASPECT_TO_DB_COL if col not in label2id_map]
        if missing_aspects:
            print(
                f"[ERROR] DB UPSERT에 필요한 속성이 label_maps.json에 없습니다: {missing_aspects}"
            )
            sys.exit(1)

    # 1) 테이블 보장 (증분 조회 또는 DB 적재 시)
    table_checked = False
    try:
        if args.only_unpredicted or not args.skip_db_write:
            ensure_predictions_table(db_config)
            table_checked = True

        # 2) MySQL 리뷰 조회
        stores_meta, reviews, skipped_reviews = load_reviews_from_mysql(
            db_config=db_config,
            skip_symbol_only=(not args.include_symbol_only),
            place_id_filter=args.place_id,
            only_unpredicted=args.only_unpredicted,
            limit=args.limit,
        )
    except pymysql.MySQLError as exc:
        print(f"[ERROR] MySQL 작업 중 오류가 발생했습니다: {exc}")
        sys.exit(1)

    total_raw = sum(m["total_raw_reviews"] for m in stores_meta.values())
    total_skipped = sum(m["skipped_reviews"] for m in stores_meta.values())
    print(
        f"[Input] DB({db_config['database']}) | 매장 {len(stores_meta)}곳 | "
        f"원본 리뷰 {total_raw}건 | 추론 대상 {len(reviews)}건 | 스킵 {total_skipped}건"
    )

    if skipped_reviews:
        blacklist_path = os.path.join(args.output_dir, "blacklist.json")
        os.makedirs(args.output_dir, exist_ok=True)
        save_json(blacklist_path, skipped_reviews)
        print(f"[Blacklist] 스킵된 리뷰 {len(skipped_reviews)}건을 '{blacklist_path}'에 저장했습니다.")

    if not stores_meta:
        print("[Info] 조건에 해당하는 매장/리뷰가 없어 종료합니다.")
        return

    predictions: List[Dict[str, Any]] = []
    upsert_rows: List[Tuple[Any, ...]] = []
    db_aspect_order = list(ASPECT_TO_DB_COL.keys())

    # 3) 모델 로드 및 추론
    if reviews:
        device = get_compute_device()
        use_bf16 = supports_native_bf16(device)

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
        print(
            f"[Model] Loaded weights from {weights_path} "
            f"(device={device}, bf16={use_bf16})"
        )

        for start in tqdm(range(0, len(reviews), args.batch_size), desc="Analyzing reviews"):
            batch_recs = reviews[start : start + args.batch_size]
            enc = tokenizer(
                [clean_review_text(r["text"]) for r in batch_recs],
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
                pred_labels: Dict[str, str] = {}
                pred_confs: Dict[str, float] = {}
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

                if not args.skip_db_write:
                    row_values: List[Any] = [rec["db_review_id"]]
                    for col in db_aspect_order:
                        row_values.append(pred_labels[col])
                        row_values.append(pred_confs[col])
                    upsert_rows.append(tuple(row_values))

    # 4) MySQL UPSERT
    if not args.skip_db_write:
        if upsert_rows:
            try:
                if not table_checked:
                    ensure_predictions_table(db_config)
                saved_count = save_predictions_to_mysql(
                    db_config=db_config,
                    upsert_rows=upsert_rows,
                    db_batch_size=args.db_batch_size,
                )
                print(
                    f"[DB Saved] {PREDICTIONS_TABLE} 테이블에 {saved_count}건 UPSERT 완료"
                )
            except pymysql.MySQLError as exc:
                print(f"[ERROR] MySQL UPSERT 실패: {exc}")
                # 파일 저장 옵션이 켜져 있으면 추론 결과를 잃지 않도록 먼저 저장 후 종료
                if not args.skip_files:
                    _, saved_paths = save_analysis_files(
                        output_dir=args.output_dir,
                        stores_meta=stores_meta,
                        predictions=predictions,
                        target_cols=target_cols,
                        label2id_map=label2id_map,
                        id2label_map=id2label_map,
                    )
                    print(f"[Backup Saved] {', '.join(saved_paths)}")
                sys.exit(1)
        else:
            print(f"[DB Saved] UPSERT할 유효 추론 결과가 없습니다.")

    # 5) 로컬 파일 저장 (옵션)
    if not args.skip_files:
        _, saved_paths = save_analysis_files(
            output_dir=args.output_dir,
            stores_meta=stores_meta,
            predictions=predictions,
            target_cols=target_cols,
            label2id_map=label2id_map,
            id2label_map=id2label_map,
        )
        print(f"\n[Saved] {', '.join(saved_paths)}")

    # 6) 콘솔 요약 출력
    print_console_summary(stores_meta, predictions, target_cols, id2label_map)


if __name__ == "__main__":
    main()
