"""Read-only statistics page builder for stored restaurant data.
저장된 업체 데이터의 통계 페이지를 조회하고 구성합니다.
"""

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


    