"""Interactive entry point for place ID and restaurant review collection."""

import logging

from data import common_utils, scraper
from data.database_backup import create_database_backup
from data.database_writer import (
    get_all_place_id_records,
    get_all_place_ids,
    register_place_ids,
    set_collection_status,
)
from data.reaction_statistics import write_reaction_statistics_json
from data.summary_statistics import show_summary_statistics
from aiservice.sample_masked_reviews import (
    SAMPLE_COUNT_PER_CATEGORY,
    generate_masked_review_samples,
)


def create_backup_file() -> None:
    """DB 전체와 업체별 리뷰를 JSON 백업으로 저장합니다."""
    result = create_database_backup(common_utils.DATA_DIR)
    print(
        "DB 백업 완료: "
        f"테이블 {result['table_count']}개, "
        f"전체 행 {result['row_count']}개, "
        f"리뷰 {result['review_count']}개"
    )
    print(f"테이블 백업: {common_utils.DATA_DIR / 'database_backup'}")
    print(f"리뷰 백업: {common_utils.DATA_DIR / 'reviews'}")


def create_reaction_statistics_file() -> None:
    statistics_path, reviews_path = write_reaction_statistics_json()
    print(f"반응별 통계 JSON 생성 완료: {statistics_path}")
    print(f"반응별 리뷰 상세 JSON 생성 완료: {reviews_path}")


def create_masked_review_sample_file() -> None:
    output_path = generate_masked_review_samples(
        sample_count_per_category=SAMPLE_COUNT_PER_CATEGORY,
        prompt_for_count=SAMPLE_COUNT_PER_CATEGORY is None,
    )
    print(f"마스킹 리뷰 샘플 생성 완료: {output_path}")


def collect_place_ids() -> None:
    keyword = scraper.get_keyword()
    driver = scraper.create_driver()
    try:
        place_ids = scraper.get_id(driver, keyword)
        register_place_ids(place_ids)
        if scraper.save_id_to_json(get_all_place_id_records(), keyword):
            logging.info("업체 ID 수집 및 백업 완료: %s", keyword)
        else:
            logging.warning("업체 ID는 DB에 등록됐지만 백업에 실패했습니다: %s", keyword)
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
            "5. 수집한 업장 데이터 갱신\n"
            "6. 상위 메뉴로 돌아가기"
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
            for place_id in get_all_place_ids():
                set_collection_status(place_id, "pending")

            scraper.main(confirm_each_store=False)
        elif choice == "6":
            return
        else:
            print("1부터 6까지의 번호를 입력하세요.")
            logging.warning("잘못된 메뉴 선택: %s", choice)


def run_statistics_menu() -> None:
    while True:
        print(
            "\n=== 통계 및 샘플링 메뉴 ===\n"
            "1. 수집 데이터 종합 통계\n"
            "2. 반응별 리뷰 통계 JSON 생성\n"
            "3. 마스킹 리뷰 균등 샘플링\n"
            "4. 메인 메뉴로 돌아가기"
        )
        choice = input("통계 메뉴 번호를 선택하세요: ").strip()

        if choice == "1":
            show_summary_statistics()
        elif choice == "2":
            create_reaction_statistics_file()
        elif choice == "3":
            create_masked_review_sample_file()
        elif choice == "4":
            return
        else:
            print("1부터 4까지의 번호를 입력하세요.")
            logging.warning("잘못된 메뉴 선택: %s", choice)


def run_menu() -> None:
    while True:
        print(
            "\n=== Lucky Seven ===\n"
            "1. 데이터 수집\n"
            "2. 백업 파일 만들기\n"
            "3. 통계 및 샘플링\n"
            "4. 나가기"
        )
        choice = input("메뉴 번호를 선택하세요: ").strip()

        if choice == "1":
            run_collection_menu()
        elif choice == "2":
            create_backup_file()
        elif choice == "3":
            run_statistics_menu()
        elif choice == "4":
            logging.info("사용자가 프로그램을 종료했습니다.")
            print("프로그램을 종료합니다.")
            return
        else:
            print("1부터 4까지의 번호를 입력하세요.")
            logging.warning("잘못된 메뉴 선택: %s", choice)


def main() -> None:
    common_utils.setup_logging()
    run_menu()


if __name__ == "__main__":
    main()
