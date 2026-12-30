"""Export the current MySQL database and review files to JSON backups.
현재 MySQL 데이터베이스와 리뷰 파일을 JSON 백업으로 내보냅니다.
"""

import base64
import json
import logging
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from .database_connection import connect_database
from .database_writer import ensure_restaurant_columns


TABLES_QUERY = """
    SELECT TABLE_NAME
    FROM INFORMATION_SCHEMA.TABLES
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_TYPE = 'BASE TABLE'
    ORDER BY TABLE_NAME
"""

PRIMARY_KEY_QUERY = """
    SELECT COLUMN_NAME
    FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = %s
      AND CONSTRAINT_NAME = 'PRIMARY'
    ORDER BY ORDINAL_POSITION
"""

PLACE_ID_BACKUP_QUERY = """
    SELECT place_id AS store, category
    FROM restaurants
    WHERE place_id IS NOT NULL
    ORDER BY restaurant_id
"""

REVIEWS_BACKUP_QUERY = """
    SELECT
        restaurants.place_id,
        reviews.review_id,
        reviews.reviewer_name,
        reviews.rating,
        reviews.review_text,
        reviews.review_date,
        (
            SELECT GROUP_CONCAT(
                reaction_types.reaction_name
                ORDER BY reaction_types.reaction_name
                SEPARATOR '&'
            )
            FROM review_reactions
            JOIN reaction_types
                ON reaction_types.reaction_id = review_reactions.reaction_id
            WHERE review_reactions.review_id = reviews.review_id
        ) AS reactions
    FROM restaurants
    LEFT JOIN reviews
        ON reviews.restaurant_id = restaurants.restaurant_id
    WHERE restaurants.place_id IS NOT NULL
    ORDER BY restaurants.restaurant_id, reviews.review_id
"""

NONE_DATA = "NoneData"
FETCH_BATCH_SIZE = 1000
KOREAN_WEEKDAYS = (
    "월요일",
    "화요일",
    "수요일",
    "목요일",
    "금요일",
    "토요일",
    "일요일",
)


def _json_default(value: Any) -> Any:
    """DB의 날짜·시간, Decimal, bytes 값을 JSON 직렬화 가능한 값으로 변환합니다."""
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    raise TypeError(f"JSON으로 변환할 수 없는 DB 값입니다: {type(value).__name__}")


def _write_json_atomically(path: Path, data: Any) -> None:
    """임시 파일에 JSON을 기록한 뒤 교체해 불완전한 백업 파일 생성을 방지합니다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(path.name + ".tmp")
    try:
        with temporary_path.open("w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=4, default=_json_default)
            file.write("\n")
        temporary_path.replace(path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def _write_table_backup(cursor: Any, table_name: str, output_dir: Path) -> int:
    """기본 키 순서로 테이블 전체를 나누어 읽어 JSON으로 저장하고 행 수를 반환합니다."""
    if re.fullmatch(r"[A-Za-z0-9_]+", table_name) is None:
        raise ValueError(f"백업할 수 없는 DB 테이블 이름입니다: {table_name}")

    cursor.execute(PRIMARY_KEY_QUERY, (table_name,))
    primary_keys = [row["COLUMN_NAME"] for row in cursor.fetchall()]
    order_by = ""
    if primary_keys:
        quoted_columns = ", ".join(
            f"`{column.replace('`', '``')}`" for column in primary_keys
        )
        order_by = f" ORDER BY {quoted_columns}"

    quoted_table = table_name.replace("`", "``")
    cursor.execute(f"SELECT * FROM `{quoted_table}`{order_by}")
    output_path = output_dir / f"{table_name}.json"
    temporary_path = output_path.with_name(output_path.name + ".tmp")
    row_count = 0

    try:
        with temporary_path.open("w", encoding="utf-8") as file:
            file.write("[\n")
            while True:
                rows = cursor.fetchmany(FETCH_BATCH_SIZE)
                if not rows:
                    break
                for row in rows:
                    if row_count:
                        file.write(",\n")
                    serialized = json.dumps(
                        row,
                        ensure_ascii=False,
                        indent=4,
                        default=_json_default,
                    )
                    file.write("    " + serialized.replace("\n", "\n    "))
                    row_count += 1
            file.write("\n]\n")
        temporary_path.replace(output_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    return row_count


def _write_place_id_backup(cursor: Any, data_dir: Path) -> int:
    """업체 ID와 카테고리를 store/category 객체 목록으로 저장하고 업체 수를 반환합니다."""
    cursor.execute(PLACE_ID_BACKUP_QUERY)
    output_path = data_dir / "place_id_list2.json"
    temporary_path = output_path.with_name(output_path.name + ".tmp")
    row_count = 0

    try:
        with temporary_path.open("w", encoding="utf-8") as file:
            file.write("[\n")
            while True:
                rows = cursor.fetchmany(FETCH_BATCH_SIZE)
                if not rows:
                    break
                for row in rows:
                    if row_count:
                        file.write(",\n")
                    record = {
                        "store": row["store"],
                        "category": row["category"] or "미분류",
                    }
                    serialized = json.dumps(record, ensure_ascii=False, indent=4)
                    file.write("    " + serialized.replace("\n", "\n    "))
                    row_count += 1
            file.write("\n]\n")
        if row_count:
            temporary_path.replace(output_path)
        else:
            temporary_path.unlink(missing_ok=True)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    return row_count


def _review_date_text(value: Any) -> str:
    """DB 리뷰 날짜를 요일을 포함한 한글 문자열로 바꾸고 결측값은 표식으로 반환합니다."""
    if value is None:
        return NONE_DATA
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        weekday = KOREAN_WEEKDAYS[value.weekday()]
        return f"{value.year}년 {value.month:02d}월 {value.day:02d}일 {weekday}"
    return str(value)


def _review_json_record(row: dict[str, Any]) -> dict[str, str]:
    """DB 리뷰 행을 기존 리뷰 JSON 파일과 호환되는 필드 및 문자열 형식으로 변환합니다."""
    rating = row["rating"]
    if rating is None:
        rating_text = NONE_DATA
    else:
        rating_text = f"별점\n{float(rating):g}\n점"

    return {
        "user": row["reviewer_name"] or NONE_DATA,
        "rating": rating_text,
        "review_text": row["review_text"] or NONE_DATA,
        "reaction": row["reactions"] or NONE_DATA,
        "review_date": _review_date_text(row["review_date"]),
    }


def _write_review_backups(cursor: Any, data_dir: Path) -> tuple[int, int]:
    """리뷰를 업체별 JSON 파일로 나누어 저장하고 리뷰 수와 파일 수를 반환합니다."""
    reviews_dir = data_dir / "reviews"
    reviews_dir.mkdir(parents=True, exist_ok=True)
    cursor.execute(REVIEWS_BACKUP_QUERY)

    current_place_id: str | None = None
    current_reviews: list[dict[str, str]] = []
    review_count = 0
    file_count = 0

    def flush_current_place() -> None:
        nonlocal current_reviews, file_count
        if current_place_id is None:
            return
        if re.fullmatch(r"[A-Za-z0-9_-]+", current_place_id) is None:
            raise ValueError(
                f"리뷰 백업에 사용할 수 없는 place_id입니다: {current_place_id}"
            )
        _write_json_atomically(
            reviews_dir / f"{current_place_id}_reviews.json",
            current_reviews,
        )
        file_count += 1
        current_reviews = []

    while True:
        rows = cursor.fetchmany(FETCH_BATCH_SIZE)
        if not rows:
            break
        for row in rows:
            place_id = str(row["place_id"]).strip()
            if place_id != current_place_id:
                flush_current_place()
                current_place_id = place_id
            if row["review_id"] is None:
                continue
            current_reviews.append(_review_json_record(row))
            review_count += 1

    flush_current_place()
    return review_count, file_count


def create_database_backup(data_dir: Path) -> dict[str, int]:
    """DB의 모든 기본 테이블과 업체별 리뷰를 JSON으로 백업합니다."""
    data_dir.mkdir(parents=True, exist_ok=True)
    output_dir = data_dir / "database_backup"
    output_dir.mkdir(parents=True, exist_ok=True)

    connection = connect_database()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        ensure_restaurant_columns(cursor)
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
        cursor.execute(TABLES_QUERY)
        table_names = [row["TABLE_NAME"] for row in cursor.fetchall()]
        if not table_names:
            raise RuntimeError("백업할 DB 테이블이 없습니다.")

        table_counts = {
            table_name: _write_table_backup(cursor, table_name, output_dir)
            for table_name in table_names
        }
        place_id_count = _write_place_id_backup(cursor, data_dir)
        review_count, review_file_count = _write_review_backups(cursor, data_dir)
        total_rows = sum(table_counts.values())
        manifest = {
            "created_at": datetime.now().astimezone().isoformat(),
            "tables": table_counts,
            "total_rows": total_rows,
            "place_id_records": place_id_count,
            "review_records": review_count,
            "review_files": review_file_count,
        }
        _write_json_atomically(output_dir / "manifest.json", manifest)
        connection.rollback()
        logging.info(
            "DB 전체 백업 완료: 테이블 %s개, 행 %s개, 리뷰 %s개",
            len(table_counts),
            total_rows,
            review_count,
        )
        return {
            "table_count": len(table_counts),
            "row_count": total_rows,
            "place_id_count": place_id_count,
            "review_count": review_count,
            "review_file_count": review_file_count,
        }
    except Exception:
        logging.exception("DB 전체 JSON 백업에 실패했습니다.")
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()
