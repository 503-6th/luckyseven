"""INFORMATION_SCHEMA 기반 12개 테이블 컬럼 자동 감지 및 매핑 레지스트리.

알려진 핵심 테이블(restaurants, reviews, review_predictions, restaurants_predictions)뿐 아니라,
나머지 보조 테이블(menus, restaurant_information, reaction_types, reaction_summary,
review_reactions, analysis_results, restaurant_collection_state, collection_migrations)의
컬럼명을 기동 시 자동으로 감지하여 안전하게 연동합니다.
"""

from threading import Lock
from typing import Any, Dict, List, Optional

from config import ALL_TABLES, COLUMN_OVERRIDES, DB_CONFIG
from db import fetch_all

# 논리 필드명 -> 후보 실제 컬럼명 목록 (앞쪽 우선)
COLUMN_CANDIDATES: Dict[str, Dict[str, List[str]]] = {
    "restaurants": {
        "restaurant_id": ["restaurant_id", "id"],
        "place_id": ["place_id", "naver_place_id", "store_id"],
        "name": ["name", "restaurant_name", "store_name", "title"],
        "category": ["category", "business_type", "food_type"],
        "address": ["address", "road_address", "jibun_address", "location"],
        "phone": ["phone", "tel", "telephone", "phone_number", "contact"],
        "working_time": ["working_time", "business_hours", "opening_hours", "hours"],
        "price_range": ["price_range", "price_info", "price_band"],
        "latitude": ["latitude", "lat", "y"],
        "longitude": ["longitude", "lng", "lon", "x"],
        "image_url": ["image_url", "thumbnail_url", "photo_url", "img_url", "main_image_url"],
    },
    "restaurant_information": {
        "restaurant_id": ["restaurant_id", "store_id"],
        "place_id": ["place_id", "naver_place_id"],
        "phone": ["phone", "tel", "telephone", "phone_number", "contact"],
        "hours": ["business_hours", "opening_hours", "hours", "open_hours", "operating_hours"],
        "parking": ["parking", "parking_info", "is_parking", "parking_available"],
        "description": ["description", "intro", "introduction", "summary", "info", "memo"],
        "information_text": ["information_text", "info_text", "detail_text"],
        "address": ["road_address", "address", "full_address"],
        "price_range": ["price_range", "price_info", "avg_price", "price_band"],
        "min_price": ["min_price", "price_min"],
        "max_price": ["max_price", "price_max"],
        "image_url": ["image_url", "thumbnail_url", "photo_url", "img_url", "main_image", "representative_image_url"],
        "url": ["url", "place_url", "naver_url", "homepage", "website", "map_url", "link"],
        "amenities": ["amenities", "facilities", "convenience", "services", "options"],
        "latitude": ["latitude", "lat", "y"],
        "longitude": ["longitude", "lng", "lon", "x"],
        "rating": ["rating", "visitor_rating", "avg_rating", "star_rating"],
        "visitor_review_count": ["visitor_review_count", "review_count", "total_reviews"],
        "blog_review_count": ["blog_review_count", "blog_count"],
        "updated_at": ["updated_at", "collected_at", "crawled_at", "modified_at", "created_at"],
    },
    "menus": {
        "menu_id": ["menu_id", "id"],
        "restaurant_id": ["restaurant_id", "store_id"],
        "place_id": ["place_id", "naver_place_id"],
        "name": ["name", "menu_name", "item_name", "title"],
        "price": ["price", "menu_price", "price_value", "amount", "price_text"],
        "description": ["description", "menu_content", "menu_desc", "desc", "detail", "info"],
        "image_url": ["image_url", "photo_url", "img_url", "thumbnail_url"],
        "is_representative": ["is_representative", "is_signature", "is_recommended", "is_popular", "recommended", "signature"],
        "sort_order": ["sort_order", "display_order", "menu_order", "seq", "rank"],
    },
    "reviews": {
        "review_id": ["review_id", "id"],
        "restaurant_id": ["restaurant_id", "store_id"],
        "place_id": ["place_id", "naver_place_id"],
        "review_text": ["review_text", "content", "text", "body", "comment"],
        "rating": ["rating", "score", "star", "stars"],
        "review_date": ["review_date", "visited_date", "created_at", "written_at", "date"],
        "user": ["user", "author", "nickname", "user_name", "reviewer_name", "reviewer"],
        "visit_count": ["visit_count", "visits"],
        "reaction_raw": ["reaction", "reactions"],
    },
    "review_predictions": {
        "review_id": ["review_id", "id"],
        "taste_label": ["taste_label"],
        "value_label": ["value_label"],
        "hygiene_label": ["hygiene_label"],
        "service_label": ["service_label"],
        "party_size_label": ["party_size_label"],
        "atmosphere_label": ["atmosphere_label"],
        "updated_at": ["updated_at", "created_at"],
    },
    "restaurants_predictions": {
        "place_id": ["place_id", "restaurant_id"],
        "tag": ["tag"],
        "rank_in_tag": ["rank_in_tag"],
        "tier": ["tier"],
        "pass_general": ["pass_general"],
        "pass_strong": ["pass_strong"],
        "restaurant_name": ["restaurant_name", "name"],
        "category": ["category"],
        "pos_cnt": ["pos_cnt"],
        "neg_or_other_cnt": ["neg_or_other_cnt"],
        "valid_cnt": ["valid_cnt"],
        "total_reviews": ["total_reviews"],
        "valid_ratio": ["valid_ratio"],
        "pos_ratio": ["pos_ratio"],
        "pos_share_all": ["pos_share_all"],
        "wilson_n": ["wilson_n"],
        "wilson_total": ["wilson_total", "wilson_N"],
        "updated_at": ["updated_at"],
    },
    "reaction_types": {
        "type_id": ["reaction_type_id", "type_id", "reaction_id", "id"],
        "label": ["label", "name", "reaction_name", "reaction_label", "keyword", "text", "description", "title"],
        "category": ["category", "group_name", "reaction_group", "type_group", "kind"],
        "code": ["code", "reaction_code", "slug", "key_name"],
    },
    "reaction_summary": {
        "restaurant_id": ["restaurant_id", "store_id"],
        "place_id": ["place_id", "naver_place_id"],
        "type_id": ["reaction_type_id", "type_id", "reaction_id"],
        "label": ["reaction_name", "reaction_label", "label", "name", "keyword", "reaction_text", "reaction"],
        "count": ["reaction_count", "count", "cnt", "total_count", "mention_count", "vote_count"],
        "review_count": ["review_reaction_count"],
        "naver_count": ["naver_reaction_count"],
        "ratio": ["ratio", "percentage", "pct", "share"],
        "updated_at": ["updated_at", "created_at"],
    },
    "review_reactions": {
        "review_id": ["review_id"],
        "type_id": ["reaction_type_id", "type_id", "reaction_id"],
        "label": ["reaction_name", "reaction_label", "label", "name", "keyword", "reaction"],
    },
    "analysis_results": {
        "id": ["analysis_id", "result_id", "id"],
        "restaurant_id": ["restaurant_id", "store_id"],
        "place_id": ["place_id", "naver_place_id"],
        "review_id": ["review_id"],
        "score": ["total_score", "overall_score", "score", "restaurant_score", "sentiment_score", "final_score"],
        "keywords": ["keywords", "top_keywords", "keyword_list", "similar_keywords", "summary_keywords"],
        "summary": ["summary", "analysis_summary", "description", "comment", "result_summary"],
        "payload": ["result_json", "payload", "data", "details", "analysis_json", "metrics_json"],
        "updated_at": ["updated_at", "analyzed_at", "created_at"],
    },
    "restaurant_collection_state": {
        "restaurant_id": ["restaurant_id", "store_id"],
        "place_id": ["place_id", "naver_place_id"],
        "status": ["status", "state", "collection_status", "stage"],
        "updated_at": ["updated_at", "last_collected_at", "collected_at", "last_run_at", "created_at"],
    },
    "collection_migrations": {
        "id": ["migration_id", "id", "version"],
        "name": ["name", "migration_name", "script_name", "description", "version"],
        "applied_at": ["applied_at", "executed_at", "run_at", "created_at", "migrated_at"],
    },
}


class SchemaRegistry:
    """실제 DB 컬럼 구조를 조회해 논리명 -> 실제 컬럼명 매핑을 캐시합니다."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._loaded = False
        self.tables_columns: Dict[str, List[str]] = {}
        self.resolved: Dict[str, Dict[str, Optional[str]]] = {}
        self.error: Optional[str] = None

    def ensure_loaded(self, force_refresh: bool = False) -> None:
        if self._loaded and not force_refresh:
            return
        with self._lock:
            if self._loaded and not force_refresh:
                return
            try:
                rows = fetch_all(
                    """
                    SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name
                    FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = %s
                    ORDER BY TABLE_NAME, ORDINAL_POSITION
                    """,
                    (DB_CONFIG["database"],),
                )
                tables_columns: Dict[str, List[str]] = {}
                for row in rows:
                    tname = str(row["table_name"])
                    cname = str(row["column_name"])
                    tables_columns.setdefault(tname, []).append(cname)

                resolved: Dict[str, Dict[str, Optional[str]]] = {}
                for tname in ALL_TABLES:
                    actual_cols = tables_columns.get(tname, [])
                    actual_lower = {c.lower(): c for c in actual_cols}
                    mapping: Dict[str, Optional[str]] = {}
                    overrides = COLUMN_OVERRIDES.get(tname, {})
                    candidates_map = COLUMN_CANDIDATES.get(tname, {})

                    for logical, cands in candidates_map.items():
                        chosen: Optional[str] = None
                        override_col = overrides.get(logical)
                        if override_col and override_col.lower() in actual_lower:
                            chosen = actual_lower[override_col.lower()]
                        else:
                            for cand in cands:
                                if cand.lower() in actual_lower:
                                    chosen = actual_lower[cand.lower()]
                                    break
                        mapping[logical] = chosen
                    resolved[tname] = mapping

                self.tables_columns = tables_columns
                self.resolved = resolved
                self.error = None
                self._loaded = True
            except Exception as exc:
                self.error = str(exc)
                raise

    def has_table(self, table_name: str) -> bool:
        self.ensure_loaded()
        return table_name in self.tables_columns

    def get_columns(self, table_name: str) -> List[str]:
        self.ensure_loaded()
        return list(self.tables_columns.get(table_name, []))

    def col(self, table_name: str, logical_name: str) -> Optional[str]:
        self.ensure_loaded()
        return self.resolved.get(table_name, {}).get(logical_name)

    def get_diagnostics(self) -> List[Dict[str, Any]]:
        self.ensure_loaded()
        items: List[Dict[str, Any]] = []
        for tname in ALL_TABLES:
            exists = tname in self.tables_columns
            actual_cols = self.tables_columns.get(tname, [])
            mapped = {k: v for k, v in self.resolved.get(tname, {}).items() if v is not None}
            items.append(
                {
                    "table": tname,
                    "exists": exists,
                    "columns": actual_cols,
                    "mapped": mapped,
                }
            )
        return items


schema_registry = SchemaRegistry()
