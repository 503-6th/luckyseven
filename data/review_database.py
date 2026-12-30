"""Read existing review identities from MySQL for incremental collection.
점진적 수집을 위해 MySQL에서 기존 리뷰 식별 정보를 조회합니다.
"""

from typing import Any

if __package__:
    from .database_connection import connect_database
else:
    from database_connection import connect_database


EXISTING_REVIEWS_QUERY = """
    SELECT reviews.reviewer_name, reviews.review_text
    FROM restaurants
    JOIN reviews
        ON reviews.restaurant_id = restaurants.restaurant_id
    WHERE restaurants.place_id = %s
"""


def review_key(reviewer_name: Any, review_text: Any) -> tuple[str | None, str]:
    """작성자명과 리뷰 본문을 정규화해 중복 비교용 키로 만듭니다."""
    if reviewer_name is None or reviewer_name == "NoneData":
        normalized_name = None
    else:
        normalized_name = str(reviewer_name).strip()

    if review_text is None or review_text == "NoneData":
        normalized_text = ""
    else:
        normalized_text = str(review_text).strip()

    return normalized_name, normalized_text


def get_existing_review_keys(place_id: str) -> set[tuple[str | None, str]]:
    """DB에서 해당 업체의 기존 리뷰를 읽어 중복 비교용 키 집합을 반환합니다."""
    connection = connect_database()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(EXISTING_REVIEWS_QUERY, (place_id,))
            rows: list[dict[str, Any]] = cursor.fetchall()
            return {
                review_key(row["reviewer_name"], row["review_text"])
                for row in rows
            }
        finally:
            cursor.close()
    finally:
        connection.close()
