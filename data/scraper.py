"""Collect restaurant details, menus, reviews, and reactions from Naver Place.
네이버 플레이스에서 업체 정보, 메뉴, 리뷰 및 반응을 수집합니다.
"""

import calendar
import json
import logging
import random
import re
import time
from datetime import date
from typing import Any, Literal
from urllib.parse import quote

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

if __package__:
    from . import common_utils
    from .database_writer import (
        claim_place_id,
        get_pending_place_ids,
        legacy_json_migration_complete,
        mark_legacy_json_migration_complete,
        register_place_ids,
        save_restaurant_to_db,
        set_collection_status,
        is_working_time_text,
    )
    from .review_database import get_existing_review_keys, review_key
    from .selector_manager import SelectorManager
else:
    import common_utils
    from database_writer import (
        claim_place_id,
        get_pending_place_ids,
        legacy_json_migration_complete,
        mark_legacy_json_migration_complete,
        register_place_ids,
        save_restaurant_to_db,
        set_collection_status,
        is_working_time_text,
    )
    from review_database import get_existing_review_keys, review_key
    from selector_manager import SelectorManager


sm = SelectorManager()
NONE_DATA = "NoneData"
REVIEW_DATE_PATTERN = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")


def _review_cutoff_date(today: date | None = None) -> date:
    """설정된 개월 수만큼 과거로 이동한 리뷰 수집 기준일을 계산합니다."""
    if today is None:
        today = date.today()

    months = sm.get_nonnegative_int("review", "date_limit_months")
    month_index = today.year * 12 + today.month - 1 - months
    year, month_index = divmod(month_index, 12)
    month = month_index + 1
    day = min(today.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _read_review_date(card: Any) -> tuple[str, date | None]:
    """리뷰 카드에서 날짜 텍스트를 찾아 원문과 날짜 객체를 함께 반환합니다."""
    date_selector = sm.get("review", "date")
    try:
        date_elements = card.find_elements(By.CSS_SELECTOR, date_selector)
        for date_element in date_elements:
            candidate = date_element.text.strip()
            match = REVIEW_DATE_PATTERN.search(candidate)
            if match is None:
                continue
            try:
                review_date = date(*(int(part) for part in match.groups()))
            except ValueError:
                logging.warning(
                    "리뷰 작성일을 날짜로 변환하지 못했습니다: %s", candidate
                )
                continue
            return candidate, review_date
    except WebDriverException:
        logging.info("리뷰 작성일 수집 실패", exc_info=True)
        return NONE_DATA, None

    return NONE_DATA, None


# 변경 이유: 크롤링 대기 시간을 코드 수정 없이 html_selectors.json에서 조절합니다.
def _sleep_for(key: str) -> None:
    """설정된 고정 대기 시간만큼 실행을 일시 중지합니다."""
    time.sleep(sm.get_wait_seconds(key))


def _sleep_randomly(key: str) -> None:
    """설정된 최소·최대 범위에서 임의로 선택한 시간만큼 실행을 쉽니다."""
    time.sleep(random.uniform(*sm.get_wait_range(key)))


def get_keyword() -> str:
    """사용자에게 검색어를 입력받고 비어 있지 않은지 확인해 반환합니다."""
    keyword = input("검색 키워드를 입력하세요: ").strip()
    if not keyword:
        raise ValueError("검색 키워드는 비워둘 수 없습니다.")
    return keyword


def create_driver() -> webdriver.Chrome:
    """이미지 로딩을 비활성화한 Chrome WebDriver를 생성해 반환합니다."""
    options = Options()
    options.add_experimental_option(
        "prefs", {"profile.managed_default_content_settings.images": 2}
    )
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-dev-shm-usage")
    try:
        driver = webdriver.Chrome(options=options)
    except Exception as error:
        logging.exception("크롬 브라우저를 실행할 수 없습니다.")
        raise RuntimeError("Chrome WebDriver 시작 실패") from error
    logging.info("크롬 브라우저가 시작되었습니다.")
    return driver


def get_id(driver: webdriver.Chrome, keyword: str) -> dict[str, str]:
    """검색 결과에서 업체 ID와 카테고리를 중복 없이 수집합니다."""
    place_categories: dict[str, str] = {}
    url = (
        "https://pcmap.place.naver.com/restaurant/list?"
        f"query={quote(keyword)}&x=127.133088&y=35.837424"
    )
    driver.get(url)

    while True:
        try:
            scroll_selector = sm.get("place_id", "scroll_container")
            scroll_container = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, scroll_selector)
                )
            )

            last_height = driver.execute_script(
                "return arguments[0].scrollHeight", scroll_container
            )
            while True:
                driver.execute_script(
                    "arguments[0].scrollTop = arguments[0].scrollHeight",
                    scroll_container,
                )
                _sleep_for("place_id_scroll")
                new_height = driver.execute_script(
                    "return arguments[0].scrollHeight", scroll_container
                )
                if new_height == last_height:
                    break
                last_height = new_height

            items_selector = sm.get("place_id", "items")
            result_items = driver.find_elements(By.CSS_SELECTOR, items_selector)
            for item in result_items:
                try:
                    id_links = item.find_elements(
                        By.CSS_SELECTOR, sm.get("place_id", "id_link")
                    )
                    if not id_links:
                        continue
                    raw_text = id_links[0].get_attribute("data-nlog-params")
                    if not raw_text:
                        continue
                    place_id = json.loads(raw_text).get("place_id")
                except json.JSONDecodeError:
                    logging.warning("업체 ID 데이터를 JSON으로 읽지 못했습니다.")
                    continue
                except Exception:
                    logging.warning(
                        "검색 결과에서 업체 ID를 읽지 못했습니다.",
                        exc_info=True,
                    )
                    continue
                if not place_id:
                    continue

                place_id = str(place_id).strip()
                if not place_id:
                    continue

                category = "미분류"
                try:
                    category_elements = item.find_elements(
                        By.CSS_SELECTOR, sm.get("place_id", "category")
                    )
                    if category_elements:
                        category = (
                            category_elements[0].get_attribute("textContent")
                            or category_elements[0].text
                            or ""
                        ).strip() or "미분류"
                except Exception:
                    logging.warning(
                        "업체 카테고리 수집 실패: %s", place_id, exc_info=True
                    )

                previous_category = place_categories.get(place_id)
                if previous_category is None or (
                    previous_category == "미분류" and category != "미분류"
                ):
                    place_categories[place_id] = category

            next_selector = sm.get("place_id", "next_button_xpath")
            next_button = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.XPATH, next_selector))
            )
            if next_button.get_attribute("aria-disabled") == "true":
                break
            next_button.click()
            _sleep_for("place_id_next_page")
        except Exception:
            logging.info("업체 검색 페이지 수집을 종료합니다.", exc_info=True)
            break

    logging.info(
        "검색어 '%s'에서 업체 ID·카테고리 %s개를 수집했습니다.",
        keyword,
        len(place_categories),
    )
    return place_categories


def save_id_to_json(
    place_records: list[str | dict[str, Any]] | dict[str, str | None],
    keyword: str | None = None,
) -> bool:
    """DB에서 전달받은 업체 ID와 카테고리를 JSON 백업으로 덮어씁니다."""
    del keyword  # 기존 호출 형식과의 호환을 위해 인자를 유지합니다.
    place_categories: dict[str, str] = {}
    source = (
        (
            {"store": place_id, "category": category}
            for place_id, category in place_records.items()
        )
        if isinstance(place_records, dict)
        else iter(place_records)
    )
    for record in source:
        if isinstance(record, dict):
            if "store" not in record:
                raise ValueError("업체 백업 객체에 store 필드가 없습니다.")
            place_id = record["store"]
            raw_category = record.get("category")
        else:
            place_id = record
            raw_category = None

        if place_id is None:
            continue
        place_id = str(place_id).strip()
        if not place_id:
            continue
        category = (
            str(raw_category).strip()
            if raw_category is not None
            else ""
        ) or "미분류"
        previous_category = place_categories.get(place_id)
        if previous_category is None or (
            previous_category == "미분류" and category != "미분류"
        ):
            place_categories[place_id] = category

    backup_records = [
        {"store": place_id, "category": category}
        for place_id, category in place_categories.items()
    ]

    try:
        common_utils.save_json(
            backup_records,
            common_utils.DATA_DIR,
            common_utils.PLACE_ID_PATH.name,
            append=False,
        )
    except (OSError, TypeError, ValueError):
        logging.exception("DB 업체 ID는 등록됐지만 JSON 백업에 실패했습니다.")
        return False
    logging.info(
        "DB에서 조회한 업체 ID·카테고리 %s개를 JSON으로 백업했습니다.",
        len(backup_records),
    )
    return True


def _migrate_legacy_json_to_db() -> None:
    """기존 JSON 데이터를 한 번만 DB로 이관해 기존 수집 상태를 보존합니다."""
    if legacy_json_migration_complete():
        return

    place_records = common_utils.get_place_records()
    existing_stores = common_utils.get_store_info()
    register_place_ids(place_records)

    imported_stores = 0
    for store in existing_stores:
        home = store.get("home")
        if isinstance(home, dict) and home.get("place_id"):
            save_restaurant_to_db(store)
            imported_stores += 1

    mark_legacy_json_migration_complete()
    logging.info(
        "기존 JSON 데이터를 DB로 이관했습니다: 업체 %s개, place ID %s개",
        imported_stores,
        len(place_records),
    )


def _element_text(
    driver: webdriver.Chrome,
    category: str,
    key: str,
    timeout: int = 3,
) -> str:
    """설정된 선택자로 요소를 기다린 뒤 텍스트를 읽어 반환합니다."""
    selector = sm.get(category, key)
    element = WebDriverWait(driver, timeout).until(
        EC.presence_of_element_located((By.CSS_SELECTOR, selector))
    )
    return element.text.strip() or NONE_DATA


def get_homes(driver: webdriver.Chrome, keyword: str) -> dict[str, str]:
    """업체 홈 페이지에서 이름·주소·연락처·분류·영업시간을 수집합니다."""
    home: dict[str, str] = {
        "name": NONE_DATA,
        "place_id": str(keyword),
        "address": NONE_DATA,
        "category": NONE_DATA,
        "phone": NONE_DATA,
        "working_time": NONE_DATA,
    }
    driver.get(f"https://pcmap.place.naver.com/restaurant/{keyword}/home")
    _sleep_for("home_page")

    for key in ("name", "category", "address", "phone"):
        try:
            value = _element_text(driver, "home", key)
            if key == "category" and is_working_time_text(value):
                logging.warning(
                    "업체 분류에 영업시간 텍스트가 반환되어 제외합니다: %s",
                    keyword,
                )
                continue
            home[key] = value
        except Exception:
            logging.warning("%s 정보 수집 실패: %s", key, keyword, exc_info=True)

    try:
        toggle_selector = sm.get("home", "time_toggle")
        driver.find_element(By.CSS_SELECTOR, toggle_selector).click()
        _sleep_for("home_toggle")
        home["working_time"] = _element_text(
            driver, "home", "working_time", timeout=5
        ).replace("\n", " ")
    except Exception:
        logging.warning("영업 시간 수집 실패: %s", keyword, exc_info=True)

    logging.info("업체 홈 정보 수집 완료: %s", keyword)
    # 다음 수집 상세 페이지 넘어가기전 대기 코드 추가
    _sleep_randomly("collection_next")
    return home


def get_menus(driver: webdriver.Chrome, keyword: str) -> dict[str, dict[str, str]]:
    """업체 메뉴 페이지에서 메뉴명·설명·가격을 수집해 딕셔너리로 반환합니다."""
    menu_dict: dict[str, dict[str, str]] = {}
    driver.get(f"https://pcmap.place.naver.com/restaurant/{keyword}/menu/list")
    _sleep_for("menu_page")

    try:
        menu_items = WebDriverWait(driver, 5).until(
            EC.presence_of_all_elements_located(
                (By.CSS_SELECTOR, sm.get("menu", "container"))
            )
        )
    except Exception:
        logging.warning("메뉴 목록을 찾지 못했습니다: %s", keyword, exc_info=True)
        return menu_dict

    for item in menu_items:
        try:
            name_text = item.find_element(
                By.CSS_SELECTOR, sm.get("menu", "name")
            ).text
            name = re.sub(
                r"[^가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9\s.,!?()~/_:-]", "", name_text
            ).strip() or NONE_DATA
        except Exception:
            logging.warning("메뉴 이름 수집 실패", exc_info=True)
            name = NONE_DATA

        try:
            info_text = item.find_element(
                By.CSS_SELECTOR, sm.get("menu", "info")
            ).text
            info = re.sub(
                r"[^가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9\s.,!?()~/_:-]", "", info_text
            ).replace(",", " ")
            info = re.sub(r"\s+", " ", info).strip() or NONE_DATA
        except Exception:
            logging.warning("메뉴 설명 수집 실패", exc_info=True)
            info = NONE_DATA

        try:
            price = item.find_element(
                By.CSS_SELECTOR, sm.get("menu", "price")
            ).text.replace(",", "").strip() or NONE_DATA
        except Exception:
            logging.warning("메뉴 가격 수집 실패", exc_info=True)
            price = NONE_DATA

        menu_dict[name] = {"menu_content": info, "price": price}

    logging.info("메뉴 %s개 수집 완료: %s", len(menu_dict), keyword)
    # 다음 수집 상세 페이지 넘어가기전 대기 코드 추가
    _sleep_randomly("collection_next")
    return menu_dict


def get_informations(driver: webdriver.Chrome, keyword: str) -> list[str]:
    """업체 상세정보 페이지에서 서비스와 상세 설명 텍스트를 수집합니다."""
    information_list: list[str] = []
    driver.get(
        f"https://pcmap.place.naver.com/restaurant/{keyword}/information"
    )
    _sleep_for("information_page")

    for key in ("service", "details"):
        try:
            selector = sm.get("information", key)
            elements = WebDriverWait(driver, 3).until(
                EC.presence_of_all_elements_located((By.CSS_SELECTOR, selector))
            )
            for element in elements:
                text = (
                    element.text.replace("\n", " ")
                    .replace("\\", "")
                    .replace("내용 더보기", "")
                )
                text = re.sub(r"\s+", " ", text).strip()
                if text:
                    information_list.append(text)
        except Exception:
            logging.info(
                "상세정보 '%s'를 찾지 못했거나 비어 있습니다: %s",
                key,
                keyword,
            )
    # 다음 수집 상세 페이지 넘어가기전 대기 코드 추가
    _sleep_randomly("collection_next")
    return information_list or [NONE_DATA]


def get_reviews(driver: webdriver.Chrome, keyword: str) -> list[dict[str, str]]:
    """최근 리뷰를 기준일과 DB 중복 여부에 따라 수집하고 중간 결과를 저장합니다."""
    review_list: list[dict[str, str]] = []
    pending_reviews: list[dict[str, str]] = []
    processed_count = 0
    more_click_count = 0
    existing_review_keys = get_existing_review_keys(keyword)
    cutoff_date = _review_cutoff_date()
    logging.info(
        "리뷰 수집 기준일: %s (오늘 기준 %s개월)",
        cutoff_date,
        sm.get_nonnegative_int("review", "date_limit_months"),
    )

    try:
        WebDriverWait(driver, 5).until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, sm.get("review", "list_root"))
            )
        )
    except Exception:
        logging.warning("리뷰 목록을 찾지 못했습니다: %s", keyword, exc_info=True)
        return review_list

    try:
        while True:
            cards = driver.find_elements(
                By.CSS_SELECTOR, sm.get("review", "list_container")
            )
            new_cards = cards[processed_count:]
            stop_collection = False
            for card in new_cards:
                review_date_text, review_date_value = _read_review_date(card)
                if review_date_value is None:
                    logging.warning(
                        "리뷰 작성일을 확인할 수 없어 날짜 제한을 보장할 수 없습니다. "
                        "수집을 중단합니다: %s",
                        keyword,
                    )
                    stop_collection = True
                    break
                if review_date_value < cutoff_date:
                    logging.info(
                        "리뷰 수집 기준일(%s)보다 오래된 리뷰를 만나 수집을 종료합니다: %s",
                        cutoff_date,
                        keyword,
                    )
                    stop_collection = True
                    break

                review: dict[str, str] = {}
                for field in ("user", "rating", "text", "reaction"):
                    try:
                        text = card.find_element(
                            By.CSS_SELECTOR, sm.get("review", field)
                        ).text
                        if field == "reaction":
                            text = text.replace("\n", "&")
                        elif field in ("user", "text"):
                            text = re.sub(r"\s+", " ", text)
                        review[field] = text.strip() or NONE_DATA
                    except Exception:
                        logging.info("리뷰 필드 수집 실패: %s", field)
                        review[field] = NONE_DATA

                review_item = {
                    "user": review["user"],
                    "rating": review["rating"],
                    "review_text": review["text"],
                    "reaction": review["reaction"],
                    "review_date": review_date_text,
                }
                key = review_key(
                    review_item["user"],
                    review_item["review_text"],
                )
                is_legacy_unknown_reviewer_duplicate = (
                    bool(key[1]) and ("unknown", key[1]) in existing_review_keys
                )
                if key[1] and (
                    key in existing_review_keys
                    or is_legacy_unknown_reviewer_duplicate
                ):
                    logging.info(
                        "DB에 저장된 중복 리뷰를 확인하여 업체 리뷰 수집을 종료합니다: %s",
                        keyword,
                    )
                    stop_collection = True
                    break

                review_list.append(review_item)
                pending_reviews.append(review_item)
                processed_count += 1

                driver.execute_script(
                    'arguments[0].style.cssText += "content-visibility: auto; '
                    'contain-intrinsic-size: auto 400px;"',
                    card,
                )
                if len(pending_reviews) >= 10:
                    try:
                        common_utils.save_review_json(keyword, pending_reviews)
                    except (OSError, TypeError, ValueError):
                        logging.exception(
                            "리뷰 DB 저장 전 JSON 백업에 실패했습니다: %s",
                            keyword,
                        )
                    pending_reviews = []

            if stop_collection:
                break

            try:
                more_button = WebDriverWait(driver, 3).until(
                    EC.presence_of_element_located(
                        (By.CSS_SELECTOR, sm.get("review", "more_button"))
                    )
                )
            except Exception:
                break

            driver.execute_script(
                "window.scrollTo(0, document.body.scrollHeight);"
            )
            more_button.click()
            more_click_count += 1
            if more_click_count % 30 == 0:
                _sleep_randomly("review_more_long")
            else:
                _sleep_randomly("review_more")

            try:
                WebDriverWait(driver, 5).until(
                    lambda current_driver: len(
                        current_driver.find_elements(
                            By.CSS_SELECTOR, sm.get("review", "list_container")
                        )
                    )
                    > processed_count
                )
            except Exception:
                break
    except Exception:
        logging.exception("리뷰 수집 중 오류 발생: %s", keyword)
        pending_reviews.append(
            {
                "user": "SYSTEM_ERROR",
                "rating": NONE_DATA,
                "review_text": "오류로 인해 더 이상 수집할 수 없습니다.",
                "reaction": "오류 상세 내용은 로그를 확인하세요.",
                "review_date": NONE_DATA,
            }
        )

    if pending_reviews:
        try:
            common_utils.save_review_json(keyword, pending_reviews)
        except (OSError, TypeError, ValueError):
            logging.exception(
                "리뷰 DB 저장 전 JSON 백업에 실패했습니다: %s",
                keyword,
            )
    logging.info("리뷰 %s개 수집 완료: %s", len(review_list), keyword)
    # 다음 수집 상세 페이지 넘어가기전 대기 코드 추가
    _sleep_randomly("collection_next")
    return review_list


def get_reaction(driver: webdriver.Chrome, keyword: str) -> dict[str, list[str]]:
    """리뷰 페이지에서 전체 반응 문구와 각 반응의 개수를 수집합니다."""
    reaction_data: dict[str, list[str]] = {"text": [], "count": []}
    driver.get(
        "https://pcmap.place.naver.com/restaurant/"
        f"{keyword}/review/visitor?reviewSort=recent"
    )
    _sleep_for("review_page")

    try:
        while True:
            more_button = WebDriverWait(driver, 3).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, sm.get("reaction", "more_button"))
                )
            )
            if more_button.text.strip() != "더보기":
                break
            more_button.click()
            _sleep_randomly("reaction_more")
    except Exception:
        logging.info("추가 반응 항목이 없거나 더보기 버튼을 찾지 못했습니다.")

    try:
        contents = driver.find_elements(
            By.CSS_SELECTOR, sm.get("reaction", "text")
        )
        reaction_data["text"] = [
            item.text.replace('"', "").strip()
            for item in contents
            if item.text.strip()
        ]
        counts = driver.find_elements(
            By.CSS_SELECTOR, sm.get("reaction", "count")
        )
        blind_selector = sm.get("reaction", "blind")
        for item in counts:
            count_text = item.text
            blind_elements = item.find_elements(By.CSS_SELECTOR, blind_selector)
            if blind_elements:
                count_text = count_text.replace(blind_elements[0].text, "")
            reaction_data["count"].append(count_text.strip())
    except Exception:
        logging.exception("반응 집계 수집 실패: %s", keyword)

    # 다음 수집 상세 페이지 넘어가기전 대기 코드 추가
    _sleep_randomly("collection_next")
    return reaction_data


def _confirm_continue(keyword: str) -> Literal["continue", "stop", "automatic"]:
    """다음 업체 수집을 계속할지, 자동 진행할지 사용자에게 묻습니다."""
    try:
        response = input(
            f"{keyword} 수집 완료. 다음 업장도 계속 수집할까요? "
            "[y/N/a] (a: 이후 묻지 않고 계속): "
        ).strip().lower()
    except EOFError:
        response = ""

    if response in {"y", "yes"}:
        return "continue"
    if response in {"a", "all"}:
        logging.info("사용자 선택으로 남은 업체를 묻지 않고 계속 수집합니다.")
        return "automatic"

    logging.info("사용자 응답이 없어 남은 업장 수집을 종료합니다.")
    return "stop"


def main(*, confirm_each_store: bool = True) -> None:
    """DB에서 미수집 업체를 조회해 수집하고 JSON 백업을 저장합니다."""
    common_utils.setup_logging()
    _migrate_legacy_json_to_db()
    keywords = get_pending_place_ids()
    if not keywords:
        logging.info("DB에 수집 대기 중인 업체 ID가 없습니다.")
        return

    random.shuffle(keywords)
    ask_before_next = True
    for index, keyword in enumerate(keywords):
        if not claim_place_id(keyword):
            continue
        driver = None
        try:
            driver = create_driver()
            keyword_dict: dict[str, Any] = {
                # 페이지 요청횟수 줄이기 위해 '"total_reaction": get_reaction(driver, keyword),' 순서 바꿈
                "home": get_homes(driver, keyword),
                "menu": get_menus(driver, keyword),
                "information": get_informations(driver, keyword),
                "total_reaction": get_reaction(driver, keyword),
                "review": [],
            }
            try:
                common_utils.save_info_to_json([keyword_dict])
            except (OSError, TypeError, ValueError):
                logging.exception(
                    "업체 중간 JSON 백업에 실패했지만 DB 수집을 계속합니다: %s",
                    keyword,
                )
            keyword_dict["review"] = get_reviews(driver, keyword)
            save_restaurant_to_db(keyword_dict)
            try:
                common_utils.save_keyword_to_json([keyword_dict])
            except (OSError, TypeError, ValueError):
                logging.exception(
                    "DB 저장은 완료했지만 JSON 백업 저장에 실패했습니다: %s",
                    keyword,
                )
            logging.info("업체 수집 및 저장 완료: %s", keyword)
        except Exception:
            logging.exception("업체 수집 실패: %s", keyword)
            set_collection_status(keyword, "failed")
        finally:
            if driver is not None:
                driver.quit()
            _sleep_randomly("between_restaurants")

        if index < len(keywords) - 1 and confirm_each_store and ask_before_next:
            decision = _confirm_continue(keyword)
            if decision == "stop":
                break
            if decision == "automatic":
                ask_before_next = False


if __name__ == "__main__":
    main()
