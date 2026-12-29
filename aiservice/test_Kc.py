import os
import json
import torch
import torch.nn as nn
from transformers import AutoTokenizer, ElectraModel, ElectraConfig

SAVE_DIR = "./kcelectra-base-v2022"
MODEL_NAME = "beomi/KcELECTRA-base-v2022"
MAX_LEN = 256

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

with open(os.path.join(SAVE_DIR, "label_maps.json"), "r", encoding="utf-8") as f:
    maps = json.load(f)
    LABEL2ID_MAP = maps["LABEL2ID_MAP"]
    NUM_CLASSES_MAP = maps["NUM_CLASSES_MAP"]

ID2LABEL_MAP = {
    col: {v: k for k, v in mapping.items()}
    for col, mapping in LABEL2ID_MAP.items()
}
TARGET_COLS = list(LABEL2ID_MAP.keys())

class KcElectraMultiAspectClassifier(nn.Module):
    def __init__(self, model_name, num_classes_map, dropout_rate=0.2):
        super().__init__()
        self.config = ElectraConfig.from_pretrained(model_name)
        self.electra = ElectraModel.from_pretrained(model_name, config=self.config)
        self.dropout = nn.Dropout(dropout_rate)
        self.heads = nn.ModuleDict({
            col: nn.Linear(self.config.hidden_size, num_classes)
            for col, num_classes in num_classes_map.items()
        })

    def forward(self, input_ids, attention_mask):
        outputs = self.electra(input_ids=input_ids, attention_mask=attention_mask)
        cls_output = self.dropout(outputs.last_hidden_state[:, 0, :])
        return {col: self.heads[col](cls_output) for col in self.heads.keys()}

tokenizer = AutoTokenizer.from_pretrained(SAVE_DIR)
model = KcElectraMultiAspectClassifier(MODEL_NAME, NUM_CLASSES_MAP).to(device)
model.load_state_dict(torch.load(os.path.join(SAVE_DIR, "best_model.pt"), map_location=device))
model.eval()

def predict_review(text):
    encoding = tokenizer(
        text,
        truncation=True,
        max_length=MAX_LEN,
        padding="max_length",
        return_tensors="pt"
    )
    with torch.no_grad():
        logits = model(
            encoding["input_ids"].to(device),
            encoding["attention_mask"].to(device)
        )

    results = {}
    for col in TARGET_COLS:
        probs = torch.softmax(logits[col], dim=-1).squeeze(0)
        pred_id = int(torch.argmax(probs).item())
        results[col] = {
            "판정": ID2LABEL_MAP[col][pred_id],
            "신뢰도": round(float(probs[pred_id].item()), 4)
        }
    return results

if __name__ == "__main__":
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
    "너무 오래간만에 찾은 힐링 맛집 🌸 아주 진한 국물 맛이 일품인 칼국수, 새콤달콤매콤 쫄면, 고소한 누룽밥도 같이 먹는 돌솥비빔밥 😋 푸짐한 양에 마음까지 푸근해지는데 사장님 두분의 따스한 반김에 입가에 미소가 떠나지않는 식사까지 ! 분명 밥먹으러왔는데 힐링하고 갑니다 :) 감사합니다 🥰 다음번에는 같이 못 간 가족구성원 한명 꼭 데리고 갈게요 ! 감기 조심하세요 :)"
    ]

    print("=== 신규 리뷰 분석 테스트 ===")
    for review in sample_reviews:
        print(f"\n리뷰: {review}")
        for aspect, res in predict_review(review).items():
            print(f"  - {aspect}: {res['판정']} ({res['신뢰도']*100:.1f}%)")
