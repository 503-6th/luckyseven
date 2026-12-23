
import json
import re
import mysql.connector
from getpass import getpass
from datetime import datetime


# ======================================
# 1. MySQL 연결
# ======================================

conn = mysql.connector.connect(
    host="localhost",
    user="root",
    password=getpass("MySQL 비밀번호를 입력하세요: "),
    database="restaurant_db"
)

cursor = conn.cursor(dictionary=True)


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

    for store in restaurant_list:

        home = store.get("home", {})

        name = clean_text(home.get("name"))
        place_id = clean_text(home.get("place_id"))
        address = clean_text(home.get("address"))
        phone = clean_text(home.get("phone"))
        category = clean_text(home.get("category"))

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
                    address = %s,
                    phone = %s,
                    place_id = COALESCE(place_id, %s)
                WHERE restaurant_id = %s
            """, (
                name,
                category,
                address,
                phone,
                place_id,
                restaurant_id
            ))

        else:

            cursor.execute("""
                INSERT INTO restaurants
                (name,category, address, phone, place_id)
                VALUES (%s, %s, %s, %s, %s)
            """, (
                name,
                category,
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
