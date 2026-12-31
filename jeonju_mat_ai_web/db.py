"""MySQL 연결 관리, 안전한 JSON 직렬화 및 쿼리 실행 유틸리티."""

from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Dict, Generator, Iterable, List, Optional, Sequence, Tuple

import pymysql
import pymysql.cursors

from config import DB_CONFIG


def get_connection(read_timeout: int = 30, write_timeout: int = 30) -> pymysql.connections.Connection:
    return pymysql.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
        database=DB_CONFIG["database"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=8,
        read_timeout=read_timeout,
        write_timeout=write_timeout,
        autocommit=True,
    )


@contextmanager
def db_cursor() -> Generator[pymysql.cursors.DictCursor, None, None]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            yield cur
    finally:
        conn.close()


def fetch_all(sql: str, params: Optional[Sequence[Any]] = None) -> List[Dict[str, Any]]:
    with db_cursor() as cur:
        cur.execute(sql, params or ())
        return list(cur.fetchall())


def fetch_one(sql: str, params: Optional[Sequence[Any]] = None) -> Optional[Dict[str, Any]]:
    with db_cursor() as cur:
        cur.execute(sql, params or ())
        return cur.fetchone()


def quote_ident(identifier: str) -> str:
    """MySQL 식별자 안전 이스케이프."""
    if not identifier or "`" in identifier:
        raise ValueError(f"유효하지 않은 식별자: {identifier!r}")
    return f"`{identifier}`"


def to_jsonable(value: Any) -> Any:
    """Decimal, datetime, date, time, bytes 등을 JSON 직렬화 가능한 타입으로 변환."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value:  # NaN
            return None
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, time):
        return value.strftime("%H:%M:%S")
    if isinstance(value, (bytes, bytearray)):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("cp949", errors="replace")
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    return value


def sanitize_rows(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [to_jsonable(row) for row in rows]


def check_connection() -> Tuple[bool, Optional[str]]:
    try:
        row = fetch_one("SELECT 1 AS ok")
        return bool(row and row.get("ok") == 1), None
    except Exception as exc:
        return False, str(exc)
