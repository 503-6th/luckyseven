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
    if not path.exists():
        return []

    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, list):
        raise ValueError(f"JSON 파일의 최상위 값은 리스트여야 합니다: {path}")
    return data


def save_json(data: Any, path: str | os.PathLike[str], file_name: str, append: bool = True) -> Path:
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


def get_place_id() -> list[str]:
    if not PLACE_ID_PATH.exists():
        logging.warning("업체 ID 파일이 없습니다: %s", PLACE_ID_PATH)
        return []

    ids = _load_json_list(PLACE_ID_PATH)
    logging.info("업체 리스트 파일 불러오기 성공: %s개", len(ids))
    return [str(place_id).strip() for place_id in ids if str(place_id).strip()]


def get_store_info() -> list[dict[str, Any]]:
    data = _load_json_list(STORE_INFO_PATH)
    if any(not isinstance(item, dict) for item in data):
        raise ValueError(f"업체 정보 파일에 객체가 아닌 항목이 있습니다: {STORE_INFO_PATH}")
    return data


def save_review_json(keyword: str, reviews: list[dict[str, Any]]) -> None:
    if not reviews:
        logging.warning("저장할 리뷰 데이터가 없습니다.")
        return

    save_json(reviews, DATA_DIR / "reviews", f"{keyword}_reviews.json")


def save_info_to_json(keyword_dict: list[dict[str, Any]]) -> None:
    if not keyword_dict:
        logging.warning("저장할 업체 중간 데이터가 없습니다.")
        return

    save_json(keyword_dict, DATA_DIR, "store_info_temp.json")


def save_keyword_to_json(keyword_dict: list[dict[str, Any]]) -> None:
    if not keyword_dict:
        logging.warning("저장할 업체 데이터가 없습니다.")
        return

    save_json(keyword_dict, DATA_DIR, STORE_INFO_PATH.name)


def filter_new_keywords(keywords: list[str]) -> list[str]:
    existing_data = _load_json_list(STORE_INFO_PATH)
    collected_ids = {
        str(item["home"]["place_id"])
        for item in existing_data
        if isinstance(item, dict)
        and isinstance(item.get("home"), dict)
        and item["home"].get("place_id")
    }

    new_keywords = [str(keyword) for keyword in keywords if str(keyword) not in collected_ids]
    logging.info(
        "전체 %s개 중 기수집 %s개 제외 -> %s개 수집 예정",
        len(keywords),
        len(keywords) - len(new_keywords),
        len(new_keywords),
    )
    return new_keywords
