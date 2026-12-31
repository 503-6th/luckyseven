import os
import json
import torch
import torch.nn as nn
import pandas as pd
from transformers import AutoTokenizer, ElectraModel, ElectraConfig

from text_preprocess import (
    DEFAULT_PREPROCESS_MODE,
    PREPROCESS_VERSION,
    VALID_PREPROCESS_MODES,
    clean_review_text,
)

# 기존 testKc.py와 동일한 경로·설정
SAVE_DIR = "./kcelectra-base-v2022"
MODEL_NAME = "beomi/KcELECTRA-base-v2022"
MAX_LEN = 256
BATCH_SIZE = 32

TEST_CSV = "테스트데이터2.csv"
OUTPUT_CSV = "테스트데이터_예측결과.csv"
WRONG_CSV = "테스트데이터_오답목록.csv"

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

# 1. 라벨 맵 및 전처리 설정 로드
with open(os.path.join(SAVE_DIR, "label_maps.json"), "r", encoding="utf-8") as f:
    maps = json.load(f)
    LABEL2ID_MAP = maps["LABEL2ID_MAP"]
    NUM_CLASSES_MAP = maps["NUM_CLASSES_MAP"]
    PREPROCESS_MODE = maps.get("PREPROCESS_MODE", DEFAULT_PREPROCESS_MODE)
    SAVED_PREPROCESS_VERSION = maps.get("PREPROCESS_VERSION")

if PREPROCESS_MODE not in VALID_PREPROCESS_MODES:
    raise ValueError(
        f"label_maps.json의 PREPROCESS_MODE 값이 유효하지 않습니다: {PREPROCESS_MODE!r}"
    )
if SAVED_PREPROCESS_VERSION and SAVED_PREPROCESS_VERSION != PREPROCESS_VERSION:
    print(
        f"[WARNING] 학습 시 전처리 버전({SAVED_PREPROCESS_VERSION})과 "
        f"현재 text_preprocess.py 버전({PREPROCESS_VERSION})이 다릅니다."
    )

ID2LABEL_MAP = {
    col: {v: k for k, v in mapping.items()}
    for col, mapping in LABEL2ID_MAP.items()
}
TARGET_COLS = list(LABEL2ID_MAP.keys())


# 2. 모델 정의
class KcElectraMultiAspectClassifier(nn.Module):
    def __init__(self, config_source, num_classes_map, dropout_rate=0.2):
        super().__init__()
        self.config = ElectraConfig.from_pretrained(config_source)
        self.electra = ElectraModel(self.config)
        self.dropout = nn.Dropout(dropout_rate)
        self.heads = nn.ModuleDict({
            col: nn.Linear(self.config.hidden_size, num_classes)
            for col, num_classes in num_classes_map.items()
        })

    def forward(self, input_ids, attention_mask):
        outputs = self.electra(input_ids=input_ids, attention_mask=attention_mask)
        cls_output = self.dropout(outputs.last_hidden_state[:, 0, :])
        return {col: self.heads[col](cls_output) for col in self.heads.keys()}


# 3. 배치 추론 함수
def predict_batch(texts, tokenizer, model, batch_size=BATCH_SIZE, preprocess_mode=PREPROCESS_MODE):
    all_preds = {col: [] for col in TARGET_COLS}
    all_confs = {col: [] for col in TARGET_COLS}

    for start in range(0, len(texts), batch_size):
        batch_texts = [
            clean_review_text(t, mode=preprocess_mode)
            for t in texts[start : start + batch_size]
        ]
        encodings = tokenizer(
            batch_texts,
            truncation=True,
            max_length=MAX_LEN,
            padding=True,
            return_tensors="pt",
        )
        with torch.no_grad():
            logits = model(
                encodings["input_ids"].to(device),
                encodings["attention_mask"].to(device),
            )

        for col in TARGET_COLS:
            probs = torch.softmax(logits[col], dim=-1)
            pred_ids = torch.argmax(probs, dim=-1)
            row_idx = torch.arange(probs.size(0), device=probs.device)
            pred_confs = probs[row_idx, pred_ids]

            all_preds[col].extend([ID2LABEL_MAP[col][i] for i in pred_ids.cpu().tolist()])
            all_confs[col].extend([round(c, 4) for c in pred_confs.cpu().tolist()])

    return all_preds, all_confs


def main():
    # 테스트데이터 로드 (BOM 포함 UTF-8)
    df = pd.read_csv(TEST_CSV, encoding="utf-8-sig")
    required_cols = ["리뷰텍스트"] + TARGET_COLS
    missing_cols = [c for c in required_cols if c not in df.columns]
    if missing_cols:
        raise ValueError(f"필수 컬럼이 없습니다: {missing_cols}")

    df["리뷰텍스트"] = df["리뷰텍스트"].fillna("").astype(str)
    for col in TARGET_COLS:
        df[col] = df[col].astype(str).str.strip()
        unknown_labels = sorted(set(df[col].unique()) - set(LABEL2ID_MAP[col].keys()))
        if unknown_labels:
            raise ValueError(f"[{col}] label_maps.json에 없는 라벨이 있습니다: {unknown_labels}")

    # 모델 로드
    tokenizer = AutoTokenizer.from_pretrained(SAVE_DIR)
    config_source = (
        SAVE_DIR if os.path.exists(os.path.join(SAVE_DIR, "config.json")) else MODEL_NAME
    )
    model = KcElectraMultiAspectClassifier(config_source, NUM_CLASSES_MAP).to(device)
    model.load_state_dict(
        torch.load(os.path.join(SAVE_DIR, "best_model.pt"), map_location=device, weights_only=True)
    )
    model.eval()

    # 전체 예측 실행
    print(f"추론 시작: {len(df)}건 (device={device}, preprocess={PREPROCESS_MODE})")
    preds, confs = predict_batch(df["리뷰텍스트"].tolist(), tokenizer, model)

    # 결과 병합
    res_df = df.copy()
    correct_cols = []
    for col in TARGET_COLS:
        res_df[f"{col}_예측"] = preds[col]
        res_df[f"{col}_신뢰도"] = confs[col]
        ok_col = f"{col}_정답여부"
        res_df[ok_col] = res_df[col] == res_df[f"{col}_예측"]
        correct_cols.append(ok_col)

    res_df["맞힌속성수"] = res_df[correct_cols].sum(axis=1)
    res_df["완전일치"] = res_df["맞힌속성수"] == len(TARGET_COLS)

    # 전체 지표 출력
    n_reviews = len(res_df)
    total_cells = n_reviews * len(TARGET_COLS)
    total_correct = int(res_df["맞힌속성수"].sum())
    exact_match = int(res_df["완전일치"].sum())

    print("\n=== KcELECTRA 테스트데이터 평가 결과 ===")
    print(f"전체 리뷰 수      : {n_reviews}건")
    print(f"전체 라벨 칸 정답 : {total_correct} / {total_cells} ({total_correct / total_cells * 100:.2f}%)")
    print(f"6속성 완전 일치   : {exact_match} / {n_reviews} ({exact_match / n_reviews * 100:.2f}%)")

    # 속성별 정답 개수 및 '알 수 없음' 제외 정답률
    print("\n[속성별 정답 현황]")
    print(f"{'속성':<6} {'전체 정답':>15} {'최빈값기준':>9} {'비-알수없음 정답':>18}")
    for col in TARGET_COLS:
        c_ok = int(res_df[f"{col}_정답여부"].sum())
        maj_acc = res_df[col].value_counts().iloc[0] / n_reviews * 100
        non_unk_mask = res_df[col] != "알 수 없음"
        non_unk_total = int(non_unk_mask.sum())
        non_unk_ok = int(res_df.loc[non_unk_mask, f"{col}_정답여부"].sum())
        non_unk_str = (
            f"{non_unk_ok}/{non_unk_total} ({non_unk_ok / non_unk_total * 100:.1f}%)"
            if non_unk_total > 0
            else "-"
        )
        print(f"{col:<6} {c_ok:>3}/{n_reviews} ({c_ok / n_reviews * 100:>5.1f}%) {maj_acc:>8.1f}% {non_unk_str:>18}")

    # 속성별 혼동 행렬 (행=실제, 열=예측)
    print("\n[속성별 혼동 행렬 (행=실제, 열=예측)]")
    for col in TARGET_COLS:
        print(f"\n▶ {col}")
        labels = list(LABEL2ID_MAP[col].keys())
        cm = pd.crosstab(
            pd.Categorical(res_df[col], categories=labels),
            pd.Categorical(res_df[f"{col}_예측"], categories=labels),
            rownames=["실제"],
            colnames=["예측"],
            dropna=False,
        )
        print(cm)

    # 파일 저장
    wrong_df = res_df[~res_df["완전일치"]].copy()
    res_df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    wrong_df.to_csv(WRONG_CSV, index=False, encoding="utf-8-sig")
    print(f"\n저장 완료: {OUTPUT_CSV} ({len(res_df)}건), {WRONG_CSV} ({len(wrong_df)}건)")

    # 오답 예시 출력 (최대 20건)
    if len(wrong_df) > 0:
        print(f"\n[오답 샘플 (총 {len(wrong_df)}건 중 상위 20건)]")
        for idx, row in wrong_df.head(20).iterrows():
            diffs = [
                f"{col}: 실제={row[col]} / 예측={row[f'{col}_예측']} ({row[f'{col}_신뢰도']*100:.1f}%)"
                for col in TARGET_COLS
                if not row[f"{col}_정답여부"]
            ]
            print(f"- [행 {idx + 2}] {row['리뷰텍스트'][:60]}")
            print("    " + " | ".join(diffs))


if __name__ == "__main__":
    main()
