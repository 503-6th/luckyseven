"""Provide shared paths, logging, and JSON helpers for the application.
프로그램에서 공통으로 사용하는 경로, 로깅 및 JSON 기능을 제공합니다.
"""

import json
import logging
import os
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any


WORKING_DIR = Path.cwd()
DATA_DIR = WORKING_DIR / "scraper"
PLACE_ID_PATH = DATA_DIR / "place_id_list2.json"
STORE_INFO_PATH = DATA_DIR / "store_info.json"

def setup_logging() -> None:
    """작업 디렉터리와 데이터 경로를 설정하고 파일·콘솔 로깅을 초기화합니다."""
    global WORKING_DIR, DATA_DIR, PLACE_ID_PATH, STORE_INFO_PATH

    WORKING_DIR = Path.cwd()
    DATA_DIR = WORKING_DIR / "scraper"
    PLACE_ID_PATH = DATA_DIR / "place_id_list2.json"
    STORE_INFO_PATH = DATA_DIR / "store_info.json"

    log_dir = WORKING_DIR / "logs" / datetime.now().strftime("%Y%m%d")
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{datetime.now():%Y%m%d}_log.txt"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s : %(levelname)s - %(message)s")
    if not any(
        isinstance(handler, RotatingFileHandler)
        and Path(handler.baseFilename) == log_path.resolve()
        for handler in root_logger.handlers
    ):
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=10 * 1024 * 1024,
            backupCount=10,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)

    if not any(
        type(handler) is logging.StreamHandler
        for handler in root_logger.handlers
    ):
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        root_logger.addHandler(stream_handler)

    logging.info("실행 경로: %s", WORKING_DIR)


def _load_json_list(path: Path) -> list[Any]:
    """JSON 파일을 읽어 리스트로 반환하고 파일이 없으면 빈 리스트를 반환합니다."""
    if not path.exists():
        return []

    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, list):
        raise ValueError(f"JSON 파일의 최상위 값은 리스트여야 합니다: {path}")
    return data


def save_json(data: Any, path: str | os.PathLike[str], file_name: str, append: bool = True) -> Path:
    """데이터를 JSON 리스트 파일에 추가하거나 새로 저장하고 파일 경로를 반환합니다."""
    output_dir = Path(path)
    output_dir.mkdir(parents=True, exist_ok=True)
    full_path = output_dir / file_name

    existing_data = _load_json_list(full_path) if append else []
    if isinstance(data, list):
        existing_data.extend(data)
    else:
        existing_data.append(data)

    with full_path.open("w", encoding="utf-8") as file:
        json.dump(existing_data, file, ensure_ascii=False, indent=4)
    logging.info("파일 저장 완료: %s", full_path)
    return full_path


def get_place_records() -> dict[str, str | None]:
    """기존 문자열 배열 또는 store/category 객체 배열에서 업체 정보를 읽습니다."""
    if not PLACE_ID_PATH.exists():
        logging.warning("업체 ID 파일이 없습니다: %s", PLACE_ID_PATH)
        return {}

    records: dict[str, str | None] = {}
    for item in _load_json_list(PLACE_ID_PATH):
        if isinstance(item, dict):
            place_id = item.get("store")
            raw_category = item.get("category")
        else:
            place_id = item
            raw_category = None

        if place_id is None:
            continue
        place_id = str(place_id).strip()
        if not place_id:
            continue

        category = (
            str(raw_category).strip()
            if raw_category is not None
            else None
        )
        if category in {"", "미분류"}:
            category = None
        if place_id not in records or category is not None:
            records[place_id] = category

    logging.info("업체 리스트 파일 불러오기 성공: %s개", len(records))
    return records


def get_place_id() -> list[str]:
    """업체 ID 파일에서 공백을 제거한 유효한 업체 ID 목록을 읽습니다."""
    return list(get_place_records())


def get_store_info() -> list[dict[str, Any]]:
    """저장된 업체 정보를 읽고 각 항목이 객체인지 검증합니다."""
    data = _load_json_list(STORE_INFO_PATH)
    if any(not isinstance(item, dict) for item in data):
        raise ValueError(f"업체 정보 파일에 객체가 아닌 항목이 있습니다: {STORE_INFO_PATH}")
    return data


def save_review_json(keyword: str, reviews: list[dict[str, Any]]) -> None:
    """지정한 검색어의 리뷰 목록을 리뷰 JSON 파일에 추가 저장합니다."""
    if not reviews:
        logging.warning("저장할 리뷰 데이터가 없습니다.")
        return

    save_json(reviews, DATA_DIR / "reviews", f"{keyword}_reviews.json")


def save_info_to_json(keyword_dict: list[dict[str, Any]]) -> None:
    """업체 처리 중간 데이터를 임시 JSON 파일에 추가 저장합니다."""
    if not keyword_dict:
        logging.warning("저장할 업체 중간 데이터가 없습니다.")
        return

    save_json(keyword_dict, DATA_DIR, "store_info_temp.json")


def save_keyword_to_json(keyword_dict: list[dict[str, Any]]) -> None:
    """수집이 완료된 업체 데이터를 업체 정보 JSON 파일에 저장합니다."""
    if not keyword_dict:
        logging.warning("저장할 업체 데이터가 없습니다.")
        return

    save_json(keyword_dict, DATA_DIR, STORE_INFO_PATH.name)
