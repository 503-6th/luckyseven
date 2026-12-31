# pip install numpy pandas scikit-learn tqdm transformers torch

import os
import json
import random
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from transformers import AutoTokenizer, ElectraModel, ElectraConfig, get_linear_schedule_with_warmup
from sklearn.model_selection import train_test_split
from sklearn.metrics import f1_score
from tqdm import tqdm

from text_preprocess import (
    DEFAULT_PREPROCESS_MODE,
    PREPROCESS_VERSION,
    clean_review_text,
    is_valid_review_text,
)

# ==========================================
# 1. 하이퍼파라미터 및 라벨 매핑 설정
# ==========================================
MODEL_NAME = "beomi/KcELECTRA-base-v2022"
CSV_PATH = "학습데이터_수정.csv"
SAVE_DIR = "./kcelectra-base-v2022"
PREPROCESS_MODE = DEFAULT_PREPROCESS_MODE  # "new_only" 또는 "all_emoji"

TARGET_COLS = ["맛", "가성비", "위생", "서비스", "인원", "분위기"]

LABEL2ID_MAP = {
    "맛": {"알 수 없음": 0, "긍정": 1, "부정": 2},
    "가성비": {"알 수 없음": 0, "긍정": 1, "부정": 2},
    "위생": {"알 수 없음": 0, "긍정": 1, "부정": 2},
    "서비스": {"알 수 없음": 0, "긍정": 1, "부정": 2},
    "인원": {
        "알 수 없음": 0,
        "1인(혼밥)": 1,
        "2인(연인)": 2,
        "3~4인(가족)": 3,
        "5인 이상(동호회)": 4,
    },
    "분위기": {"알 수 없음": 0, "조용": 1, "번잡": 2},
}

ID2LABEL_MAP = {
    col: {v: k for k, v in mapping.items()}
    for col, mapping in LABEL2ID_MAP.items()
}
NUM_CLASSES_MAP = {col: len(mapping) for col, mapping in LABEL2ID_MAP.items()}

MAX_LEN = 256
BATCH_SIZE = 16
EPOCHS = 10
LEARNING_RATE = 3e-5
SEED = 42


def seed_everything(seed=SEED):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


seed_everything()
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"사용 장치: {device} | 전처리 모드: {PREPROCESS_MODE} (v{PREPROCESS_VERSION})")

# ==========================================
# 2. 데이터 로드 및 전처리
# ==========================================
try:
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
except UnicodeDecodeError:
    df = pd.read_csv(CSV_PATH, encoding="cp949")

df = df.dropna(subset=["리뷰텍스트"] + TARGET_COLS).reset_index(drop=True)

# 02_analyze_reviews_db.py와 동일한 유효성 검사 및 텍스트 정리
before_valid = len(df)
valid_mask = df["리뷰텍스트"].map(lambda t: is_valid_review_text(t, skip_symbol_only=True)[0])
df = df[valid_mask].reset_index(drop=True)
removed_invalid = before_valid - len(df)

df["cleaned_text"] = df["리뷰텍스트"].astype(str).map(
    lambda t: clean_review_text(t, mode=PREPROCESS_MODE)
)

# 전처리 결과 기준 중복 제거 (학습/검증 데이터 누수 방지)
before_dedup = len(df)
df = df.drop_duplicates(subset=["cleaned_text"], keep="first").reset_index(drop=True)
removed_dup = before_dedup - len(df)
print(
    f"전처리 필터링: 무효 텍스트 {removed_invalid}건 제거 | "
    f"중복 텍스트 {removed_dup}건 제거 | 최종 {len(df)}건"
)

if df.empty:
    raise ValueError("전처리 후 남은 유효 학습 데이터가 없습니다.")

for col in TARGET_COLS:
    df[col] = df[col].astype(str).str.strip().map(LABEL2ID_MAP[col])
    if df[col].isnull().any():
        raise ValueError(f"'{col}' 컬럼에 정의되지 않은 라벨 값이 존재합니다.")
    df[col] = df[col].astype(int)

train_df, val_df = train_test_split(
    df, test_size=0.15, random_state=SEED, stratify=df["맛"]
)
train_df = train_df.reset_index(drop=True)
val_df = val_df.reset_index(drop=True)


# 컬럼별 클래스 불균형 보정 가중치 계산
def compute_class_weights(dataframe, col, num_classes):
    counts = np.bincount(dataframe[col].values, minlength=num_classes)
    safe_counts = np.maximum(counts, 1)
    weights = len(dataframe) / (num_classes * safe_counts)
    weights = np.clip(weights, 0.5, 3.0)
    return torch.tensor(weights, dtype=torch.float32).to(device)


aspect_weights = {
    col: compute_class_weights(train_df, col, NUM_CLASSES_MAP[col])
    for col in TARGET_COLS
}

# ==========================================
# 3. PyTorch Dataset 및 DataLoader 정의
# ==========================================
tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)


class ReviewABSADataset(Dataset):
    def __init__(self, dataframe, tokenizer, max_len, text_col="cleaned_text"):
        self.texts = dataframe[text_col].astype(str).tolist()
        self.labels = dataframe[TARGET_COLS].values
        self.tokenizer = tokenizer
        self.max_len = max_len

    def __len__(self):
        return len(self.texts)

    def __getitem__(self, idx):
        encoding = self.tokenizer(
            self.texts[idx],
            truncation=True,
            max_length=self.max_len,
            padding="max_length",
            return_tensors="pt",
        )
        return {
            "input_ids": encoding["input_ids"].squeeze(0),
            "attention_mask": encoding["attention_mask"].squeeze(0),
            "labels": torch.tensor(self.labels[idx], dtype=torch.long),
        }


train_loader = DataLoader(
    ReviewABSADataset(train_df, tokenizer, MAX_LEN),
    batch_size=BATCH_SIZE,
    shuffle=True,
)
val_loader = DataLoader(
    ReviewABSADataset(val_df, tokenizer, MAX_LEN),
    batch_size=BATCH_SIZE,
    shuffle=False,
)

# ==========================================
# 4. Multi-Head KcELECTRA 모델 정의
# ==========================================
class KcElectraMultiAspectClassifier(nn.Module):
    def __init__(self, model_name, num_classes_map, dropout_rate=0.2):
        super().__init__()
        self.config = ElectraConfig.from_pretrained(model_name)
        self.electra = ElectraModel.from_pretrained(model_name, config=self.config)
        self.dropout = nn.Dropout(dropout_rate)
        self.heads = nn.ModuleDict(
            {
                col: nn.Linear(self.config.hidden_size, num_classes)
                for col, num_classes in num_classes_map.items()
            }
        )

    def forward(self, input_ids, attention_mask):
        outputs = self.electra(input_ids=input_ids, attention_mask=attention_mask)
        cls_output = self.dropout(outputs.last_hidden_state[:, 0, :])
        logits = {col: self.heads[col](cls_output) for col in self.heads.keys()}
        return logits


model = KcElectraMultiAspectClassifier(MODEL_NAME, NUM_CLASSES_MAP).to(device)

# ==========================================
# 5. 학습 및 검증 루프
# ==========================================
criterions = {
    col: nn.CrossEntropyLoss(weight=aspect_weights[col]) for col in TARGET_COLS
}
optimizer = torch.optim.AdamW(model.parameters(), lr=LEARNING_RATE, weight_decay=0.01)
total_steps = len(train_loader) * EPOCHS
scheduler = get_linear_schedule_with_warmup(
    optimizer, num_warmup_steps=int(total_steps * 0.1), num_training_steps=total_steps
)

best_macro_f1 = -1.0
os.makedirs(SAVE_DIR, exist_ok=True)

for epoch in range(1, EPOCHS + 1):
    model.train()
    train_loss = 0.0
    for batch in tqdm(train_loader, desc=f"Epoch {epoch}/{EPOCHS}"):
        optimizer.zero_grad()
        input_ids = batch["input_ids"].to(device)
        attention_mask = batch["attention_mask"].to(device)
        labels = batch["labels"].to(device)

        logits = model(input_ids, attention_mask)
        loss = sum(
            criterions[col](logits[col], labels[:, i])
            for i, col in enumerate(TARGET_COLS)
        )
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        scheduler.step()
        train_loss += loss.item()

    model.eval()
    val_preds = {col: [] for col in TARGET_COLS}
    val_trues = {col: [] for col in TARGET_COLS}

    with torch.no_grad():
        for batch in val_loader:
            input_ids = batch["input_ids"].to(device)
            attention_mask = batch["attention_mask"].to(device)
            labels = batch["labels"].cpu().numpy()

            logits = model(input_ids, attention_mask)
            for i, col in enumerate(TARGET_COLS):
                preds = torch.argmax(logits[col], dim=-1).cpu().numpy()
                val_preds[col].extend(preds)
                val_trues[col].extend(labels[:, i])

    f1_scores = {
        col: f1_score(val_trues[col], val_preds[col], average="macro", zero_division=0)
        for col in TARGET_COLS
    }
    avg_macro_f1 = np.mean(list(f1_scores.values()))

    print(
        f"[Epoch {epoch}/{EPOCHS}] Loss: {train_loss / len(train_loader):.4f} | "
        f"Avg Macro F1: {avg_macro_f1:.4f} | "
        + " / ".join([f"{c}: {f1_scores[c]:.3f}" for c in TARGET_COLS])
    )

    if avg_macro_f1 > best_macro_f1:
        best_macro_f1 = avg_macro_f1
        torch.save(model.state_dict(), os.path.join(SAVE_DIR, "best_model.pt"))
        model.config.save_pretrained(SAVE_DIR)
        tokenizer.save_pretrained(SAVE_DIR)
        with open(os.path.join(SAVE_DIR, "label_maps.json"), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "LABEL2ID_MAP": LABEL2ID_MAP,
                    "NUM_CLASSES_MAP": NUM_CLASSES_MAP,
                    "PREPROCESS_MODE": PREPROCESS_MODE,
                    "PREPROCESS_VERSION": PREPROCESS_VERSION,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
        print(f"  --> 최고 성능 모델 저장 완료 (Avg Macro F1: {best_macro_f1:.4f})")


# ==========================================
# 6. 새로운 식당 리뷰 분석(추론) 함수
# ==========================================
def predict_review(text, model, tokenizer, preprocess_mode=PREPROCESS_MODE):
    model.eval()
    cleaned = clean_review_text(text, mode=preprocess_mode)
    encoding = tokenizer(
        cleaned,
        truncation=True,
        max_length=MAX_LEN,
        padding="max_length",
        return_tensors="pt",
    )
    input_ids = encoding["input_ids"].to(device)
    attention_mask = encoding["attention_mask"].to(device)

    with torch.no_grad():
        logits = model(input_ids, attention_mask)

    results = {}
    for col in TARGET_COLS:
        probs = torch.softmax(logits[col], dim=-1).squeeze(0).cpu().numpy()
        pred_id = int(np.argmax(probs))
        results[col] = {
            "판정": ID2LABEL_MAP[col][pred_id],
            "신뢰도": round(float(probs[pred_id]), 4),
        }
    return results


model.load_state_dict(
    torch.load(os.path.join(SAVE_DIR, "best_model.pt"), map_location=device, weights_only=True)
)

sample_reviews = [
    "부모님 모시고 가족 외식으로 갔는데 고기 육즙이 살아있고 정말 맛있었어요!",
    "혼밥하기 눈치 안 보이고 가격 대비 양도 푸짐해서 가성비 최고입니다.",
    "여자친구랑 기념일 데이트로 방문했는데 매장도 깨끗하고 직원분들이 엄청 친절해요.",
    "독서실마냥 조용합니다.",
    "호불호가 갈릴 맛이네요.",
    "우웩 느끼해서 토할 뻔",
    "맛없어요",
    "맛없다.",
    "순살치킨 가슴살만 쓰는지 퍽퍽해서 못 먹겠음",
    "그냥 쏘쏘함.",
    "사장님은 친절하신데 알바생이 싸가지가...",
    "직원이 반말하길래 대판 싸우고 나왔다",
    "바퀴벌레 나왔습니다 ㄷ",
    "더럽게 손에 침 바르고 날치알 집음",
    "머리카락이 들어갔는데 직원이 제 머리카락이라며 발뺌하네요",
    "튀김옷 안에서 비닐이 나왔습니다. 식약처에 고발해야 할까요?",
    "데이트 코스로 딱 좋네요.",
    "자유롭고 시끌벅적한 분위기라 2차 회식 자리로 최곱니다",
    "개창렬이네",
    "와 개혜자 ㅋㅋㅋㅋㅋㅋㅋㅋㅋ",
    "국밥에서 비린내가 너무 남",
    "와 치킨이 맛이 없을 수도 있구나 이 집은 치킨무가 제일 맛있음",
    "추석대목이라지만 상이 진짜 행주질 대충 해주시는데 닦인 상에 고춧가루가 ㅜㅜ 갈비탕 고기도 퍽퍽해요",
    "너무 오래간만에 찾은 힐링 맛집 🌸 아주 진한 국물 맛이 일품인 칼국수, 새콤달콤매콤 쫄면, 고소한 누룽밥도 같이 먹는 돌솥비빔밥 😋 푸짐한 양에 마음까지 푸근해지는데 사장님 두분의 따스한 반김에 입가에 미소가 떠나지않는 식사까지 ! 분명 밥먹으러왔는데 힐링하고 갑니다 :) 감사합니다 🥰 다음번에는 같이 못 간 가족구성원 한명 꼭 데리고 갈게요 ! 감기 조심하세요 :)",
]

print("\n=== 신규 리뷰 분석 테스트 ===")
for review in sample_reviews:
    print(f"\n리뷰: {review}")
    analysis = predict_review(review, model, tokenizer)
    for aspect, res in analysis.items():
        print(f"  - {aspect}: {res['판정']} ({res['신뢰도']*100:.1f}%)")
