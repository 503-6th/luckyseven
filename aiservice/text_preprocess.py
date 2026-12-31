"""KcELECTRA 학습(01)·배치 추론(02) 공통 텍스트 전처리 모듈 (표준 라이브러리 전용)."""

import math
import re
import unicodedata
from typing import Optional, Tuple

PREPROCESS_VERSION = "1.0"
DEFAULT_PREPROCESS_MODE = "new_only"
VALID_PREPROCESS_MODES = ("new_only", "all_emoji")

# 한글(완성형/자모), 영문, 숫자가 1자 이상 포함되어야 유효 리뷰로 판단
TEXT_VALID_PATTERN = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9]")

# 이모지 본체(기호·픽토그램·보조 이모지 블록)
_EMOJI_UNIT = (
    r"[\U0001F000-\U0001FAFF"
    r"\u2600-\u27BF"
    r"\u2300-\u23FF"
    r"\u2B00-\u2BFF"
    r"\u2194-\u2195]"
)
_EMOJI_MOD = r"[\U0001F3FB-\U0001F3FF\uFE0E\uFE0F]*"

# 모든 ZWJ 결합 이모지 시퀀스 (예: ❤️‍🔥, 👨‍👩‍👧‍👦, 👩‍⚕️, 🏳️‍🌈)
# new_only 모드에서도 ZWJ만 제거되어 별개 이모지로 쪼개지는 문제를 막기 위해 통째로 제거
ALL_EMOJI_ZWJ_RE = re.compile(
    rf"{_EMOJI_UNIT}{_EMOJI_MOD}(?:\u200D{_EMOJI_UNIT}{_EMOJI_MOD})+"
)

# KcELECTRA v2022 학습 시점 이후 추가된 신형/확장 단일 이모지
NEW_EMOJI_RE = re.compile(
    r"[\U0001FA70-\U0001FAFF\U0001F979\U0001F90C-\U0001F90F\U0001F9E1]+"
)

# 전체 단일 이모지 및 국기(Regional Indicator)
ALL_EMOJI_RE = re.compile(
    r"[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF\U0001F000-\U0001F0FF"
    r"\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF]+"
)

# 피부톤·잔여 ZWJ·변형 선택자·키캡 결합자만 제거
# (라틴 악센트 café 등 보존을 위해 \u0300-\u036F는 제외)
MODIFIER_RE = re.compile(r"[\U0001F3FB-\U0001F3FF\u200D\uFE0E\uFE0F\u20E3]+")

MULTI_SPACE_RE = re.compile(r"[ \t]+")
PUNCT_SPACE_RE = re.compile(r"\s+([.,!?~])")


def get_skip_reason(
    raw_text: object, skip_symbol_only: bool = True
) -> Optional[str]:
    """유효하면 None, 스킵 대상이면 사유 문자열을 반환합니다."""
    if raw_text is None or (isinstance(raw_text, float) and math.isnan(raw_text)):
        return "empty_or_null"
    text = str(raw_text).strip()
    if not text:
        return "empty_or_null"
    if text == "NoneData":
        return "NoneData"
    if skip_symbol_only and not TEXT_VALID_PATTERN.search(text):
        return "symbol_only"
    return None


def is_valid_review_text(
    raw_text: object, skip_symbol_only: bool = True
) -> Tuple[bool, str]:
    """리뷰 유효성 여부와 앞뒤 공백이 제거된 문자열을 반환합니다."""
    if get_skip_reason(raw_text, skip_symbol_only=skip_symbol_only) is not None:
        return False, ""
    return True, str(raw_text).strip()


def clean_review_text(text: str, mode: str = DEFAULT_PREPROCESS_MODE) -> str:
    """KcELECTRA 토크나이징 전 이모지·수식자·중복 공백을 정리합니다."""
    if not isinstance(text, str):
        return ""
    if mode not in VALID_PREPROCESS_MODES:
        raise ValueError(f"Unknown mode: {mode!r} (allowed: {VALID_PREPROCESS_MODES})")

    normalized = unicodedata.normalize("NFC", text)
    if mode == "new_only":
        s = ALL_EMOJI_ZWJ_RE.sub(" ", normalized)
        s = NEW_EMOJI_RE.sub(" ", s)
        s = MODIFIER_RE.sub("", s)
    else:  # "all_emoji"
        s = ALL_EMOJI_ZWJ_RE.sub(" ", normalized)
        s = ALL_EMOJI_RE.sub(" ", s)
        s = MODIFIER_RE.sub("", s)

    lines = [
        PUNCT_SPACE_RE.sub(r"\1", MULTI_SPACE_RE.sub(" ", line).strip())
        for line in s.splitlines()
    ]
    cleaned = "\n".join(lines).strip()
    return cleaned if cleaned else normalized.strip()
