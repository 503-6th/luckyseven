# DB에 업데이트 및 추가 함수 불러오기 / DB저장된 place_id 모두 반환 함수 불러오기
from data.database_writer import get_all_place_ids

# 웹크롤링 하는 함수 불러오기
from data.scraper import (get_homes, get_reviews, get_reaction, get_menus ,get_informations, 
                          _migrate_legacy_json_to_db, create_driver, save_restaurant_to_db,
                          set_collection_status,_sleep_randomly, _confirm_continue
)
from data import common_utils
from typing import Any
import logging, random

def main(*, confirm_each_store: bool = True) -> None:
    """DB에서 수집 업체를 조회해 내용을 업데이트 및 추가하고 JSON 백업을 저장합니다."""
    common_utils.setup_logging()
    _migrate_legacy_json_to_db()
    keywords = [1169175526] # get_all_place_ids()
    if not keywords:
        logging.info("DB에 수집 대기 중인 업체 ID가 없습니다.")
        return

    random.shuffle(keywords)
    ask_before_next = True
    for index, keyword in enumerate(keywords):
        # if not claim_place_id(keyword):
        #     continue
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