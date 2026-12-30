"""Persist collected place and restaurant data to MySQL.
수집한 장소 및 업체 데이터를 MySQL에 저장합니다.
"""

import logging
import re
from datetime import date, datetime
from typing import Any, Literal

if __package__:
    from .database_connection import connect_database
else:
    from database_connection import connect_database


NONE_DATA = "NoneData"
WORKING_TIME_TEXT_PATTERN = re.compile(
    r"(?:[0-9]{1,2}:[0-9]{2}\s*[-~]\s*[0-9]{1,2}:[0-9]{2}"
    r"|영업|라스트\s*오더|브레이크\s*타임|휴무|접기)"
)
CollectionStatus = Literal["pending", "in_progress", "completed", "failed"]
COLLECTION_STATE_TABLE = "restaurant_collection_state"
MIGRATION_TABLE = "collection_migrations"
LEGACY_JSON_MIGRATION = "legacy_json_import_v1"
COLLECTION_CLAIM_TIMEOUT_HOURS = 24
RESTAURANT_COLUMNS_TO_ENSURE = {
    "category": "TEXT NULL",
    "working_time": "TEXT NULL",
}


def ensure_restaurant_columns(cursor: Any) -> None:
    """고정된 업체 컬럼만 확인하고 누락된 컬럼을 추가합니다."""
    cursor.execute(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
        """,
        ("restaurants",),
    )
    rows = cursor.fetchall()
    existing_columns = {
        row["COLUMN_NAME"] if isinstance(row, dict) else row[0]
        for row in rows
    }
    if not existing_columns:
        raise RuntimeError(
            "restaurants 테이블이 없습니다. 기본 DB 스키마를 먼저 준비하세요."
        )

    for column_name, definition in RESTAURANT_COLUMNS_TO_ENSURE.items():
        if column_name in existing_columns:
            continue
        cursor.execute(
            f"ALTER TABLE restaurants ADD COLUMN `{column_name}` {definition}"
        )
        existing_columns.add(column_name)
        logging.info("DB 컬럼을 추가했습니다: restaurants.%s", column_name)


def _ensure_collection_tables(cursor: Any) -> None:
    """업체 수집 상태와 레거시 JSON 이관 여부를 기록할 테이블을 준비합니다."""
    cursor.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {COLLECTION_STATE_TABLE} (
            place_id VARCHAR(100) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'pending',
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ON UPDATE CURRENT_TIMESTAMP,
            PRIMARY KEY (place_id),
            KEY idx_collection_status (status)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """
    )
    cursor.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {MIGRATION_TABLE} (
            migration_key VARCHAR(100) NOT NULL,
            applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (migration_key)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """
    )


def _set_collection_status(
    cursor: Any, place_id: str, status: CollectionStatus
) -> None:
    """업체 수집 상태를 추가하거나 갱신하고 마지막 변경 시각을 업데이트합니다."""
    cursor.execute(
        f"""
        INSERT INTO {COLLECTION_STATE_TABLE} (place_id, status)
        VALUES (%s, %s)
        ON DUPLICATE KEY UPDATE
            status = VALUES(status),
            updated_at = CURRENT_TIMESTAMP
        """,
        (place_id, status),
    )


def _clean_text(value: Any) -> str | None:
    """누락 표식을 None으로 바꾸고 나머지 값을 공백 정리한 문자열로 반환합니다."""
    if value is None or value == NONE_DATA:
        return None
    return str(value).strip()


def _clean_category(value: Any) -> str | None:
    """분류 미확인 표시는 제외하고 실제 업체 분류만 반환합니다."""
    category = _clean_text(value)
    if category in {"", "미분류"} or is_working_time_text(category or ""):
        return None
    return category


def is_working_time_text(value: str) -> bool:
    """영업시간 특유의 표현이 포함된 텍스트인지 확인합니다."""
    return WORKING_TIME_TEXT_PATTERN.search(value) is not None


def _clean_price(value: Any) -> int | None:
    """가격 문자열에서 숫자만 추출해 정수로 변환합니다."""
    if value is None or value == NONE_DATA:
        return None
    digits = re.sub(r"[^0-9]", "", str(value))
    return int(digits) if digits else None


def _clean_rating(value: Any) -> float | None:
    """평점 값에서 첫 숫자 또는 소수 숫자를 찾아 실수로 변환합니다."""
    if value is None or value == NONE_DATA:
        return None
    match = re.search(r"\d+(?:\.\d+)?", str(value))
    return float(match.group()) if match else None


def _clean_date(value: Any) -> date | None:
    """MySQL DATE 컬럼용 날짜를 반환하고 결측값은 SQL NULL로 처리합니다."""
    if value is None:
        return None
    date_text = str(value).strip()
    if date_text.casefold() in {
        "",
        NONE_DATA.casefold(),
        "none",
        "null",
        "nan",
        "nat",
        "<na>",
    }:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    date_text = re.sub(
        r"\s*(월요일|화요일|수요일|목요일|금요일|토요일|일요일)$",
        "",
        date_text,
    )
    for date_format in ("%Y년 %m월 %d일", "%Y.%m.%d.", "%Y.%m.%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_text, date_format).date()
        except ValueError:
            continue
    return None


def _clean_reactions(value: Any) -> list[str]:
    """반응 값을 문자열 목록으로 정리하고 누락 표식이나 빈 항목을 제외합니다."""
    if not value or value == NONE_DATA:
        return []
    values = value if isinstance(value, list) else str(value).split("&")
    return [
        str(item).strip()
        for item in values
        if item and str(item).strip() != NONE_DATA
    ]


def _get_reaction_id(cursor: Any, reaction_name: str) -> int:
    """반응 종류를 조회하고 없으면 추가한 뒤 해당 ID를 반환합니다."""
    cursor.execute(
        """
        SELECT reaction_id
        FROM reaction_types
        WHERE reaction_name = %s
        """,
        (reaction_name,),
    )
    result = cursor.fetchone()
    if result:
        return result["reaction_id"]

    cursor.execute(
        """
        INSERT INTO reaction_types (reaction_name)
        VALUES (%s)
        """,
        (reaction_name,),
    )
    return cursor.lastrowid


def register_place_ids(
    place_ids: list[str] | dict[str, str | None],
) -> int:
    """업체 ID와 선택적으로 수집한 카테고리를 DB에 등록합니다."""
    source = (
        place_ids.items()
        if isinstance(place_ids, dict)
        else ((place_id, None) for place_id in place_ids)
    )
    place_categories: dict[str, str | None] = {}
    for raw_place_id, raw_category in source:
        place_id = str(raw_place_id).strip()
        if not place_id:
            continue
        category = _clean_category(raw_category)
        if place_id not in place_categories or category is not None:
            place_categories[place_id] = category

    if not place_categories:
        return 0

    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor()
        ensure_restaurant_columns(cursor)
        _ensure_collection_tables(cursor)
        for place_id, category in place_categories.items():
            placeholder_name = f"미수집 업체 ({place_id})"[:100]
            cursor.execute(
                """
                INSERT INTO restaurants (name, category, place_id)
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    place_id = VALUES(place_id),
                    category = COALESCE(VALUES(category), category)
                """,
                (placeholder_name, category, place_id),
            )
            cursor.execute(
                f"""
                INSERT INTO {COLLECTION_STATE_TABLE} (place_id, status)
                SELECT place_id,
                    CASE
                        WHEN name LIKE %s THEN 'pending'
                        ELSE 'completed'
                    END
                FROM restaurants
                WHERE place_id = %s
                ON DUPLICATE KEY UPDATE place_id = VALUES(place_id)
                """,
                ("미수집 업체 (%", place_id),
            )
        connection.commit()
        logging.info(
            "place ID %s개와 카테고리를 DB에 등록했습니다.",
            len(place_categories),
        )
        return len(place_categories)
    except Exception:
        connection.rollback()
        logging.exception("place ID DB 등록에 실패했습니다.")
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_all_place_ids() -> list[str]:
    """DB에 등록된 업체 ID를 모두 반환합니다."""
    connection = connect_database()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT place_id
                FROM restaurants
                WHERE place_id IS NOT NULL
                ORDER BY restaurant_id
                """
            )
            return [row["place_id"] for row in cursor.fetchall()]
        finally:
            cursor.close()
    finally:
        connection.close()


def get_all_place_id_records() -> list[dict[str, str | None]]:
    """DB의 전체 업체 ID와 카테고리를 백업용으로 반환합니다."""
    connection = connect_database()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            ensure_restaurant_columns(cursor)
            cursor.execute(
                """
                SELECT place_id AS store, category
                FROM restaurants
                WHERE place_id IS NOT NULL
                ORDER BY restaurant_id
                """
            )
            return cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()


def get_pending_place_ids() -> list[str]:
    """완료되지 않은 업체 ID를 DB에서 조회합니다."""
    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        ensure_restaurant_columns(cursor)
        _ensure_collection_tables(cursor)
        cursor.execute(
            f"""
            SELECT restaurants.place_id
            FROM restaurants
            LEFT JOIN {COLLECTION_STATE_TABLE}
                ON {COLLECTION_STATE_TABLE}.place_id = restaurants.place_id
            WHERE restaurants.place_id IS NOT NULL
              AND (
                    {COLLECTION_STATE_TABLE}.status IN
                        ('pending', 'failed')
                    OR (
                        {COLLECTION_STATE_TABLE}.status = 'in_progress'
                        AND {COLLECTION_STATE_TABLE}.updated_at
                            < CURRENT_TIMESTAMP
                                - INTERVAL {COLLECTION_CLAIM_TIMEOUT_HOURS} HOUR
                    )
                    OR (
                        {COLLECTION_STATE_TABLE}.place_id IS NULL
                        AND restaurants.name LIKE %s
                    )
              )
            ORDER BY restaurants.restaurant_id
            """,
            ("미수집 업체 (%",),
        )
        return [row["place_id"] for row in cursor.fetchall()]
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def claim_place_id(place_id: str) -> bool:
    """다른 실행 프로세스와 중복되지 않도록 업체 수집을 원자적으로 선점합니다."""
    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor()
        _ensure_collection_tables(cursor)
        cursor.execute(
            f"""
            INSERT INTO {COLLECTION_STATE_TABLE} (place_id, status)
            SELECT restaurants.place_id,
                CASE
                    WHEN restaurants.name LIKE %s THEN 'pending'
                    ELSE 'completed'
                END
            FROM restaurants
            WHERE restaurants.place_id = %s
            ON DUPLICATE KEY UPDATE place_id = VALUES(place_id)
            """,
            ("미수집 업체 (%", place_id),
        )
        cursor.execute(
            f"""
            UPDATE {COLLECTION_STATE_TABLE}
            SET status = 'in_progress',
                updated_at = CURRENT_TIMESTAMP
            WHERE place_id = %s
              AND (
                    status IN ('pending', 'failed')
                    OR (
                        status = 'in_progress'
                        AND updated_at < CURRENT_TIMESTAMP
                            - INTERVAL {COLLECTION_CLAIM_TIMEOUT_HOURS} HOUR
                    )
              )
            """,
            (place_id,),
        )
        claimed = cursor.rowcount == 1
        connection.commit()
        return claimed
    except Exception:
        connection.rollback()
        logging.exception("업체 수집 선점에 실패했습니다: %s", place_id)
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def set_collection_status(place_id: str, status: CollectionStatus) -> None:
    """업체 수집 상태를 DB에 기록합니다."""
    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor()
        _ensure_collection_tables(cursor)
        _set_collection_status(cursor, place_id, status)
        connection.commit()
    except Exception:
        connection.rollback()
        logging.exception("업체 수집 상태 저장에 실패했습니다: %s", place_id)
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def legacy_json_migration_complete() -> bool:
    """기존 JSON 데이터의 DB 이관이 완료됐는지 반환합니다."""
    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor()
        _ensure_collection_tables(cursor)
        cursor.execute(
            f"SELECT 1 FROM {MIGRATION_TABLE} WHERE migration_key = %s",
            (LEGACY_JSON_MIGRATION,),
        )
        return cursor.fetchone() is not None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def mark_legacy_json_migration_complete() -> None:
    """기존 JSON 데이터의 DB 이관 완료 표시를 저장합니다."""
    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor()
        _ensure_collection_tables(cursor)
        cursor.execute(
            f"""
            INSERT IGNORE INTO {MIGRATION_TABLE} (migration_key)
            VALUES (%s)
            """,
            (LEGACY_JSON_MIGRATION,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        logging.exception("기존 JSON 이관 완료 표시 저장에 실패했습니다.")
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def _upsert_restaurant(cursor: Any, home: dict[str, Any]) -> int:
    """업체 정보를 기존 레코드에 갱신하거나 새 레코드로 추가해 ID를 반환합니다."""
    place_id = _clean_text(home.get("place_id"))
    name = _clean_text(home.get("name")) or f"미수집 업체 ({place_id or 'unknown'})"
    category = _clean_category(home.get("category"))
    working_time = _clean_text(home.get("working_time"))
    address = _clean_text(home.get("address"))
    phone = _clean_text(home.get("phone"))

    existing = None
    if place_id:
        cursor.execute(
            """
            SELECT restaurant_id, category
            FROM restaurants
            WHERE place_id = %s
            """,
            (place_id,),
        )
        existing = cursor.fetchone()

    if existing is None:
        cursor.execute(
            """
            SELECT restaurant_id, category
            FROM restaurants
            WHERE name = %s AND address <=> %s
            LIMIT 1
            """,
            (name, address),
        )
        existing = cursor.fetchone()

    if existing:
        restaurant_id = existing["restaurant_id"]
        existing_category = _clean_category(existing.get("category"))
        cursor.execute(
            """
            UPDATE restaurants
            SET name = %s,
                category = COALESCE(%s, %s),
                working_time = %s,
                address = %s,
                phone = %s,
                place_id = COALESCE(place_id, %s)
            WHERE restaurant_id = %s
            """,
            (
                name,
                category,
                existing_category,
                working_time,
                address,
                phone,
                place_id,
                restaurant_id,
            ),
        )
        return restaurant_id

    cursor.execute(
        """
        INSERT INTO restaurants
            (name, category, working_time, address, phone, place_id)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (name, category, working_time, address, phone, place_id),
    )
    return cursor.lastrowid


def _save_menus(cursor: Any, restaurant_id: int, menu_data: Any) -> None:
    """업체 메뉴를 추가 또는 갱신하고 수집된 가격 범위를 업체 정보에 반영합니다."""
    if not isinstance(menu_data, dict):
        return

    menu_prices: list[int] = []
    for menu_name, menu_info in menu_data.items():
        if not isinstance(menu_info, dict):
            continue
        menu_name = _clean_text(menu_name)
        if not menu_name:
            continue

        price = _clean_price(menu_info.get("price"))
        menu_content = _clean_text(
            menu_info.get("menu_content") or menu_info.get("menu.content")
        )
        if price is not None:
            menu_prices.append(price)

        cursor.execute(
            """
            SELECT menu_id
            FROM menus
            WHERE restaurant_id = %s AND menu_name = %s
            LIMIT 1
            """,
            (restaurant_id, menu_name),
        )
        existing = cursor.fetchone()
        if existing:
            cursor.execute(
                """
                UPDATE menus
                SET price = %s, menu_content = %s
                WHERE menu_id = %s
                """,
                (price, menu_content, existing["menu_id"]),
            )
        else:
            cursor.execute(
                """
                INSERT INTO menus (restaurant_id, menu_name, price, menu_content)
                VALUES (%s, %s, %s, %s)
                """,
                (restaurant_id, menu_name, price, menu_content),
            )

    if menu_prices:
        cursor.execute(
            "UPDATE restaurants SET price_range = %s WHERE restaurant_id = %s",
            (f"{min(menu_prices)}~{max(menu_prices)}원", restaurant_id),
        )


def _save_reviews(cursor: Any, restaurant_id: int, review_data: Any) -> None:
    """업체 리뷰를 추가 또는 갱신하고 각 리뷰의 반응 연결 정보를 저장합니다."""
    if isinstance(review_data, dict):
        reviews_to_process = review_data.items()
    elif isinstance(review_data, list):
        reviews_to_process = (
            (item.get("reviewer") or item.get("user") or "unknown", item)
            for item in review_data
            if isinstance(item, dict)
        )
    else:
        return

    for reviewer, review_info in reviews_to_process:
        if not isinstance(review_info, dict) or reviewer == "SYSTEM_ERROR":
            continue

        reviewer = _clean_text(reviewer)
        review_text = _clean_text(review_info.get("review_text")) or ""
        rating = _clean_rating(review_info.get("rating"))
        review_date = _clean_date(review_info.get("review_date"))
        reactions = _clean_reactions(review_info.get("reaction"))

        cursor.execute(
            """
            SELECT review_id
            FROM reviews
            WHERE restaurant_id = %s
              AND reviewer_name <=> %s
              AND review_text = %s
            LIMIT 1
            """,
            (restaurant_id, reviewer, review_text),
        )
        existing = cursor.fetchone()
        if existing:
            review_id = existing["review_id"]
            cursor.execute(
                """
                UPDATE reviews
                SET rating = %s, review_date = %s
                WHERE review_id = %s
                """,
                (rating, review_date, review_id),
            )
        else:
            cursor.execute(
                """
                INSERT INTO reviews
                    (restaurant_id, reviewer_name, review_text, rating, review_date)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (restaurant_id, reviewer, review_text, rating, review_date),
            )
            review_id = cursor.lastrowid

        cursor.execute(
            "DELETE FROM review_reactions WHERE review_id = %s",
            (review_id,),
        )
        for reaction_name in reactions:
            reaction_id = _get_reaction_id(cursor, reaction_name)
            cursor.execute(
                """
                INSERT IGNORE INTO review_reactions (review_id, reaction_id)
                VALUES (%s, %s)
                """,
                (review_id, reaction_id),
            )


def _save_reaction_summary(
    cursor: Any, restaurant_id: int, total_reaction: Any
) -> None:
    """사이트 반응 집계와 리뷰별 반응 수를 계산해 요약 테이블에 반영합니다."""
    if isinstance(total_reaction, dict):
        reaction_texts = total_reaction.get("text", [])
        reaction_counts = total_reaction.get("count", [])
    else:
        reaction_texts = []
        reaction_counts = []

    new_reactions: list[tuple[str, int]] = []
    for reaction_name, count in zip(reaction_texts, reaction_counts):
        cleaned_name = _clean_text(reaction_name)
        digits = re.sub(r"[^0-9]", "", str(count))
        if cleaned_name and digits:
            new_reactions.append((cleaned_name, int(digits)))

    if new_reactions:
        cursor.execute(
            "DELETE FROM reaction_summary WHERE restaurant_id = %s",
            (restaurant_id,),
        )
        for reaction_name, reaction_count in new_reactions:
            reaction_id = _get_reaction_id(cursor, reaction_name)
            cursor.execute(
                """
                INSERT INTO reaction_summary
                    (restaurant_id, reaction_id, review_reaction_count, naver_reaction_count)
                VALUES (%s, %s, 0, %s)
                """,
                (restaurant_id, reaction_id, reaction_count),
            )

    cursor.execute(
        """
        SELECT
            review_reactions.reaction_id,
            COUNT(*) AS reaction_count
        FROM review_reactions
        JOIN reviews
            ON review_reactions.review_id = reviews.review_id
        WHERE reviews.restaurant_id = %s
        GROUP BY review_reactions.reaction_id
        """,
        (restaurant_id,),
    )
    for reaction in cursor.fetchall():
        cursor.execute(
            """
            INSERT INTO reaction_summary
                (restaurant_id, reaction_id, review_reaction_count, naver_reaction_count)
            VALUES (%s, %s, %s, 0)
            ON DUPLICATE KEY UPDATE
                review_reaction_count = VALUES(review_reaction_count)
            """,
            (
                restaurant_id,
                reaction["reaction_id"],
                reaction["reaction_count"],
            ),
        )


def _save_information(cursor: Any, restaurant_id: int, information: Any) -> None:
    """업체의 상세 정보 목록을 기존 항목과 교체해 DB에 저장합니다."""
    if not isinstance(information, list):
        return
    cursor.execute(
        "DELETE FROM restaurant_information WHERE restaurant_id = %s",
        (restaurant_id,),
    )
    for item in information:
        text = _clean_text(item)
        if text:
            cursor.execute(
                """
                INSERT INTO restaurant_information (restaurant_id, information_text)
                VALUES (%s, %s)
                """,
                (restaurant_id, text),
            )


def save_restaurant_to_db(store: dict[str, Any]) -> None:
    """업체와 관련 메뉴·리뷰·반응·상세정보를 하나의 DB 트랜잭션으로 저장합니다."""
    home = store.get("home", {})
    if not isinstance(home, dict):
        raise ValueError("업체 기본 정보 형식이 올바르지 않습니다.")

    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        ensure_restaurant_columns(cursor)
        _ensure_collection_tables(cursor)
        restaurant_id = _upsert_restaurant(cursor, home)
        _save_menus(cursor, restaurant_id, store.get("menu", {}))
        _save_reviews(cursor, restaurant_id, store.get("review", []))
        _save_reaction_summary(
            cursor, restaurant_id, store.get("total_reaction", {})
        )
        _save_information(
            cursor, restaurant_id, store.get("information", [])
        )
        place_id = _clean_text(home.get("place_id"))
        if place_id:
            _set_collection_status(cursor, place_id, "completed")
        connection.commit()
        logging.info(
            "업체 및 수집 데이터를 DB에 저장했습니다: %s (%s)",
            home.get("name", NONE_DATA),
            home.get("place_id", NONE_DATA),
        )
    except Exception:
        connection.rollback()
        logging.exception("업체 데이터 DB 저장에 실패했습니다.")
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()
