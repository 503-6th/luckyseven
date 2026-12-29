데이터 통계 로직 만들기

```python summary_statistics
"""Read-only statistics page builder for stored restaurant data."""

import logging
from statistics import median  # 중앙값을 Python 쪽에서 계산할 때 사용
from typing import Any

import mysql.connector

# 불러와야 할 내부 모듈 구문 (패키지/단독 실행 모두 고려한 형태)
if __package__:
    from .database_connection import connect_database
    from .database_writer import ensure_restaurant_columns
else:
    from database_connection import connect_database
    from database_writer import ensure_restaurant_columns


# TODO: 아래 SQL은 테이블/컬럼명을 실제 스키마에 맞게 점검하세요.
CATEGORY_TYPE_COUNT_QUERY = """
    SELECT COUNT(DISTINCT COALESCE(NULLIF(TRIM(category), ''), '미분류')) AS category_type_count
    FROM restaurants
"""

STORE_COUNT_QUERY = """
    SELECT COUNT(*) AS store_count
    FROM restaurants
"""

MENU_PRICES_QUERY = """
    SELECT price
    FROM menus
    WHERE price IS NOT NULL
"""

REVIEW_COUNT_QUERY = """
    SELECT COUNT(*) AS review_count
    FROM reviews
"""

REACTION_TYPE_COUNT_QUERY = """
    SELECT COUNT(*) AS reaction_type_count
    FROM reaction_types
"""

COLLECTED_REACTION_COUNT_QUERY = """
    -- TODO: 리뷰 반응 연결(review_reactions) 기준인지 reaction_summary 합계 기준인지 확정
    SELECT COUNT(*) AS collected_reaction_count
    FROM review_reactions
"""

PROVIDED_REACTION_COUNT_QUERY = """
    -- TODO: 사이트 제공 반응 수 컬럼(예: naver_reaction_count) 확인 후 작성
    SELECT COALESCE(SUM(naver_reaction_count), 0) AS provided_reaction_count
    FROM reaction_summary
"""


def fetch_statistics_data() -> dict[str, Any]:
    """DB에서 통계 페이지에 필요한 원천 지표와 가격 목록을 조회합니다."""
    connection = connect_database()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            ensure_restaurant_columns(cursor)

            # TODO: 각 쿼리 실행 및 결과 매핑
            stats: dict[str, Any] = {
                "category_type_count": 0,      # 수집된 카테고리 종류 수
                "store_count": 0,              # 업장 수
                "avg_meal_price": None,        # 한끼 식사 평균 가격
                "median_food_price": None,     # 수집된 전체 음식의 중앙값
                "review_count": 0,             # 수집된 리뷰 수
                "reaction_type_count": 0,      # 수집된 반응 종류의 수
                "collected_reaction_count": 0, # 수집된 반응 개수
                "provided_reaction_count": 0,  # 제공된 반응 수
            }
            return stats
        finally:
            cursor.close()
    finally:
        connection.close()


def calculate_price_metrics(prices: list[int | float]) -> tuple[float | None, float | None]:
    """가격 목록에서 평균 가격과 중앙값을 계산합니다."""
    if not prices:
        return None, None
    avg_price = sum(prices) / len(prices)
    median_price = float(median(prices))
    return avg_price, median_price


def format_statistics_page(stats: dict[str, Any]) -> str:
    """통계 딕셔너리를 콘솔/화면용 통계 페이지 문자열로 포맷팅합니다."""
    # TODO: None 처리(데이터 없음 안내) 및 단위(원, 개, 종) 포맷팅
    return (
        "\n=== 저장된 데이터 통계 페이지 ===\n"
        f"수집된 카테고리 종류 수: {stats['category_type_count']}\n"
        f"업장 수: {stats['store_count']}\n"
        f"한끼 식사 평균 가격: {stats['avg_meal_price']}\n"
        f"수집된 전체 음식의 중앙값: {stats['median_food_price']}\n"
        f"수집된 리뷰 수: {stats['review_count']}\n"
        f"수집된 반응 종류의 수: {stats['reaction_type_count']}\n"
        f"수집된 반응 개수: {stats['collected_reaction_count']}\n"
        f"제공된 반응 수: {stats['provided_reaction_count']}"
    )


def show_statistics_page() -> None:
    """통계 페이지를 조회·계산해 출력합니다."""
    try:
        stats = fetch_statistics_data()
        page_text = format_statistics_page(stats)
        print(page_text)
    except (mysql.connector.Error, RuntimeError, ValueError) as error:
        logging.exception("통계 페이지 조회에 실패했습니다.")
        print(f"통계 페이지를 불러올 수 없습니다: {error}")
```

업장 수         
place_id count  

수집된 카테고리 종류 수
category count         

한끼 식사 평균 가격
price-average      

수집된 전체음식의 중앙값    
price-mid                   

수집된 리뷰 수      
review_id count     

수집된 반응 종류    
reaction_id count   

수집된 반응 개수            
review_reation_count total  

제공된 반응 수 
naver_reaction_count total


수집된 카테고리 종류 수
업장 수         
한끼 식사 평균 가격
수집된 전체음식의 중앙값    
수집된 리뷰 수      
수집된 반응 종류의 수    
수집된 반응 개수            
제공된 반응 수 

analysis_results tables desc
+--------------------+-------+------+-----+---------+-------+
| Field              | Type  | Null | Key | Default | Extra |
+--------------------+-------+------+-----+---------+-------+
| restaurant_id      | int   | NO   | PRI | NULL    |       |
| solo_score         | float | YES  |     | NULL    |       |
| two_person_score   | float | YES  |     | NULL    |       |
| multi_person_score | float | YES  |     | NULL    |       |
| price_score        | float | YES  |     | NULL    |       |
| service_score      | float | YES  |     | NULL    |       |
+--------------------+-------+------+-----+---------+-------+

평가표 Field 이름 변경 요함.

restaurant_id      유지 사업장 PK
solo_score         유지 혼밥 vs 여러사람구도
price_score        유지 가성비
service_score      유지 친절도
sanitation         추가 위생  
taste              추가 맛
atmosphere         추가 분위기 

수집된 카테고리 종류 수
- 업장 수         
- 등록된 메뉴 평균 가격 및 중앙값    
- 수집된 리뷰 수      
수집된 반응 종류의 수    
수집된 반응 개수            
제공된 반응 수 


수집된 업체별 리뷰텍스트 count sql

```sql
SELECT
    res.restaurant_id,
    res.name AS restaurant_name,
    COUNT(CASE WHEN TRIM(r.review_text) <> '' THEN 1 END) AS non_empty_review_text_count
FROM restaurants AS res
LEFT JOIN reviews AS r
    ON r.restaurant_id = res.restaurant_id
GROUP BY res.restaurant_id, res.name
ORDER BY non_empty_review_text_count DESC, res.restaurant_id ASC;
```

현재 수집된 업체 수 count
```sql
SELECT COUNT(DISTINCT TRIM(place_id)) AS collected_place_id_count
FROM restaurants
WHERE place_id IS NOT NULL
  AND TRIM(place_id) <> '';
```

기록된 메뉴 가격들의 평균과 중앙값
```sql
WITH ordered_prices AS (
    SELECT
        price,
        ROW_NUMBER() OVER (ORDER BY price) AS row_num,
        COUNT(*) OVER () AS total_count
    FROM menus
    WHERE price IS NOT NULL
)
SELECT
    AVG(price) AS avg_price,
    AVG(
        CASE
            WHEN row_num IN (FLOOR((total_count + 1) / 2), FLOOR((total_count + 2) / 2))
            THEN price
        END
    ) AS median_price
FROM ordered_prices;
```

desc reaction_summary;
+-----------------------+------+------+-----+---------+-------+
| Field                 | Type | Null | Key | Default | Extra |
+-----------------------+------+------+-----+---------+-------+
| restaurant_id         | int  | NO   | PRI | NULL    |       |
| reaction_id           | int  | NO   | PRI | NULL    |       |
| review_reaction_count | int  | YES  |     | 0       |       |
| naver_reaction_count  | int  | YES  |     | 0       |       |
+-----------------------+------+------+-----+---------+-------+

reaction_summary table에서 
reaction_id 당 평균 count 정리 가능


```SQL
WITH reaction_values AS (
    SELECT
        reaction_id,
        (review_reaction_count + naver_reaction_count) AS reaction_total
    FROM reaction_summary
),
ranked AS (
    SELECT
        reaction_id,
        reaction_total,
        ROW_NUMBER() OVER (
            PARTITION BY reaction_id
            ORDER BY reaction_total ASC
        ) AS rn,
        COUNT(*) OVER (
            PARTITION BY reaction_id
        ) AS total_rows
    FROM reaction_values
)
SELECT
    reaction_id,
    COUNT(*) AS trimmed_sample_count,
    MAX(total_rows) AS original_row_count,
    AVG(reaction_total) AS trimmed_avg_reaction
FROM ranked
WHERE total_rows >= 5
  AND rn > FLOOR(total_rows * 0.1)
  AND rn <= total_rows - FLOOR(total_rows * 0.1)
GROUP BY reaction_id
ORDER BY reaction_id ASC;
```