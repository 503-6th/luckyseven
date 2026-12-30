"""Read-only summary statistics for the collected restaurant data.
수집된 업체 데이터의 요약 통계를 조회합니다.
"""

import logging
from typing import Any

import mysql.connector

from .database_connection import connect_database
from .database_writer import ensure_restaurant_columns


SUMMARY_QUERY = """
    SELECT
        (SELECT COUNT(*) FROM reviews) AS total_reviews,
        (SELECT COUNT(*) FROM restaurants) AS total_restaurants,
        (SELECT COUNT(*) FROM reaction_types) AS total_reaction_types,
        AVG(restaurant_review_counts.review_count) AS average_reviews_per_restaurant,
        VAR_POP(restaurant_review_counts.review_count) AS review_count_variance
    FROM (
        SELECT
            restaurants.restaurant_id,
            COUNT(reviews.review_id) AS review_count
        FROM restaurants
        LEFT JOIN reviews
            ON reviews.restaurant_id = restaurants.restaurant_id
        GROUP BY restaurants.restaurant_id
    ) AS restaurant_review_counts
"""

CATEGORY_COUNTS_QUERY = """
    SELECT
        COALESCE(NULLIF(TRIM(category), ''), '미분류') AS category,
        COUNT(*) AS restaurant_count
    FROM restaurants
    GROUP BY COALESCE(NULLIF(TRIM(category), ''), '미분류')
    ORDER BY restaurant_count DESC, category ASC
"""


def get_summary_statistics() -> dict[str, Any]:
    """MySQL에서 전체 수집 건수와 카테고리별 업체 수를 조회합니다."""
    connection = connect_database()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            ensure_restaurant_columns(cursor)
            cursor.execute(SUMMARY_QUERY)
            result = cursor.fetchone()
            if result is None:
                raise RuntimeError("종합 통계 조회 결과가 비어 있습니다.")
            cursor.execute(CATEGORY_COUNTS_QUERY)
            result["category_counts"] = cursor.fetchall()
            return result
        finally:
            cursor.close()
    finally:
        connection.close()


def show_summary_statistics() -> None:
    """종합 통계를 조회해 콘솔에 출력하고 조회 오류를 기록해 안내합니다."""
    try:
        statistics = get_summary_statistics()
    except (mysql.connector.Error, RuntimeError, ValueError) as error:
        logging.exception("종합 통계 조회에 실패했습니다.")
        print(f"종합 통계를 조회할 수 없습니다: {error}")
        return

    average = statistics["average_reviews_per_restaurant"]
    variance = statistics["review_count_variance"]
    average_text = f"{average:.2f}" if average is not None else "계산할 데이터 없음"
    variance_text = f"{variance:.2f}" if variance is not None else "계산할 데이터 없음"
    category_counts = statistics["category_counts"]
    category_lines = (
        "\n".join(
            f"  {item['category']}: {item['restaurant_count']}개"
            for item in category_counts
        )
        if category_counts
        else "  카테고리 데이터 없음"
    )

    print(
        "\n=== 수집 데이터 종합 통계 (MySQL DB) ===\n"
        f"수집된 리뷰 수: {statistics['total_reviews']}개\n"
        f"수집된 업체 수: {statistics['total_restaurants']}개\n"
        f"카테고리별 업체 수:\n{category_lines}\n"
        f"수집된 reaction 종류: {statistics['total_reaction_types']}가지\n"
        f"업체별 평균 리뷰 수: {average_text}개\n"
        f"업체별 리뷰 수 분산(모집단): {variance_text}"
    )
