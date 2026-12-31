"""02_analyze_reviews_db.py, 03_aggregate_and_validate.py 공통 MySQL 접속·배치 UPSERT·키 정규화 모듈."""

import os
from contextlib import contextmanager
from typing import Any, Dict, Iterable, Iterator, Sequence, Tuple

import pymysql
import pymysql.cursors
from dotenv import load_dotenv

DEFAULT_ENV_FILE = ".env"
PREDICTIONS_TABLE = "review_predictions"

# s.place_id가 비어 있으면 restaurant_id에 'rid_' 접두사를 붙여 실제 place_id와 충돌 방지
PLACE_ID_SQL_EXPR = (
    "COALESCE("
    "NULLIF(TRIM(s.place_id), ''), "
    "CASE WHEN s.restaurant_id IS NULL THEN 'unknown' "
    "ELSE CONCAT('rid_', CAST(s.restaurant_id AS CHAR)) END"
    ")"
)


def normalize_place_id(raw_place_id: Any, restaurant_id: Any) -> str:
    """place_id 앞뒤 공백을 제거하고, 비어 있으면 'rid_{restaurant_id}'로 대체합니다."""
    if raw_place_id is not None:
        cleaned = str(raw_place_id).strip()
        if cleaned:
            return cleaned
    if restaurant_id is not None:
        rid = str(restaurant_id).strip()
        if rid:
            return f"rid_{rid}"
    return "unknown"


def load_db_config(
    env_file: str = DEFAULT_ENV_FILE,
    override: bool = True,
) -> Dict[str, Any]:
    """환경 파일(.env) 및 환경 변수에서 MySQL 접속 설정을 로드·검증합니다."""
    if os.path.exists(env_file):
        load_dotenv(env_file, override=override)
    else:
        print(
            f"[WARNING] '{env_file}' 파일을 찾을 수 없어 현재 환경 변수에서 DB 설정을 읽습니다."
        )

    raw_port = os.getenv("dbport", "3306").strip() or "3306"
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError(f"dbport 값이 정수가 아닙니다: {raw_port!r}") from exc

    db_config: Dict[str, Any] = {
        "host": os.getenv("host", "").strip(),
        "port": port,
        "user": os.getenv("user", "").strip(),
        "password": os.getenv("password", ""),
        "database": os.getenv("dbname", "restaurant_db").strip(),
    }
    if not db_config["host"] or not db_config["user"] or not db_config["database"]:
        raise ValueError(
            f"{env_file} 파일(또는 환경 변수)에 host, user, dbname를 설정하세요."
        )
    return db_config


def connect_mysql(
    db_config: Dict[str, Any],
    connect_timeout: int = 10,
    read_timeout: int = 120,
    write_timeout: int = 120,
) -> pymysql.connections.Connection:
    """DictCursor·utf8mb4 설정이 적용된 MySQL 연결을 반환합니다."""
    return pymysql.connect(
        host=db_config["host"],
        port=db_config["port"],
        user=db_config["user"],
        password=db_config["password"],
        database=db_config["database"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=connect_timeout,
        read_timeout=read_timeout,
        write_timeout=write_timeout,
    )


@contextmanager
def mysql_connection(
    db_config: Dict[str, Any],
    connect_timeout: int = 10,
    read_timeout: int = 120,
    write_timeout: int = 120,
) -> Iterator[pymysql.connections.Connection]:
    """MySQL 연결을 열고 블록 종료 시 예외 여부와 관계없이 항상 닫습니다."""
    conn = connect_mysql(
        db_config=db_config,
        connect_timeout=connect_timeout,
        read_timeout=read_timeout,
        write_timeout=write_timeout,
    )
    try:
        yield conn
    finally:
        if conn.open:
            conn.close()


def execute_upsert_batches(
    db_config: Dict[str, Any],
    sql: str,
    rows: Sequence[Tuple[Any, ...]],
    batch_size: int = 500,
    show_progress: bool = False,
    desc: str = "Upserting to MySQL",
) -> int:
    """배치 단위로 UPSERT 쿼리를 실행하고 배치마다 커밋합니다."""
    if not rows:
        return 0
    if batch_size <= 0:
        raise ValueError(f"batch_size는 1 이상이어야 합니다: {batch_size!r}")

    starts: Iterable[int] = range(0, len(rows), batch_size)
    if show_progress:
        from tqdm import tqdm

        starts = tqdm(starts, desc=desc)

    saved_count = 0
    with mysql_connection(db_config) as conn:
        try:
            with conn.cursor() as cursor:
                for start in starts:
                    batch = rows[start : start + batch_size]
                    cursor.executemany(sql, batch)
                    conn.commit()
                    saved_count += len(batch)
        except Exception:
            if conn.open:
                try:
                    conn.rollback()
                except pymysql.MySQLError:
                    pass
            raise

    return saved_count
