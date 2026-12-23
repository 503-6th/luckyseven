"""Interactive entry point for place ID and restaurant review collection."""

import logging

from data import common_utils, scraper
from data.database_writer import get_all_place_ids, register_place_ids
from data.summary_statistics import show_summary_statistics


def collect_place_ids() -> None:
    keyword = scraper.get_keyword()
    driver = scraper.create_driver()
    try:
        place_ids = scraper.get_id(driver, keyword)
        register_place_ids(place_ids)
        scraper.save_id_to_json(get_all_place_ids(), keyword)
        logging.info("업체 ID 수집 및 저장 완료: %s", keyword)
    finally:
        driver.quit()


def run_collection_menu() -> None:
    while True:
        print(
            "\n=== 데이터 수집 메뉴 ===\n"
            "1. 매장 정보 수집\n"
            "2. 리뷰 데이터 수집\n"
            "3. place ID 및 리뷰 데이터 모두 수집\n"
            "4. 모든 업장 데이터 수집 (업체별 확인 없이 계속)\n"
            "5. 상위 메뉴로 돌아가기"
        )
        choice = input("수집 메뉴 번호를 선택하세요: ").strip()

        if choice == "1":
            collect_place_ids()
        elif choice == "2":
            scraper.main()
        elif choice == "3":
            collect_place_ids()
            scraper.main()
        elif choice == "4":
            collect_place_ids()
            scraper.main(confirm_each_store=False)
        elif choice == "5":
            return
        else:
            print("1부터 5까지의 번호를 입력하세요.")
            logging.warning("잘못된 메뉴 선택: %s", choice)


def run_menu() -> None:
    while True:
        print(
            "\n=== 초기 메뉴 ===\n"
            "1. 데이터 수집\n"
            "2. 통계\n"
            "3. 나가기"
        )
        choice = input("메뉴 번호를 선택하세요: ").strip()

        if choice == "1":
            run_collection_menu()
        elif choice == "2":
            show_summary_statistics()
        elif choice == "3":
            logging.info("사용자가 프로그램을 종료했습니다.")
            print("프로그램을 종료합니다.")
            return
        else:
            print("1부터 3까지의 번호를 입력하세요.")
            logging.warning("잘못된 메뉴 선택: %s", choice)


def main() -> None:
    common_utils.setup_logging()
    run_menu()


if __name__ == "__main__":
    main()
