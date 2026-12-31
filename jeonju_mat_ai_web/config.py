"""환경 설정, 상수 및 테이블 컬럼 오버라이드 정의."""

import os
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(os.getenv("ENV_FILE") or PROJECT_ROOT / ".env", override=False)

# ============================================================
# MySQL 접속 설정 (기존 02/03 스크립트의 .env 키와 호환)
# ============================================================
DB_CONFIG = {
    "host": (os.getenv("host") or os.getenv("DB_HOST") or "127.0.0.1").strip(),
    "port": int((os.getenv("dbport") or os.getenv("DB_PORT") or "3306").strip() or "3306"),
    "user": (os.getenv("user") or os.getenv("DB_USER") or "root").strip(),
    "password": os.getenv("password") if os.getenv("password") is not None else os.getenv("DB_PASSWORD", ""),
    "database": (os.getenv("dbname") or os.getenv("DB_NAME") or "restaurant_db").strip(),
}

APP_HOST = os.getenv("APP_HOST", "127.0.0.1").strip()
APP_PORT = int(os.getenv("APP_PORT", "8000").strip() or "8000")
FLASK_DEBUG = os.getenv("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes")

# ============================================================
# DB 테이블 목록 (restaurant_db 12개 테이블)
# ============================================================
ALL_TABLES: List[str] = [
    "restaurants",
    "restaurant_information",
    "menus",
    "reviews",
    "review_predictions",
    "restaurants_predictions",
    "reaction_types",
    "reaction_summary",
    "review_reactions",
    "analysis_results",
    "restaurant_collection_state",
    "collection_migrations",
]

# 자동 감지가 빗나가는 컬럼명이 있을 경우 여기서 직접 지정하세요.
# 예: COLUMN_OVERRIDES["menus"]["price"] = "menu_price"
COLUMN_OVERRIDES: Dict[str, Dict[str, str]] = {
    "restaurants": {},
    "restaurant_information": {},
    "menus": {},
    "reviews": {},
    "review_predictions": {},
    "restaurants_predictions": {},
    "reaction_types": {},
    "reaction_summary": {},
    "review_reactions": {},
    "analysis_results": {},
    "restaurant_collection_state": {},
    "collection_migrations": {},
}

# ============================================================
# 도메인 상수 (태그 / 속성 / 가중치)
# ============================================================
PARTY_TAG_LABELS: Dict[str, str] = {
    "인원-혼밥": "1인 (혼밥)",
    "인원-2인": "2인 (연인·데이트)",
    "인원-가족": "3~4인 (가족·소모임)",
    "인원-단체": "5인 이상 (단체·회식)",
}

QUALITY_TAGS: List[str] = ["맛", "서비스", "위생", "가성비", "분위기-조용"]
PARTY_TAGS: List[str] = list(PARTY_TAG_LABELS.keys())
ALL_TAGS: List[str] = QUALITY_TAGS + PARTY_TAGS

SCORE_WEIGHTS: Dict[str, float] = {
    "맛": 0.45,
    "서비스": 0.20,
    "위생": 0.20,
    "가성비": 0.15,
}

ASPECT_TO_DB_COL: Dict[str, str] = {
    "맛": "taste_label",
    "가성비": "value_label",
    "위생": "hygiene_label",
    "서비스": "service_label",
    "인원": "party_size_label",
    "분위기": "atmosphere_label",
}

ALLOWED_TIERS: List[str] = ["대표", "일반", "기본", "미통과"]
