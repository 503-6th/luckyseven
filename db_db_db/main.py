import json
# JSON 파일을 읽고 쓰기 위한 라이브러리
import re
# 문자열에서 특정 패턴을 찾거나 변경하는 정규표현식 라이브러리
import mysql.connector
# Python에서 MySQL 데이터베이스에 연결하기 위한 라이브러리
from datetime import datetime
# 날짜와 시간을 처리하기 위한 모듈
import os
# 운영체제 및 환경변수 관련 기능을 제공하는 라이브러리
from dotenv import load_dotenv
# .env 파일에 저장된 환경변수를 Python에서 사용할 수 있도록 불러오는 라이브러리


# ======================================
# 1. MySQL 연결
# ======================================

# .env 파일 불러오기
load_dotenv()

# 환경변수 가져오기
DB_HOST = os.getenv("DB_HOST")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_NAME = os.getenv("DB_NAME")

# 환경변수 누락 확인
if not all([DB_HOST, DB_USER, DB_PASSWORD, DB_NAME]):
    raise ValueError(".env 파일의 DB 접속 정보가 누락되었습니다.")

# MySQL 연결
conn = mysql.connector.connect(
    host=DB_HOST,
    user=DB_USER,
    password=DB_PASSWORD,
    database=DB_NAME
)

cursor = conn.cursor(dictionary=True)


# =====================================================
# DB 전체 구조 검사 및 최신화
# 기준: restaurant_backup.sql
# =====================================================

# 1. 현재 프로젝트에서 사용하는 8개 테이블의 기준 구조
EXPECTED_COLUMNS = {
    "restaurants": {
        "restaurant_id": "INT NOT NULL AUTO_INCREMENT",
        "name": "VARCHAR(100) NOT NULL",
        "category": "TEXT NULL",
        "working_time": "TEXT NULL",
        "address": "VARCHAR(255) NULL",
        "price_range": "VARCHAR(50) NULL",
        "place_id": "VARCHAR(100) NULL",
        "phone": "VARCHAR(30) NULL",
    },

    "reviews": {
        "review_id": "INT NOT NULL AUTO_INCREMENT",
        "restaurant_id": "INT NOT NULL",
        "review_text": "TEXT NOT NULL",
        "rating": "FLOAT NULL",
        "review_date": "DATE NULL",
        "reviewer_name": "VARCHAR(100) NULL",
    },

    "menus": {
        "menu_id": "INT NOT NULL AUTO_INCREMENT",
        "restaurant_id": "INT NOT NULL",
        "menu_name": "VARCHAR(100) NOT NULL",
        "price": "INT NULL",
        "category": "VARCHAR(50) NULL",
        "menu_content": "TEXT NULL",
    },

    "analysis_results": {
        "restaurant_id": "INT NOT NULL",
        "solo_score": "FLOAT NULL",
        "two_person_score": "FLOAT NULL",
        "multi_person_score": "FLOAT NULL",
        "price_score": "FLOAT NULL",
        "service_score": "FLOAT NULL",
    },

    "reaction_types": {
        "reaction_id": "INT NOT NULL AUTO_INCREMENT",
        "reaction_name": "VARCHAR(100) NOT NULL",
    },

    "review_reactions": {
        "review_id": "INT NOT NULL",
        "reaction_id": "INT NOT NULL",
    },

    "reaction_summary": {
        "restaurant_id": "INT NOT NULL",
        "reaction_id": "INT NOT NULL",
        "review_reaction_count": "INT NULL DEFAULT 0",
        "naver_reaction_count": "INT NULL DEFAULT 0",
    },

    "restaurant_information": {
        "info_id": "INT NOT NULL AUTO_INCREMENT",
        "restaurant_id": "INT NOT NULL",
        "information_text": "TEXT NOT NULL",
    },
}


# 2. 테이블이 없는 경우 생성할 SQL
CREATE_TABLES = [
    """
    CREATE TABLE IF NOT EXISTS restaurants (
        restaurant_id INT NOT NULL AUTO_INCREMENT,
        name VARCHAR(100) NOT NULL,
        category TEXT NULL,
        working_time TEXT NULL,
        address VARCHAR(255) NULL,
        price_range VARCHAR(50) NULL,
        place_id VARCHAR(100) NULL,
        phone VARCHAR(30) NULL,
        PRIMARY KEY (restaurant_id),
        UNIQUE KEY place_id (place_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,

    """
    CREATE TABLE IF NOT EXISTS reaction_types (
        reaction_id INT NOT NULL AUTO_INCREMENT,
        reaction_name VARCHAR(100) NOT NULL,
        PRIMARY KEY (reaction_id),
        UNIQUE KEY reaction_name (reaction_name)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,

    """
    CREATE TABLE IF NOT EXISTS reviews (
        review_id INT NOT NULL AUTO_INCREMENT,
        restaurant_id INT NOT NULL,
        review_text TEXT NOT NULL,
        rating FLOAT NULL,
        review_date DATE NULL,
        reviewer_name VARCHAR(100) NULL,
        PRIMARY KEY (review_id),
        KEY restaurant_id (restaurant_id),
        CONSTRAINT reviews_ibfk_1
            FOREIGN KEY (restaurant_id)
            REFERENCES restaurants (restaurant_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,

    """
    CREATE TABLE IF NOT EXISTS menus (
        menu_id INT NOT NULL AUTO_INCREMENT,
        restaurant_id INT NOT NULL,
        menu_name VARCHAR(100) NOT NULL,
        price INT NULL,
        category VARCHAR(50) NULL,
        menu_content TEXT NULL,
        PRIMARY KEY (menu_id),
        KEY restaurant_id (restaurant_id),
        CONSTRAINT menus_ibfk_1
            FOREIGN KEY (restaurant_id)
            REFERENCES restaurants (restaurant_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,

    """
    CREATE TABLE IF NOT EXISTS analysis_results (
        restaurant_id INT NOT NULL,
        solo_score FLOAT NULL,
        two_person_score FLOAT NULL,
        multi_person_score FLOAT NULL,
        price_score FLOAT NULL,
        service_score FLOAT NULL,
        PRIMARY KEY (restaurant_id),
        CONSTRAINT analysis_results_ibfk_1
            FOREIGN KEY (restaurant_id)
            REFERENCES restaurants (restaurant_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,

    """
    CREATE TABLE IF NOT EXISTS restaurant_information (
        info_id INT NOT NULL AUTO_INCREMENT,
        restaurant_id INT NOT NULL,
        information_text TEXT NOT NULL,
        PRIMARY KEY (info_id),
        KEY restaurant_id (restaurant_id),
        CONSTRAINT restaurant_information_ibfk_1
            FOREIGN KEY (restaurant_id)
            REFERENCES restaurants (restaurant_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,

    """
    CREATE TABLE IF NOT EXISTS review_reactions (
        review_id INT NOT NULL,
        reaction_id INT NOT NULL,
        PRIMARY KEY (review_id, reaction_id),
        KEY reaction_id (reaction_id),
        CONSTRAINT review_reactions_ibfk_1
            FOREIGN KEY (review_id)
            REFERENCES reviews (review_id),
        CONSTRAINT review_reactions_ibfk_2
            FOREIGN KEY (reaction_id)
            REFERENCES reaction_types (reaction_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,

    """
    CREATE TABLE IF NOT EXISTS reaction_summary (
        restaurant_id INT NOT NULL,
        reaction_id INT NOT NULL,
        review_reaction_count INT DEFAULT 0,
        naver_reaction_count INT DEFAULT 0,
        PRIMARY KEY (restaurant_id, reaction_id),
        KEY reaction_id (reaction_id),
        CONSTRAINT reaction_summary_ibfk_1
            FOREIGN KEY (restaurant_id)
            REFERENCES restaurants (restaurant_id),
        CONSTRAINT reaction_summary_ibfk_2
            FOREIGN KEY (reaction_id)
            REFERENCES reaction_types (reaction_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """
]


# 3. 기준 기본키
EXPECTED_PRIMARY_KEYS = {
    "restaurants": ["restaurant_id"],
    "reviews": ["review_id"],
    "menus": ["menu_id"],
    "analysis_results": ["restaurant_id"],
    "reaction_types": ["reaction_id"],
    "review_reactions": ["review_id", "reaction_id"],
    "reaction_summary": ["restaurant_id", "reaction_id"],
    "restaurant_information": ["info_id"],
}


# 4. 기준 UNIQUE
EXPECTED_UNIQUE = {
    "restaurants": [["place_id"]],
    "reaction_types": [["reaction_name"]],
}


# 5. 기준 외래키
EXPECTED_FOREIGN_KEYS = [
    ("reviews", "restaurant_id", "restaurants", "restaurant_id"),
    ("menus", "restaurant_id", "restaurants", "restaurant_id"),
    ("analysis_results", "restaurant_id", "restaurants", "restaurant_id"),
    ("restaurant_information", "restaurant_id", "restaurants", "restaurant_id"),
    ("review_reactions", "review_id", "reviews", "review_id"),
    ("review_reactions", "reaction_id", "reaction_types", "reaction_id"),
    ("reaction_summary", "restaurant_id", "restaurants", "restaurant_id"),
    ("reaction_summary", "reaction_id", "reaction_types", "reaction_id"),
]


# 6. 테이블 존재 여부 확인
def table_exists(table_name):
    cursor.execute("""
        SELECT COUNT(*) AS cnt
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
    """, (table_name,))

    return cursor.fetchone()["cnt"] > 0


# 7. 컬럼 구조 확인
def get_columns(table_name):
    cursor.execute("""
        SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE,
               EXTRA, COLUMN_DEFAULT
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
    """, (table_name,))

    return {
        row["COLUMN_NAME"]: row
        for row in cursor.fetchall()
    }


# 8. 기본키 확인
def get_primary_key(table_name):
    cursor.execute("""
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND INDEX_NAME = 'PRIMARY'
        ORDER BY SEQ_IN_INDEX
    """, (table_name,))

    return [row["COLUMN_NAME"] for row in cursor.fetchall()]


# 9. 인덱스 존재 여부 확인
def index_exists(table_name, columns):
    cursor.execute("""
        SELECT INDEX_NAME, NON_UNIQUE, COLUMN_NAME, SEQ_IN_INDEX
        FROM INFORMATION_SCHEMA.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
        ORDER BY INDEX_NAME, SEQ_IN_INDEX
    """, (table_name,))

    indexes = {}

    for row in cursor.fetchall():
        indexes.setdefault(row["INDEX_NAME"], []).append(row)

    for index_rows in indexes.values():
        index_columns = [
            row["COLUMN_NAME"] for row in index_rows
        ]

        if (
            index_rows[0]["NON_UNIQUE"] == 0
            and index_columns == columns
        ):
            return True

    return False


# 10. 중복 데이터 확인
def has_duplicates(table_name, columns):
    column_sql = ", ".join(f"`{c}`" for c in columns)

    cursor.execute(f"""
        SELECT COUNT(*) AS cnt
        FROM (
            SELECT {column_sql}
            FROM `{table_name}`
            GROUP BY {column_sql}
            HAVING COUNT(*) > 1
        ) AS duplicate_rows
    """)

    return cursor.fetchone()["cnt"] > 0


# 11. 외래키 존재 여부 확인
def foreign_key_exists(table_name, column_name, ref_table, ref_column):
    cursor.execute("""
        SELECT COUNT(*) AS cnt
        FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
          AND REFERENCED_TABLE_NAME = %s
          AND REFERENCED_COLUMN_NAME = %s
    """, (table_name, column_name, ref_table, ref_column))

    return cursor.fetchone()["cnt"] > 0


# 12. 외래키를 추가해도 되는지 확인
def has_orphan_data(table_name, column_name, ref_table, ref_column):
    cursor.execute(f"""
        SELECT COUNT(*) AS cnt
        FROM `{table_name}` child
        LEFT JOIN `{ref_table}` parent
          ON child.`{column_name}` = parent.`{ref_column}`
        WHERE child.`{column_name}` IS NOT NULL
          AND parent.`{ref_column}` IS NULL
    """)

    return cursor.fetchone()["cnt"] > 0


# 13. 전체 DB 구조 검사 및 최신화
def check_database_schema():

    print("\n========== DB 구조 검사 시작 ==========\n")

    # A. 없는 테이블 생성
    for table_sql in CREATE_TABLES:
        # CREATE TABLE SQL에서 테이블 이름 추출
        match = re.search(
            r"CREATE TABLE IF NOT EXISTS (\w+)",
            table_sql,
            re.IGNORECASE
        )

        table_name = match.group(1)

        if not table_exists(table_name):
            cursor.execute(table_sql)
            print(f"[테이블 생성] {table_name}")
        else:
            print(f"[테이블 확인] {table_name}")

    # B. 모든 테이블의 컬럼 확인
    for table_name, expected in EXPECTED_COLUMNS.items():

        actual_columns = get_columns(table_name)

        print(f"\n--- {table_name} 검사 ---")

        for column_name, definition in expected.items():

            if column_name not in actual_columns:

                # NOT NULL 컬럼은 기존 데이터가 있으면 자동 추가하지 않음
                if "NOT NULL" in definition:
                    cursor.execute(
                        f"SELECT COUNT(*) AS cnt FROM `{table_name}`"
                    )
                    row_count = cursor.fetchone()["cnt"]

                    if row_count > 0:
                        print(
                            f"[주의] {table_name}.{column_name} 누락. "
                            "기존 데이터가 있어 자동 추가하지 않았습니다."
                        )
                        continue

                cursor.execute(
                    f"ALTER TABLE `{table_name}` "
                    f"ADD COLUMN `{column_name}` {definition}"
                )

                print(f"[컬럼 추가] {table_name}.{column_name}")

                actual_columns = get_columns(table_name)

            else:
                actual = actual_columns[column_name]

                expected_type = definition.split()[0].lower()
                actual_type = actual["COLUMN_TYPE"].lower()

                expected_nullable = (
                    "YES" if "NULL" in definition
                    and "NOT NULL" not in definition
                    else "NO"
                )

                if actual_type != expected_type:
                    print(
                        f"[주의] {table_name}.{column_name} "
                        f"자료형 불일치: {actual_type} / {expected_type}"
                    )

                if actual["IS_NULLABLE"] != expected_nullable:
                    print(
                        f"[주의] {table_name}.{column_name} "
                        "NULL 설정 불일치"
                    )

                if (
                    "AUTO_INCREMENT" in definition
                    and "auto_increment" not in actual["EXTRA"].lower()
                ):
                    print(
                        f"[주의] {table_name}.{column_name} "
                        "AUTO_INCREMENT 설정 불일치"
                    )

        print(f"[컬럼 검사 완료] {table_name}")

    # C. 기본키 확인
    print("\n--- 기본키 검사 ---")

    for table_name, expected_pk in EXPECTED_PRIMARY_KEYS.items():

        actual_pk = get_primary_key(table_name)

        if actual_pk == expected_pk:
            print(f"[기본키 정상] {table_name}")

        elif not actual_pk:
            # 기본키가 없으면 데이터 중복 및 NULL 여부 확인
            if not has_duplicates(table_name, expected_pk):
                null_conditions = " OR ".join(
                    f"`{c}` IS NULL" for c in expected_pk
                )

                cursor.execute(
                    f"SELECT COUNT(*) AS cnt FROM `{table_name}` "
                    f"WHERE {null_conditions}"
                )

                if cursor.fetchone()["cnt"] == 0:
                    columns_sql = ", ".join(
                        f"`{c}`" for c in expected_pk
                    )

                    cursor.execute(
                        f"ALTER TABLE `{table_name}` "
                        f"ADD PRIMARY KEY ({columns_sql})"
                    )

                    print(f"[기본키 추가] {table_name}")
                else:
                    print(f"[주의] {table_name} 기본키 컬럼에 NULL 존재")
            else:
                print(f"[주의] {table_name} 기본키 컬럼에 중복 데이터 존재")

        else:
            print(
                f"[주의] {table_name} 기본키 불일치: "
                f"현재 {actual_pk} / 기준 {expected_pk}"
            )

    # D. UNIQUE 확인
    print("\n--- UNIQUE 검사 ---")

    for table_name, unique_groups in EXPECTED_UNIQUE.items():

        for columns in unique_groups:

            if index_exists(table_name, columns):
                print(f"[UNIQUE 정상] {table_name}: {columns}")
                continue

            if has_duplicates(table_name, columns):
                print(
                    f"[주의] {table_name} {columns}에 중복 데이터가 있어 "
                    "UNIQUE를 추가하지 않았습니다."
                )
                continue

            index_name = "_".join(columns) + "_unique"

            columns_sql = ", ".join(f"`{c}`" for c in columns)

            cursor.execute(
                f"ALTER TABLE `{table_name}` "
                f"ADD UNIQUE KEY `{index_name}` ({columns_sql})"
            )

            print(f"[UNIQUE 추가] {table_name}: {columns}")

    # E. 외래키 확인
    print("\n--- 외래키 검사 ---")

    for table_name, column, ref_table, ref_column in EXPECTED_FOREIGN_KEYS:

        if foreign_key_exists(
            table_name, column, ref_table, ref_column
        ):
            print(f"[외래키 정상] {table_name}.{column}")
            continue

        if has_orphan_data(
            table_name, column, ref_table, ref_column
        ):
            print(
                f"[주의] {table_name}.{column}에 "
                "연결되지 않은 데이터가 있어 외래키를 추가하지 않았습니다."
            )
            continue

        constraint_name = (
            f"fk_{table_name}_{column}_{ref_table}"
        )

        cursor.execute(f"""
            ALTER TABLE `{table_name}`
            ADD CONSTRAINT `{constraint_name}`
            FOREIGN KEY (`{column}`)
            REFERENCES `{ref_table}` (`{ref_column}`)
        """)

        print(f"[외래키 추가] {table_name}.{column}")

    print("\n========== DB 구조 검사 완료 ==========\n")



# ======================================
# 2. 데이터 정리 함수
# ======================================

def clean_price(value):
    """가격 문자열을 숫자로 변환"""

    if value is None or value == "NoneData":
        return None

    numbers = re.sub(r"[^0-9]", "", str(value))

    if numbers == "":
        return None

    return int(numbers)


def clean_rating(value):
    """별점 문자열을 숫자로 변환"""

    if value is None or value == "NoneData":
        return None

    match = re.search(r"\d+(?:\.\d+)?", str(value))

    if match:
        return float(match.group())

    return None


def clean_date(value):
    """날짜 문자열을 MySQL DATE 형식으로 변환"""

    # 날짜가 없거나 NoneData, 빈 문자열이면 NULL로 저장
    if value is None or str(value).strip() in ("NoneData", ""):
        return None

    if isinstance(value, datetime):
        return value.date()

    date_text = str(value).strip()

    # 날짜 뒤에 붙은 한국어 요일 제거
    date_text = re.sub(
        r"\s*(월요일|화요일|수요일|목요일|금요일|토요일|일요일)$",
        "",
        date_text
    ).strip()


    formats = [
        "%Y년 %m월 %d일",
        "%Y.%m.%d.",
        "%Y.%m.%d",
        "%Y-%m-%d"
    ]

    for date_format in formats:
        try:
            return datetime.strptime(
                date_text,
                date_format
            ).date()
        except ValueError:
            continue

    return None


def clean_reactions(value):
    """반응 키워드를 리스트로 변환"""

    if not value or value == "NoneData":
        return []

    if isinstance(value, list):
        return [
            str(item).strip()
            for item in value
            if item and str(item).strip() != "NoneData"
        ]

    return [
        item.strip()
        for item in str(value).split("&")
        if item.strip() and item.strip() != "NoneData"
    ]


def get_reaction_id(reaction_name):
    """반응 키워드 ID 조회 또는 신규 등록"""

    cursor.execute("""
        SELECT reaction_id
        FROM reaction_types
        WHERE reaction_name = %s
    """, (reaction_name,))

    result = cursor.fetchone()

    if result:
        return result["reaction_id"]

    cursor.execute("""
        INSERT INTO reaction_types (reaction_name)
        VALUES (%s)
    """, (reaction_name,))

    return cursor.lastrowid


def clean_text(value):
    """NoneData 등의 불필요한 문자열 정리"""

    if value is None or value == "NoneData":
        return None

    return str(value).strip()


# ======================================
# 3. store_info.json 읽기
# ======================================

with open("store_info.json", "r", encoding="utf-8") as file:
    restaurant_list = json.load(file)

print(f"크롤링 데이터: {len(restaurant_list)} 개 식당")


# ======================================
# 4. 식당 데이터 저장
# ======================================

try:
    # DB 전체 구조 검사 및 최신화
    check_database_schema()
    conn.commit()

    for store in restaurant_list:

        home = store.get("home", {})

        name = clean_text(home.get("name"))
        place_id = clean_text(home.get("place_id"))
        address = clean_text(home.get("address"))
        phone = clean_text(home.get("phone"))
        category = clean_text(home.get("category"))
        working_time = clean_text(home.get("working_time"))

        if not name:
            print("식당 이름이 없어 건너뜁니다.")
            continue

        print(f"\n식당 처리: {name}")

        # place_id로 기존 식당 검색
        existing_restaurant = None

        if place_id:
            cursor.execute("""
                SELECT restaurant_id
                FROM restaurants
                WHERE place_id = %s
            """, (place_id,))

            existing_restaurant = cursor.fetchone()

        # place_id가 없거나 검색되지 않으면 이름과 주소로 검색
        if not existing_restaurant:

            cursor.execute("""
                SELECT restaurant_id
                FROM restaurants
                WHERE name = %s
                  AND address <=> %s
                LIMIT 1
            """, (name, address))

            existing_restaurant = cursor.fetchone()

        if existing_restaurant:

            restaurant_id = existing_restaurant["restaurant_id"]

            cursor.execute("""
                UPDATE restaurants
                SET name = %s,
                    category = %s,
                    working_time = COALESCE(%s, working_time),
                    address = %s,
                    phone = %s,
                    place_id = COALESCE(place_id, %s)
                WHERE restaurant_id = %s
            """, (
                name,
                category,
                working_time,
                address,
                phone,
                place_id,
                restaurant_id
            ))

        else:

            cursor.execute("""
                INSERT INTO restaurants
                (name,category, working_time, address, phone, place_id)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (
                name,
                category,
                working_time,
                address,
                phone,
                place_id
            ))

            restaurant_id = cursor.lastrowid


        # ======================================
        # 5. 메뉴 데이터 저장
        # ======================================

        menu_data = store.get("menu", {})
        menu_prices = []

        for menu_name, menu_info in menu_data.items():

            if not isinstance(menu_info, dict):
                continue

            menu_name = clean_text(menu_name)

            if not menu_name:
                continue

            menu_price = clean_price(
                menu_info.get("price")
            )

            menu_content = clean_text(
                menu_info.get("menu_content") or menu_info.get("menu.content")
            )

            if menu_price is not None:
                menu_prices.append(menu_price)

            cursor.execute("""
                SELECT menu_id
                FROM menus
                WHERE restaurant_id = %s
                  AND menu_name = %s
                LIMIT 1
            """, (restaurant_id, menu_name))

            existing_menu = cursor.fetchone()

            if existing_menu:

                cursor.execute("""
                    UPDATE menus
                    SET price = %s,
                        menu_content = %s
                    WHERE menu_id = %s
                """, (
                    menu_price,
                    menu_content,
                    existing_menu["menu_id"]
                ))

            else:

                cursor.execute("""
                    INSERT INTO menus
                    (restaurant_id, menu_name, price, menu_content)
                    VALUES (%s, %s, %s, %s)
                """, (
                    restaurant_id,
                    menu_name,
                    menu_price,
                    menu_content
                ))

        # 메뉴 가격으로 식당 가격대 계산
        if menu_prices:

            price_range = (
                f"{min(menu_prices)}~{max(menu_prices)}원"
            )

            cursor.execute("""
                UPDATE restaurants
                SET price_range = %s
                WHERE restaurant_id = %s
            """, (price_range, restaurant_id))


        # ======================================
        # 6. 리뷰 데이터 저장
        # ======================================

        review_data = store.get("review", {})

        reviews_to_process = []

        if isinstance(review_data, dict):
            reviews_to_process = review_data.items()

        elif isinstance(review_data, list):
            reviews_to_process = [
                (item.get("reviewer", "unknown"), item)
                for item in review_data
                if isinstance(item, dict)
            ]

        for reviewer, review_info in reviews_to_process:

            if not isinstance(review_info, dict):
                continue


            reviewer = clean_text(reviewer)

            review_text = clean_text(
                review_info.get("review_text")
            )

            if review_text is None:
                review_text = ""

            rating = clean_rating(
                review_info.get("rating")
            )

            review_date = clean_date(
                review_info.get("review_date")
            )

            reactions = clean_reactions(
                review_info.get("reaction")
            )

            cursor.execute("""
                SELECT review_id
                FROM reviews
                WHERE restaurant_id = %s
                  AND reviewer_name <=> %s
                  AND review_text = %s
                LIMIT 1
            """, (
                restaurant_id,
                reviewer,
                review_text
            ))

            existing_review = cursor.fetchone()

            if existing_review:

                review_id = existing_review["review_id"]

                cursor.execute("""
                    UPDATE reviews
                    SET rating = %s,
                        review_date = %s
                    WHERE review_id = %s
                """, (
                    rating,
                    review_date,
                    review_id
                ))

            else:

                cursor.execute("""
                    INSERT INTO reviews
                    (restaurant_id, reviewer_name, review_text,
                     rating, review_date)
                    VALUES (%s, %s, %s, %s, %s)
                """, (
                    restaurant_id,
                    reviewer,
                    review_text,
                    rating,
                    review_date
                ))

                review_id = cursor.lastrowid

            # 기존 리뷰 반응을 지우고 최신 반응으로 다시 저장
            cursor.execute("""
                DELETE FROM review_reactions
                WHERE review_id = %s
            """, (review_id,))

            for reaction_name in reactions:

                reaction_id = get_reaction_id(reaction_name)

                cursor.execute("""
                    INSERT IGNORE INTO review_reactions
                    (review_id, reaction_id)
                    VALUES (%s, %s)
                """, (review_id, reaction_id))


        # ======================================
        # 7. 식당별 반응 요약 저장
        # ======================================

        total_reaction = store.get("total_reaction", {})

        reaction_texts = total_reaction.get("text", [])
        reaction_counts = total_reaction.get("count", [])

        # 해당 식당의 기존 반응 요약 초기화
        cursor.execute("""
            DELETE FROM reaction_summary
            WHERE restaurant_id = %s
        """, (restaurant_id,))

        for reaction_name, count in zip(
            reaction_texts,
            reaction_counts
        ):

            reaction_name = clean_text(reaction_name)

            if not reaction_name:
                continue

            try:
                naver_count = int(
                    re.sub(r"[^0-9]", "", str(count))
                )
            except (ValueError, TypeError):
                naver_count = 0

            reaction_id = get_reaction_id(reaction_name)

            cursor.execute("""
                INSERT INTO reaction_summary
                (restaurant_id, reaction_id,
                 review_reaction_count, naver_reaction_count)
                VALUES (%s, %s, 0, %s)
            """, (
                restaurant_id,
                reaction_id,
                naver_count
            ))

        # 리뷰에 연결된 반응 키워드 개수 계산
        cursor.execute("""
            SELECT
                rr.reaction_id,
                COUNT(*) AS reaction_count
            FROM review_reactions rr
            JOIN reviews r
                ON rr.review_id = r.review_id
            WHERE r.restaurant_id = %s
            GROUP BY rr.reaction_id
        """, (restaurant_id,))

        review_reaction_counts = cursor.fetchall()

        for reaction in review_reaction_counts:

            reaction_id = reaction["reaction_id"]
            reaction_count = reaction["reaction_count"]

            cursor.execute("""
                INSERT INTO reaction_summary
                (restaurant_id, reaction_id,
                 review_reaction_count, naver_reaction_count)
                VALUES (%s, %s, %s, 0)
                ON DUPLICATE KEY UPDATE
                    review_reaction_count = VALUES(review_reaction_count)
            """, (
                restaurant_id,
                reaction_id,
                reaction_count
            ))


        # ======================================
        # 8. 식당 상세 정보 저장
        # ======================================

        information_list = store.get("information", [])

        # 해당 식당의 기존 상세 정보 초기화
        cursor.execute("""
            DELETE FROM restaurant_information
            WHERE restaurant_id = %s
        """, (restaurant_id,))

        if isinstance(information_list, list):

            for information_text in information_list:

                information_text = clean_text(information_text)

                if not information_text:
                    continue

                cursor.execute("""
                    INSERT INTO restaurant_information
                    (restaurant_id, information_text)
                    VALUES (%s, %s)
                """, (
                    restaurant_id,
                    information_text
                ))

    conn.commit()

    print("\n모든 크롤링 데이터의 MySQL 저장 완료!")


    # ======================================
    # 9. 최종 restaurants.json 생성
    # ======================================

    cursor.execute("""
        SELECT *
        FROM restaurants
        WHERE place_id IS NOT NULL
        ORDER BY restaurant_id
    """)

    restaurants = cursor.fetchall()

    restaurant_result = []

    for restaurant in restaurants:

        restaurant_id = restaurant["restaurant_id"]

        # 메뉴 조회
        cursor.execute("""
            SELECT menu_name, price, menu_content
            FROM menus
            WHERE restaurant_id = %s
        """, (restaurant_id,))

        menus = cursor.fetchall()

        # 리뷰 조회
        cursor.execute("""
            SELECT
                review_id,
                reviewer_name,
                review_text,
                rating,
                DATE_FORMAT(review_date, '%Y-%m-%d') AS review_date
            FROM reviews
            WHERE restaurant_id = %s
        """, (restaurant_id,))

        reviews = cursor.fetchall()

        review_result = []

        for review in reviews:

            review_id = review["review_id"]

            cursor.execute("""
                SELECT rt.reaction_name
                FROM review_reactions rr
                JOIN reaction_types rt
                    ON rr.reaction_id = rt.reaction_id
                WHERE rr.review_id = %s
            """, (review_id,))

            review_reactions = cursor.fetchall()

            review["reactions"] = [
                item["reaction_name"]
                for item in review_reactions
            ]

            del review["review_id"]

            review_result.append(review)


        # 식당 상세 정보 조회
        cursor.execute("""
            SELECT information_text
            FROM restaurant_information
            WHERE restaurant_id = %s
        """, (restaurant_id,))

        information = cursor.fetchall()

        information_result = [
            item["information_text"]
            for item in information
        ]


        # 식당별 반응 요약 조회
        cursor.execute("""
            SELECT
                rt.reaction_name,
                rs.review_reaction_count,
                rs.naver_reaction_count
            FROM reaction_summary rs
            JOIN reaction_types rt
                ON rs.reaction_id = rt.reaction_id
            WHERE rs.restaurant_id = %s
        """, (restaurant_id,))

        reaction_summary = cursor.fetchall()


        # 분석 결과 조회
        cursor.execute("""
            SELECT
                solo_score,
                two_person_score,
                multi_person_score,
                price_score,
                service_score
            FROM analysis_results
            WHERE restaurant_id = %s
        """, (restaurant_id,))

        analysis = cursor.fetchone()


        # 최종 식당 데이터 구성
        restaurant_data = {
            "restaurant_id": restaurant_id,
            "place_id": restaurant["place_id"],
            "name": restaurant["name"],
            "category": restaurant["category"],
            "working_time": restaurant["working_time"],
            "address": restaurant["address"],
            "phone": restaurant["phone"],
            "price_range": restaurant["price_range"],

            "menus": menus,

            "reviews": review_result,

            "information": information_result,

            "reaction_summary": reaction_summary,

            "analysis": analysis
        }

        restaurant_result.append(restaurant_data)


    # JSON 파일 생성
    with open(
        "restaurants.json",
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            restaurant_result,
            file,
            ensure_ascii=False,
            indent=4,
            default=str
        )

    print("\nrestaurants.json 파일 생성 완료!")
    print(f"최종 식당 개수: {len(restaurant_result)}개")


except Exception as error:

    conn.rollback()

    print("\n오류 발생!")
    print(error)

    raise

finally:

    cursor.close()
    conn.close()

    print("\nMySQL 연결 종료")

