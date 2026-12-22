"""Persist collected place and restaurant data to MySQL."""

import logging
import re
from datetime import date, datetime
from typing import Any

if __package__:
    from .database_connection import connect_database
else:
    from database_connection import connect_database


NONE_DATA = "NoneData"


def _clean_text(value: Any) -> str | None:
    if value is None or value == NONE_DATA:
        return None
    return str(value).strip()


def _clean_price(value: Any) -> int | None:
    if value is None or value == NONE_DATA:
        return None
    digits = re.sub(r"[^0-9]", "", str(value))
    return int(digits) if digits else None


def _clean_rating(value: Any) -> float | None:
    if value is None or value == NONE_DATA:
        return None
    match = re.search(r"\d+(?:\.\d+)?", str(value))
    return float(match.group()) if match else None


def _clean_date(value: Any) -> date | None:
    if value is None or value == NONE_DATA:
        return None
    date_text = re.sub(
        r"\s*(월요일|화요일|수요일|목요일|금요일|토요일|일요일)$",
        "",
        str(value).strip(),
    )
    for date_format in ("%Y년 %m월 %d일", "%Y.%m.%d.", "%Y.%m.%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_text, date_format).date()
        except ValueError:
            continue
    return None


def _clean_reactions(value: Any) -> list[str]:
    if not value or value == NONE_DATA:
        return []
    values = value if isinstance(value, list) else str(value).split("&")
    return [
        str(item).strip()
        for item in values
        if item and str(item).strip() != NONE_DATA
    ]


def _get_reaction_id(cursor: Any, reaction_name: str) -> int:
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


def register_place_ids(place_ids: list[str]) -> int:
    unique_ids = list(dict.fromkeys(str(place_id).strip() for place_id in place_ids))
    unique_ids = [place_id for place_id in unique_ids if place_id]
    if not unique_ids:
        return 0

    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor()
        for place_id in unique_ids:
            placeholder_name = f"미수집 업체 ({place_id})"[:100]
            cursor.execute(
                """
                INSERT INTO restaurants (name, place_id)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE place_id = VALUES(place_id)
                """,
                (placeholder_name, place_id),
            )
        connection.commit()
        logging.info("place ID %s개를 DB에 등록했습니다.", len(unique_ids))
        return len(unique_ids)
    except Exception:
        connection.rollback()
        logging.exception("place ID DB 등록에 실패했습니다.")
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def _upsert_restaurant(cursor: Any, home: dict[str, Any]) -> int:
    place_id = _clean_text(home.get("place_id"))
    name = _clean_text(home.get("name")) or f"미수집 업체 ({place_id or 'unknown'})"
    working_time = _clean_text(home.get("working_time") or home.get("category"))
    address = _clean_text(home.get("address"))
    phone = _clean_text(home.get("phone"))

    existing = None
    if place_id:
        cursor.execute(
            "SELECT restaurant_id FROM restaurants WHERE place_id = %s",
            (place_id,),
        )
        existing = cursor.fetchone()

    if existing is None:
        cursor.execute(
            """
            SELECT restaurant_id
            FROM restaurants
            WHERE name = %s AND address <=> %s
            LIMIT 1
            """,
            (name, address),
        )
        existing = cursor.fetchone()

    if existing:
        restaurant_id = existing["restaurant_id"]
        cursor.execute(
            """
            UPDATE restaurants
            SET name = %s,
                working_time = %s,
                address = %s,
                phone = %s,
                place_id = COALESCE(place_id, %s)
            WHERE restaurant_id = %s
            """,
            (name, working_time, address, phone, place_id, restaurant_id),
        )
        return restaurant_id

    cursor.execute(
        """
        INSERT INTO restaurants (name, working_time, address, phone, place_id)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (name, working_time, address, phone, place_id),
    )
    return cursor.lastrowid


def _save_menus(cursor: Any, restaurant_id: int, menu_data: Any) -> None:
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
    if isinstance(total_reaction, dict):
        reaction_texts = total_reaction.get("text", [])
        reaction_counts = total_reaction.get("count", [])
    else:
        reaction_texts = []
        reaction_counts = []

    if reaction_texts:
        cursor.execute(
            "DELETE FROM reaction_summary WHERE restaurant_id = %s",
            (restaurant_id,),
        )
        for reaction_name, count in zip(reaction_texts, reaction_counts):
            reaction_name = _clean_text(reaction_name)
            if not reaction_name:
                continue
            digits = re.sub(r"[^0-9]", "", str(count))
            reaction_count = int(digits) if digits else 0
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
    home = store.get("home", {})
    if not isinstance(home, dict):
        raise ValueError("업체 기본 정보 형식이 올바르지 않습니다.")

    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        restaurant_id = _upsert_restaurant(cursor, home)
        _save_menus(cursor, restaurant_id, store.get("menu", {}))
        _save_reviews(cursor, restaurant_id, store.get("review", []))
        _save_reaction_summary(
            cursor, restaurant_id, store.get("total_reaction", {})
        )
        _save_information(
            cursor, restaurant_id, store.get("information", [])
        )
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
