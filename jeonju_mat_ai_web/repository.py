"""12개 테이블을 통합 조회/집계하여 API 응답 데이터를 만드는 레포지토리 계층."""

import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from config import (
    ALL_TABLES,
    ALL_TAGS,
    ASPECT_TO_DB_COL,
    PARTY_TAG_LABELS,
    PARTY_TAGS,
    QUALITY_TAGS,
    SCORE_WEIGHTS,
)
from db import fetch_all, fetch_one, quote_ident, sanitize_rows, to_jsonable
from db_schema import schema_registry

PRICE_NUM_RE = re.compile(r"\d[\d,]*")
LAT_LNG_RANGE_CHECK = (-90.0, 90.0, -180.0, 180.0)


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        num = float(val)
        return None if math.isnan(num) or math.isinf(num) else num
    except (TypeError, ValueError):
        return None


def _parse_price_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        n = int(round(val))
        return n if 100 <= n <= 5_000_000 else None
    text = str(val).strip()
    if not text:
        return None
    matches = PRICE_NUM_RE.findall(text)
    if not matches:
        return None
    try:
        n = int(matches[0].replace(",", ""))
        return n if 100 <= n <= 5_000_000 else None
    except ValueError:
        return None


def _format_price_krw(value: int) -> str:
    return f"{value:,}원"


def _compute_composite_score(pred_rows: List[Dict[str, Any]], avg_rating: Optional[float]) -> Dict[str, Any]:
    """restaurants_predictions의 wilson_n 가중 평균을 5.0 만점으로 환산."""
    by_tag = {str(r.get("tag")): r for r in pred_rows}
    weighted_sum = 0.0
    total_weight = 0.0
    used_tags: List[str] = []

    for tag, weight in SCORE_WEIGHTS.items():
        row = by_tag.get(tag)
        if not row:
            continue
        valid_cnt = int(row.get("valid_cnt") or 0)
        wn = _safe_float(row.get("wilson_n"))
        if valid_cnt > 0 and wn is not None:
            weighted_sum += wn * weight
            total_weight += weight
            used_tags.append(tag)

    if total_weight > 0:
        score = round((weighted_sum / total_weight) * 5.0, 2)
        return {
            "score": score,
            "scale": 5.0,
            "source": "wilson_weighted",
            "formula_desc": "맛(45%)·서비스(20%)·위생(20%)·가성비(15%) wilson_n 가중 환산",
            "used_tags": used_tags,
        }

    if avg_rating is not None:
        return {
            "score": round(avg_rating, 2),
            "scale": 5.0,
            "source": "avg_rating",
            "formula_desc": "예측 태그 부족으로 리뷰 평균 별점 사용",
            "used_tags": [],
        }

    return {
        "score": None,
        "scale": 5.0,
        "source": "none",
        "formula_desc": "산출 가능한 점수 데이터 없음",
        "used_tags": [],
    }


def _place_id_expr(alias: str = "s") -> str:
    rid_col = schema_registry.col("restaurants", "restaurant_id") or "restaurant_id"
    pid_col = schema_registry.col("restaurants", "place_id")
    if pid_col:
        return (
            f"COALESCE(NULLIF(TRIM(CAST({alias}.{quote_ident(pid_col)} AS CHAR)), ''), "
            f"CAST({alias}.{quote_ident(rid_col)} AS CHAR))"
        )
    return f"CAST({alias}.{quote_ident(rid_col)} AS CHAR)"


def _rating_num_expr(alias: str = "r") -> str:
    rating_col = schema_registry.col("reviews", "rating")
    if not rating_col:
        return "NULL"
    rc = f"{alias}.{quote_ident(rating_col)}"
    return (
        f"CASE WHEN CAST({rc} AS CHAR) REGEXP '^[0-9]+(\\\\.[0-9]+)?$' "
        f"AND CAST({rc} AS DECIMAL(10, 2)) > 0 "
        f"THEN CAST({rc} AS DECIMAL(10, 2)) ELSE NULL END"
    )


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlng / 2.0) ** 2
    return r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _valid_coord(lat: Any, lng: Any) -> Optional[Tuple[float, float]]:
    flat, flng = _safe_float(lat), _safe_float(lng)
    if flat is None or flng is None:
        return None
    if LAT_LNG_RANGE_CHECK[0] <= flat <= LAT_LNG_RANGE_CHECK[1] and LAT_LNG_RANGE_CHECK[2] <= flng <= LAT_LNG_RANGE_CHECK[3]:
        if abs(flat) > 0.01 and abs(flng) > 0.01:
            return flat, flng
    return None


def _parse_keywords_value(val: Any) -> List[str]:
    if val is None:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()][:10]
    text = str(val).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()][:10]
        except json.JSONDecodeError:
            pass
    parts = [p.strip() for p in re.split(r"[,|/·\n]+", text) if p.strip()]
    return parts[:10]


def _pick_image_url(info_row: Optional[Dict[str, Any]], rest_row: Dict[str, Any]) -> Optional[str]:
    if info_row:
        img_col = schema_registry.col("restaurant_information", "image_url")
        if img_col and info_row.get(img_col):
            url = str(info_row[img_col]).strip()
            if url.startswith(("http://", "https://", "/")):
                return url
    rest_img_col = schema_registry.col("restaurants", "image_url")
    if rest_img_col and rest_row.get(rest_img_col):
        url = str(rest_row[rest_img_col]).strip()
        if url.startswith(("http://", "https://", "/")):
            return url
    return None


def _reaction_count_sql(alias: str = "rs") -> str:
    review_col = schema_registry.col("reaction_summary", "review_count")
    naver_col = schema_registry.col("reaction_summary", "naver_count")
    count_col = schema_registry.col("reaction_summary", "count")
    if review_col and naver_col:
        return (
            f"(COALESCE({alias}.{quote_ident(review_col)}, 0) + "
            f"COALESCE({alias}.{quote_ident(naver_col)}, 0))"
        )
    if naver_col:
        return f"COALESCE({alias}.{quote_ident(naver_col)}, 0)"
    if review_col:
        return f"COALESCE({alias}.{quote_ident(review_col)}, 0)"
    if count_col:
        return f"COALESCE({alias}.{quote_ident(count_col)}, 0)"
    return "0"


# ============================================================
# 보조 테이블 개별 로더 (스키마 자동 감지, 실패 시 안전 빈값)
# ============================================================
def _fetch_store_information(restaurant_id: int, place_id: str) -> Dict[str, Any]:
    if not schema_registry.has_table("restaurant_information"):
        return {}
    rid_col = schema_registry.col("restaurant_information", "restaurant_id")
    pid_col = schema_registry.col("restaurant_information", "place_id")
    text_col = schema_registry.col("restaurant_information", "information_text")
    rows: List[Dict[str, Any]] = []
    try:
        if rid_col:
            rows = fetch_all(
                f"SELECT * FROM `restaurant_information` WHERE {quote_ident(rid_col)} = %s",
                (restaurant_id,),
            )
        if not rows and pid_col:
            rows = fetch_all(
                f"SELECT * FROM `restaurant_information` WHERE {quote_ident(pid_col)} = %s",
                (place_id,),
            )
    except Exception:
        return {}
    if not rows:
        return {}
    result = to_jsonable(rows[0])
    if text_col:
        result["_information_items"] = [
            str(row[text_col]).strip()
            for row in rows
            if row.get(text_col) is not None and str(row[text_col]).strip()
        ]
    return result


def _fetch_store_menus(restaurant_id: int, place_id: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    if not schema_registry.has_table("menus"):
        return [], {"min": None, "max": None, "text": None, "source": "none"}

    rid_col = schema_registry.col("menus", "restaurant_id")
    pid_col = schema_registry.col("menus", "place_id")
    name_col = schema_registry.col("menus", "name")
    price_col = schema_registry.col("menus", "price")
    desc_col = schema_registry.col("menus", "description")
    img_col = schema_registry.col("menus", "image_url")
    rep_col = schema_registry.col("menus", "is_representative")
    order_col = schema_registry.col("menus", "sort_order")

    rows: List[Dict[str, Any]] = []
    order_clause = f" ORDER BY {quote_ident(order_col)} ASC" if order_col else ""
    try:
        if rid_col:
            rows = fetch_all(
                f"SELECT * FROM `menus` WHERE {quote_ident(rid_col)} = %s{order_clause} LIMIT 80",
                (restaurant_id,),
            )
        if not rows and pid_col:
            rows = fetch_all(
                f"SELECT * FROM `menus` WHERE {quote_ident(pid_col)} = %s{order_clause} LIMIT 80",
                (place_id,),
            )
    except Exception:
        return [], {"min": None, "max": None, "text": None, "source": "none"}

    normalized: List[Dict[str, Any]] = []
    prices: List[int] = []
    for r in rows:
        item_name = str(r.get(name_col) or "").strip() if name_col else ""
        if not item_name:
            continue
        raw_price = r.get(price_col) if price_col else None
        parsed_price = _parse_price_int(raw_price)
        if parsed_price is not None:
            prices.append(parsed_price)
        is_rep = bool(r.get(rep_col)) if rep_col and r.get(rep_col) is not None else False
        normalized.append(
            {
                "name": item_name,
                "price_raw": to_jsonable(raw_price),
                "price_value": parsed_price,
                "price_display": _format_price_krw(parsed_price) if parsed_price is not None else (str(raw_price).strip() if raw_price else None),
                "description": str(r.get(desc_col)).strip() if desc_col and r.get(desc_col) else None,
                "image_url": str(r.get(img_col)).strip() if img_col and r.get(img_col) else None,
                "is_representative": is_rep,
            }
        )

    # 대표 메뉴 우선 정렬
    normalized.sort(key=lambda m: (0 if m["is_representative"] else 1))

    if prices:
        p_min, p_max = min(prices), max(prices)
        text = _format_price_krw(p_min) if p_min == p_max else f"{p_min:,}~{p_max:,}원"
        price_info = {"min": p_min, "max": p_max, "text": text, "source": "menus"}
    else:
        price_info = {"min": None, "max": None, "text": None, "source": "none"}

    return normalized, price_info


def _fetch_store_reactions(restaurant_id: int, place_id: str) -> List[Dict[str, Any]]:
    """reaction_summary + reaction_types 조인 (없으면 review_reactions 집계 fallback)."""
    results: List[Dict[str, Any]] = []
    if schema_registry.has_table("reaction_summary"):
        rs_rid = schema_registry.col("reaction_summary", "restaurant_id")
        rs_pid = schema_registry.col("reaction_summary", "place_id")
        rs_tid = schema_registry.col("reaction_summary", "type_id")
        rs_lbl = schema_registry.col("reaction_summary", "label")
        rs_cnt = _reaction_count_sql()
        rs_review_cnt = schema_registry.col("reaction_summary", "review_count")
        rs_naver_cnt = schema_registry.col("reaction_summary", "naver_count")
        rs_generic_cnt = schema_registry.col("reaction_summary", "count")
        rs_ratio = schema_registry.col("reaction_summary", "ratio")
        review_cnt_sel = (
            f"rs.{quote_ident(rs_review_cnt)}" if rs_review_cnt else "0"
        )
        if rs_naver_cnt:
            naver_cnt_sel = f"rs.{quote_ident(rs_naver_cnt)}"
        elif rs_generic_cnt:
            naver_cnt_sel = f"rs.{quote_ident(rs_generic_cnt)}"
        else:
            naver_cnt_sel = "0"

        rt_exists = schema_registry.has_table("reaction_types")
        rt_tid = schema_registry.col("reaction_types", "type_id") if rt_exists else None
        rt_lbl = schema_registry.col("reaction_types", "label") if rt_exists else None
        rt_cat = schema_registry.col("reaction_types", "category") if rt_exists else None

        where_col, where_val = (rs_rid, restaurant_id) if rs_rid else ((rs_pid, place_id) if rs_pid else (None, None))
        if where_col:
            try:
                if rt_exists and rs_tid and rt_tid and rt_lbl:
                    cat_sel = f", rt.{quote_ident(rt_cat)} AS category" if rt_cat else ", NULL AS category"
                    ratio_sel = f", rs.{quote_ident(rs_ratio)} AS ratio" if rs_ratio else ", NULL AS ratio"
                    rows = fetch_all(
                        f"""
                        SELECT rt.{quote_ident(rt_lbl)} AS label,
                               {rs_cnt} AS count,
                               {review_cnt_sel} AS review_count,
                               {naver_cnt_sel} AS naver_count
                               {cat_sel}{ratio_sel}
                        FROM `reaction_summary` rs
                        LEFT JOIN `reaction_types` rt
                            ON rs.{quote_ident(rs_tid)} = rt.{quote_ident(rt_tid)}
                        WHERE rs.{quote_ident(where_col)} = %s
                        ORDER BY count DESC
                        LIMIT 20
                        """,
                        (where_val,),
                    )
                else:
                    lbl_sel = f"rs.{quote_ident(rs_lbl)}" if rs_lbl else "'반응'"
                    ratio_sel = f", rs.{quote_ident(rs_ratio)} AS ratio" if rs_ratio else ", NULL AS ratio"
                    rows = fetch_all(
                        f"""
                        SELECT {lbl_sel} AS label,
                               {rs_cnt} AS count,
                               {review_cnt_sel} AS review_count,
                               {naver_cnt_sel} AS naver_count,
                               NULL AS category{ratio_sel}
                        FROM `reaction_summary` rs
                        WHERE rs.{quote_ident(where_col)} = %s
                        ORDER BY count DESC
                        LIMIT 20
                        """,
                        (where_val,),
                    )
                for r in rows:
                    lbl = str(r.get("label") or "").strip()
                    if not lbl:
                        continue
                    results.append(
                        {
                            "label": lbl,
                            "count": int(r.get("count") or 0),
                            "review_count": int(r.get("review_count") or 0),
                            "naver_count": int(r.get("naver_count") or 0),
                            "category": to_jsonable(r.get("category")),
                            "ratio": _safe_float(r.get("ratio")),
                        }
                    )
            except Exception:
                results = []

    if not results and schema_registry.has_table("review_reactions") and schema_registry.has_table("reviews"):
        rr_rid = schema_registry.col("review_reactions", "review_id")
        rr_tid = schema_registry.col("review_reactions", "type_id")
        rr_lbl = schema_registry.col("review_reactions", "label")
        r_rid = schema_registry.col("reviews", "review_id")
        r_rest = schema_registry.col("reviews", "restaurant_id")
        rt_exists = schema_registry.has_table("reaction_types")
        rt_tid = schema_registry.col("reaction_types", "type_id") if rt_exists else None
        rt_lbl = schema_registry.col("reaction_types", "label") if rt_exists else None

        if rr_rid and r_rid and r_rest:
            try:
                if rt_exists and rr_tid and rt_tid and rt_lbl:
                    rows = fetch_all(
                        f"""
                        SELECT rt.{quote_ident(rt_lbl)} AS label, COUNT(*) AS count
                        FROM `review_reactions` rr
                        INNER JOIN `reviews` r ON r.{quote_ident(r_rid)} = rr.{quote_ident(rr_rid)}
                        LEFT JOIN `reaction_types` rt ON rr.{quote_ident(rr_tid)} = rt.{quote_ident(rt_tid)}
                        WHERE r.{quote_ident(r_rest)} = %s
                        GROUP BY rt.{quote_ident(rt_lbl)}
                        ORDER BY count DESC
                        LIMIT 20
                        """,
                        (restaurant_id,),
                    )
                elif rr_lbl:
                    rows = fetch_all(
                        f"""
                        SELECT rr.{quote_ident(rr_lbl)} AS label, COUNT(*) AS count
                        FROM `review_reactions` rr
                        INNER JOIN `reviews` r ON r.{quote_ident(r_rid)} = rr.{quote_ident(rr_rid)}
                        WHERE r.{quote_ident(r_rest)} = %s
                        GROUP BY rr.{quote_ident(rr_lbl)}
                        ORDER BY count DESC
                        LIMIT 20
                        """,
                        (restaurant_id,),
                    )
                else:
                    rows = []
                for r in rows:
                    lbl = str(r.get("label") or "").strip()
                    if lbl:
                        results.append(
                            {
                                "label": lbl,
                                "count": int(r.get("count") or 0),
                                "review_count": None,
                                "naver_count": None,
                                "category": None,
                                "ratio": None,
                            }
                        )
            except Exception:
                results = []

    return results


def _fetch_store_analysis_results(restaurant_id: int, place_id: str) -> Optional[Dict[str, Any]]:
    if not schema_registry.has_table("analysis_results"):
        return None
    rid_col = schema_registry.col("analysis_results", "restaurant_id")
    pid_col = schema_registry.col("analysis_results", "place_id")
    upd_col = schema_registry.col("analysis_results", "updated_at")
    id_col = schema_registry.col("analysis_results", "id")

    order_col = upd_col or id_col
    order_clause = f" ORDER BY {quote_ident(order_col)} DESC" if order_col else ""
    row = None
    try:
        if rid_col:
            row = fetch_one(
                f"SELECT * FROM `analysis_results` WHERE {quote_ident(rid_col)} = %s{order_clause} LIMIT 1",
                (restaurant_id,),
            )
        if not row and pid_col:
            row = fetch_one(
                f"SELECT * FROM `analysis_results` WHERE {quote_ident(pid_col)} = %s{order_clause} LIMIT 1",
                (place_id,),
            )
    except Exception:
        return None
    return to_jsonable(row) if row else None


def _fetch_store_collection_state(restaurant_id: int, place_id: str) -> Optional[Dict[str, Any]]:
    if not schema_registry.has_table("restaurant_collection_state"):
        return None
    rid_col = schema_registry.col("restaurant_collection_state", "restaurant_id")
    pid_col = schema_registry.col("restaurant_collection_state", "place_id")
    row = None
    try:
        if rid_col:
            row = fetch_one(
                f"SELECT * FROM `restaurant_collection_state` WHERE {quote_ident(rid_col)} = %s LIMIT 1",
                (restaurant_id,),
            )
        if not row and pid_col:
            row = fetch_one(
                f"SELECT * FROM `restaurant_collection_state` WHERE {quote_ident(pid_col)} = %s LIMIT 1",
                (place_id,),
            )
    except Exception:
        return None
    return to_jsonable(row) if row else None


def _fetch_bulk_price_ranges() -> Dict[int, Dict[str, Any]]:
    """전체 매장 리스트용 메뉴 가격대 벌크 집계."""
    out: Dict[int, Dict[str, Any]] = {}
    if not schema_registry.has_table("menus"):
        return out
    rid_col = schema_registry.col("menus", "restaurant_id")
    price_col = schema_registry.col("menus", "price")
    if not rid_col or not price_col:
        return out
    try:
        rows = fetch_all(
            f"""
            SELECT {quote_ident(rid_col)} AS restaurant_id, {quote_ident(price_col)} AS price
            FROM `menus`
            WHERE {quote_ident(price_col)} IS NOT NULL
            """
        )
        by_rest: Dict[int, List[int]] = {}
        for r in rows:
            rid = r.get("restaurant_id")
            if rid is None:
                continue
            p = _parse_price_int(r.get("price"))
            if p is not None:
                by_rest.setdefault(int(rid), []).append(p)
        for rid, prices in by_rest.items():
            p_min, p_max = min(prices), max(prices)
            out[rid] = {
                "min": p_min,
                "max": p_max,
                "text": _format_price_krw(p_min) if p_min == p_max else f"{p_min:,}~{p_max:,}원",
            }
    except Exception:
        return {}
    return out


def _fetch_bulk_top_reactions() -> Dict[int, Dict[str, Any]]:
    """전체 매장 리스트용 대표 반응/키워드 1위 벌크 조회."""
    out: Dict[int, Dict[str, Any]] = {}
    if not schema_registry.has_table("reaction_summary"):
        return out
    rs_rid = schema_registry.col("reaction_summary", "restaurant_id")
    rs_tid = schema_registry.col("reaction_summary", "type_id")
    rs_lbl = schema_registry.col("reaction_summary", "label")
    rs_cnt = _reaction_count_sql()
    if not rs_rid:
        return out

    rt_exists = schema_registry.has_table("reaction_types")
    rt_tid = schema_registry.col("reaction_types", "type_id") if rt_exists else None
    rt_lbl = schema_registry.col("reaction_types", "label") if rt_exists else None
    try:
        if rt_exists and rs_tid and rt_tid and rt_lbl:
            rows = fetch_all(
                f"""
                SELECT rs.{quote_ident(rs_rid)} AS restaurant_id,
                       rt.{quote_ident(rt_lbl)} AS label,
                       {rs_cnt} AS cnt
                FROM `reaction_summary` rs
                LEFT JOIN `reaction_types` rt
                    ON rs.{quote_ident(rs_tid)} = rt.{quote_ident(rt_tid)}
                ORDER BY rs.{quote_ident(rs_rid)}, cnt DESC
                """
            )
        elif rs_lbl:
            rows = fetch_all(
                f"""
                SELECT rs.{quote_ident(rs_rid)} AS restaurant_id,
                       rs.{quote_ident(rs_lbl)} AS label,
                       {rs_cnt} AS cnt
                FROM `reaction_summary` rs
                ORDER BY rs.{quote_ident(rs_rid)}, cnt DESC
                """
            )
        else:
            return out
        for r in rows:
            rid = r.get("restaurant_id")
            lbl = str(r.get("label") or "").strip()
            if rid is None or not lbl:
                continue
            rid_i = int(rid)
            if rid_i not in out:
                out[rid_i] = {"label": lbl, "count": int(r.get("cnt") or 0)}
    except Exception:
        return {}
    return out


def _fetch_bulk_search_matches(keyword: str) -> Tuple[set, set]:
    """키워드가 메뉴명 또는 리뷰 텍스트/반응에 포함된 restaurant_id 집합 반환."""
    menu_ids: set = set()
    review_ids: set = set()
    like_val = f"%{keyword}%"

    if schema_registry.has_table("menus"):
        m_rid = schema_registry.col("menus", "restaurant_id")
        m_name = schema_registry.col("menus", "name")
        if m_rid and m_name:
            try:
                rows = fetch_all(
                    f"SELECT DISTINCT {quote_ident(m_rid)} AS rid FROM `menus` WHERE {quote_ident(m_name)} LIKE %s",
                    (like_val,),
                )
                menu_ids = {int(r["rid"]) for r in rows if r.get("rid") is not None}
            except Exception:
                pass

    if schema_registry.has_table("reviews"):
        r_rest = schema_registry.col("reviews", "restaurant_id")
        r_text = schema_registry.col("reviews", "review_text")
        if r_rest and r_text:
            try:
                rows = fetch_all(
                    f"SELECT DISTINCT {quote_ident(r_rest)} AS rid FROM `reviews` WHERE {quote_ident(r_text)} LIKE %s LIMIT 1000",
                    (like_val,),
                )
                review_ids = {int(r["rid"]) for r in rows if r.get("rid") is not None}
            except Exception:
                pass

    if schema_registry.has_table("reaction_summary"):
        rs_rid = schema_registry.col("reaction_summary", "restaurant_id")
        rs_tid = schema_registry.col("reaction_summary", "type_id")
        rs_lbl = schema_registry.col("reaction_summary", "label")
        rt_exists = schema_registry.has_table("reaction_types")
        rt_tid = schema_registry.col("reaction_types", "type_id") if rt_exists else None
        rt_lbl = schema_registry.col("reaction_types", "label") if rt_exists else None
        try:
            if rs_rid and rt_exists and rs_tid and rt_tid and rt_lbl:
                rows = fetch_all(
                    f"""
                    SELECT DISTINCT rs.{quote_ident(rs_rid)} AS rid
                    FROM `reaction_summary` rs
                    INNER JOIN `reaction_types` rt ON rs.{quote_ident(rs_tid)} = rt.{quote_ident(rt_tid)}
                    WHERE rt.{quote_ident(rt_lbl)} LIKE %s
                    """,
                    (like_val,),
                )
                review_ids.update(int(r["rid"]) for r in rows if r.get("rid") is not None)
            elif rs_rid and rs_lbl:
                rows = fetch_all(
                    f"SELECT DISTINCT {quote_ident(rs_rid)} AS rid FROM `reaction_summary` WHERE {quote_ident(rs_lbl)} LIKE %s",
                    (like_val,),
                )
                review_ids.update(int(r["rid"]) for r in rows if r.get("rid") is not None)
        except Exception:
            pass

    return menu_ids, review_ids


def _fetch_bulk_base_stores() -> List[Dict[str, Any]]:
    schema_registry.ensure_loaded()
    rid_col = schema_registry.col("restaurants", "restaurant_id") or "restaurant_id"
    name_col = schema_registry.col("restaurants", "name") or "name"
    cat_col = schema_registry.col("restaurants", "category") or "category"
    addr_col = schema_registry.col("restaurants", "address") or "address"
    pid_expr = _place_id_expr("s")
    rating_expr = _rating_num_expr("r")

    r_rid = schema_registry.col("reviews", "review_id") or "review_id"
    r_rest = schema_registry.col("reviews", "restaurant_id") or "restaurant_id"

    has_rp = schema_registry.has_table("review_predictions")
    rp_join = f"LEFT JOIN `review_predictions` rp ON rp.`review_id` = r.{quote_ident(r_rid)}" if has_rp else ""
    rp_cnt = "COUNT(DISTINCT rp.`review_id`)" if has_rp else "0"

    has_info = schema_registry.has_table("restaurant_information")
    info_rid = schema_registry.col("restaurant_information", "restaurant_id") if has_info else None
    info_img = schema_registry.col("restaurant_information", "image_url") if has_info else None
    info_lat = schema_registry.col("restaurant_information", "latitude") if has_info else None
    info_lng = schema_registry.col("restaurant_information", "longitude") if has_info else None
    rest_lat = schema_registry.col("restaurants", "latitude")
    rest_lng = schema_registry.col("restaurants", "longitude")
    rest_img = schema_registry.col("restaurants", "image_url")
    optional_rest_cols = {
        "rest_phone": schema_registry.col("restaurants", "phone"),
        "rest_working_time": schema_registry.col("restaurants", "working_time"),
        "rest_price_range": schema_registry.col("restaurants", "price_range"),
    }

    extra_selects: List[str] = []
    if rest_lat:
        extra_selects.append(f"s.{quote_ident(rest_lat)} AS rest_lat")
    if rest_lng:
        extra_selects.append(f"s.{quote_ident(rest_lng)} AS rest_lng")
    if rest_img:
        extra_selects.append(f"s.{quote_ident(rest_img)} AS rest_img")
    for alias, column in optional_rest_cols.items():
        if column:
            extra_selects.append(f"s.{quote_ident(column)} AS {alias}")

    # 매장별 중복 행 방지를 위해 정보 테이블은 별도 조회 후 merge
    extra_sql = (", " + ", ".join(extra_selects)) if extra_selects else ""
    sql = f"""
        SELECT
            s.{quote_ident(rid_col)} AS restaurant_id,
            {pid_expr} AS place_id,
            s.{quote_ident(name_col)} AS restaurant_name,
            COALESCE(NULLIF(TRIM(s.{quote_ident(cat_col)}), ''), '미분류') AS category,
            COALESCE(s.{quote_ident(addr_col)}, '') AS address,
            COUNT(DISTINCT r.{quote_ident(r_rid)}) AS raw_review_cnt,
            {rp_cnt} AS pred_review_cnt,
            ROUND(AVG({rating_expr}), 2) AS avg_rating
            {extra_sql}
        FROM `restaurants` s
        LEFT JOIN `reviews` r ON r.{quote_ident(r_rest)} = s.{quote_ident(rid_col)}
        {rp_join}
        GROUP BY
            s.{quote_ident(rid_col)},
            {pid_expr},
            s.{quote_ident(name_col)},
            s.{quote_ident(cat_col)},
            s.{quote_ident(addr_col)}
            {(", " + ", ".join(s.split(" AS ")[0] for s in extra_selects)) if extra_selects else ""}
    """
    stores = sanitize_rows(fetch_all(sql))

    # restaurant_information 좌표/이미지 보강
    info_map: Dict[int, Dict[str, Any]] = {}
    if has_info and info_rid and (info_img or info_lat or info_lng):
        cols = [f"{quote_ident(info_rid)} AS restaurant_id"]
        if info_img:
            cols.append(f"{quote_ident(info_img)} AS info_img")
        if info_lat:
            cols.append(f"{quote_ident(info_lat)} AS info_lat")
        if info_lng:
            cols.append(f"{quote_ident(info_lng)} AS info_lng")
        try:
            for ir in sanitize_rows(fetch_all(f"SELECT {', '.join(cols)} FROM `restaurant_information`")):
                if ir.get("restaurant_id") is not None:
                    info_map[int(ir["restaurant_id"])] = ir
        except Exception:
            pass

    for s in stores:
        rid_i = int(s["restaurant_id"])
        ir = info_map.get(rid_i, {})
        s["image_url"] = ir.get("info_img") or s.get("rest_img") or None
        s["phone"] = s.get("rest_phone")
        s["working_time"] = s.get("rest_working_time")
        s["price_range"] = s.get("rest_price_range")
        coord = _valid_coord(ir.get("info_lat") or s.get("rest_lat"), ir.get("info_lng") or s.get("rest_lng"))
        s["latitude"] = coord[0] if coord else None
        s["longitude"] = coord[1] if coord else None
        s["place_id"] = str(s["place_id"]).strip()

    return stores


def _fetch_all_predictions_grouped() -> Dict[str, List[Dict[str, Any]]]:
    if not schema_registry.has_table("restaurants_predictions"):
        return {}
    rows = sanitize_rows(fetch_all("SELECT * FROM `restaurants_predictions`"))
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        pid = str(r.get("place_id") or "").strip()
        if not pid:
            continue
        grouped.setdefault(pid, []).append(r)
    return grouped


# ============================================================
# 공개 API용 서비스 함수
# ============================================================
def get_meta() -> Dict[str, Any]:
    schema_registry.ensure_loaded()
    stores = _fetch_bulk_base_stores()

    cat_counts: Dict[str, int] = {}
    for s in stores:
        cat = str(s.get("category") or "미분류")
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
    categories = [
        {"name": name, "count": cnt}
        for name, cnt in sorted(cat_counts.items(), key=lambda x: (-x[1], x[0]))
    ]

    total_raw_reviews = sum(int(s.get("raw_review_cnt") or 0) for s in stores)
    total_pred_reviews = sum(int(s.get("pred_review_cnt") or 0) for s in stores)

    analyzed_stores = 0
    if schema_registry.has_table("restaurants_predictions"):
        cnt_row = fetch_one("SELECT COUNT(DISTINCT `place_id`) AS cnt FROM `restaurants_predictions`")
        analyzed_stores = int((cnt_row or {}).get("cnt") or 0)

    return {
        "stats": {
            "total_restaurants": len(stores),
            "analyzed_restaurants": analyzed_stores,
            "total_reviews": total_raw_reviews,
            "predicted_reviews": total_pred_reviews,
            "category_count": len(categories),
        },
        "categories": categories,
        "party_tags": [{"tag": t, "label": PARTY_TAG_LABELS[t]} for t in PARTY_TAGS],
        "quality_tags": QUALITY_TAGS,
        "all_tags": ALL_TAGS,
        "tables_present": [t for t in ALL_TABLES if schema_registry.has_table(t)],
    }


def list_restaurants(
    party: str = "",
    tier_mode: str = "all_assigned",
    category: str = "",
    keyword: str = "",
    sort: str = "score",
    page: int = 1,
    page_size: int = 20,
) -> Dict[str, Any]:
    stores = _fetch_bulk_base_stores()
    preds_by_pid = _fetch_all_predictions_grouped()
    price_map = _fetch_bulk_price_ranges()
    top_react_map = _fetch_bulk_top_reactions()

    kw = keyword.strip()
    menu_match_ids: set = set()
    review_match_ids: set = set()
    if kw:
        menu_match_ids, review_match_ids = _fetch_bulk_search_matches(kw)

    if tier_mode == "strong":
        allowed_tiers = {"대표"}
    elif tier_mode == "strong_general":
        allowed_tiers = {"대표", "일반"}
    else:
        allowed_tiers = {"대표", "일반", "기본"}

    enriched: List[Dict[str, Any]] = []
    kw_lower = kw.lower()

    for s in stores:
        rid_i = int(s["restaurant_id"])
        pid = s["place_id"]
        pred_rows = preds_by_pid.get(pid, [])
        pred_map = {str(r.get("tag")): r for r in pred_rows}

        # 카테고리 필터
        if category and category != "전체" and s["category"] != category:
            continue

        # 인원 태그 필터
        matched_party_tier: Optional[str] = None
        matched_party_wilson: float = -1.0
        if party and party != "전체":
            prow = pred_map.get(party)
            if not prow or str(prow.get("tier")) not in allowed_tiers:
                continue
            matched_party_tier = str(prow.get("tier"))
            matched_party_wilson = _safe_float(prow.get("wilson_total")) or 0.0

        # 키워드 필터 (매장명/카테고리/주소/메뉴/리뷰/반응)
        match_reasons: List[str] = []
        if kw:
            if kw_lower in s["restaurant_name"].lower():
                match_reasons.append("매장명")
            if kw_lower in s["category"].lower():
                match_reasons.append("카테고리")
            if kw_lower in s["address"].lower():
                match_reasons.append("주소")
            if rid_i in menu_match_ids:
                match_reasons.append("메뉴")
            if rid_i in review_match_ids:
                match_reasons.append("리뷰·반응")
            if not match_reasons:
                continue

        score_info = _compute_composite_score(pred_rows, _safe_float(s.get("avg_rating")))
        assigned_tags = [
            {
                "tag": str(r.get("tag")),
                "tier": str(r.get("tier")),
                "rank_in_tag": to_jsonable(r.get("rank_in_tag")),
                "pos_ratio": _safe_float(r.get("pos_ratio")),
                "wilson_n": _safe_float(r.get("wilson_n")),
            }
            for r in pred_rows
            if str(r.get("tier")) in ("대표", "일반", "기본")
        ]
        tier_rank = {"대표": 0, "일반": 1, "기본": 2}
        assigned_tags.sort(key=lambda x: (tier_rank.get(x["tier"], 9), -(x["wilson_n"] or 0)))

        price_info = price_map.get(
            rid_i,
            {
                "min": None,
                "max": None,
                "text": str(s["price_range"]) if s.get("price_range") else None,
            },
        )
        top_react = top_react_map.get(rid_i)

        enriched.append(
            {
                "restaurant_id": rid_i,
                "place_id": pid,
                "restaurant_name": s["restaurant_name"],
                "category": s["category"],
                "address": s["address"],
                "image_url": s["image_url"],
                "raw_review_cnt": int(s.get("raw_review_cnt") or 0),
                "pred_review_cnt": int(s.get("pred_review_cnt") or 0),
                "avg_rating": _safe_float(s.get("avg_rating")),
                "composite_score": score_info["score"],
                "price_range": price_info["text"],
                "top_keyword": top_react["label"] if top_react else None,
                "assigned_tags": assigned_tags[:6],
                "matched_party_tier": matched_party_tier,
                "matched_party_wilson": matched_party_wilson if matched_party_wilson >= 0 else None,
                "match_reasons": match_reasons,
                "analyzed": bool(pred_rows),
            }
        )

    # 정렬
    if sort == "reviews":
        enriched.sort(key=lambda x: (-(x["raw_review_cnt"]), -(x["composite_score"] or 0)))
    elif sort == "rating":
        enriched.sort(key=lambda x: (-(x["avg_rating"] or -1), -(x["raw_review_cnt"])))
    elif sort == "tag" and party and party != "전체":
        t_ord = {"대표": 0, "일반": 1, "기본": 2}
        enriched.sort(
            key=lambda x: (
                t_ord.get(x["matched_party_tier"] or "", 9),
                -(x["matched_party_wilson"] or -1),
                -(x["composite_score"] or -1),
            )
        )
    else:  # score
        enriched.sort(
            key=lambda x: (
                0 if x["analyzed"] else 1,
                -(x["composite_score"] or -1),
                -(x["pred_review_cnt"]),
            )
        )

    total = len(enriched)
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    start = (page - 1) * page_size
    items = enriched[start : start + page_size]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, math.ceil(total / page_size)),
        "items": items,
    }


def _fetch_store_review_aspect_stats(restaurant_id: int) -> Dict[str, Any]:
    if not schema_registry.has_table("review_predictions"):
        return {}
    r_rid = schema_registry.col("reviews", "review_id") or "review_id"
    r_rest = schema_registry.col("reviews", "restaurant_id") or "restaurant_id"
    stats: Dict[str, Any] = {}
    for aspect, col in ASPECT_TO_DB_COL.items():
        if not schema_registry.col("review_predictions", col):
            continue
        rows = fetch_all(
            f"""
            SELECT rp.{quote_ident(col)} AS label, COUNT(*) AS cnt
            FROM `review_predictions` rp
            INNER JOIN `reviews` r ON r.{quote_ident(r_rid)} = rp.{quote_ident("review_id")}
            WHERE r.{quote_ident(r_rest)} = %s
            GROUP BY rp.{quote_ident(col)}
            ORDER BY cnt DESC
            """,
            (restaurant_id,),
        )
        counts: Dict[str, int] = {}
        unknown_cnt = 0
        mentioned_cnt = 0
        for r in rows:
            lbl = str(r.get("label") or "알 수 없음")
            cnt = int(r.get("cnt") or 0)
            counts[lbl] = cnt
            if lbl == "알 수 없음":
                unknown_cnt += cnt
            else:
                mentioned_cnt += cnt
        stats[aspect] = {
            "unknown_count": unknown_cnt,
            "mentioned_count": mentioned_cnt,
            "total": unknown_cnt + mentioned_cnt,
            "counts": counts,
        }
    return stats


def _find_similar_or_nearby(
    target_store: Dict[str, Any],
    all_stores: List[Dict[str, Any]],
    preds_by_pid: Dict[str, List[Dict[str, Any]]],
    limit: int = 4,
) -> Tuple[str, List[Dict[str, Any]]]:
    target_rid = int(target_store["restaurant_id"])
    target_pid = target_store["place_id"]
    target_cat = target_store["category"]
    t_lat, t_lng = target_store.get("latitude"), target_store.get("longitude")
    target_party_tags = {
        str(r.get("tag"))
        for r in preds_by_pid.get(target_pid, [])
        if str(r.get("tag")) in PARTY_TAGS and str(r.get("tier")) in ("대표", "일반", "기본")
    }

    has_coords = t_lat is not None and t_lng is not None
    candidates: List[Dict[str, Any]] = []
    for s in all_stores:
        if int(s["restaurant_id"]) == target_rid:
            continue
        pid = s["place_id"]
        pred_rows = preds_by_pid.get(pid, [])
        score_info = _compute_composite_score(pred_rows, _safe_float(s.get("avg_rating")))
        dist_km: Optional[float] = None
        if has_coords and s.get("latitude") is not None and s.get("longitude") is not None:
            dist_km = round(_haversine_km(t_lat, t_lng, s["latitude"], s["longitude"]), 2)

        same_cat = s["category"] == target_cat
        s_party_tags = {
            str(r.get("tag"))
            for r in pred_rows
            if str(r.get("tag")) in PARTY_TAGS and str(r.get("tier")) in ("대표", "일반", "기본")
        }
        shared_party = len(target_party_tags & s_party_tags)

        if has_coords and dist_km is not None:
            candidates.append(
                {
                    "restaurant_id": int(s["restaurant_id"]),
                    "place_id": pid,
                    "restaurant_name": s["restaurant_name"],
                    "category": s["category"],
                    "address": s["address"],
                    "composite_score": score_info["score"],
                    "raw_review_cnt": int(s.get("raw_review_cnt") or 0),
                    "distance_km": dist_km,
                    "same_category": same_cat,
                    "shared_party_tags": shared_party,
                }
            )
        elif same_cat or shared_party > 0:
            candidates.append(
                {
                    "restaurant_id": int(s["restaurant_id"]),
                    "place_id": pid,
                    "restaurant_name": s["restaurant_name"],
                    "category": s["category"],
                    "address": s["address"],
                    "composite_score": score_info["score"],
                    "raw_review_cnt": int(s.get("raw_review_cnt") or 0),
                    "distance_km": None,
                    "same_category": same_cat,
                    "shared_party_tags": shared_party,
                }
            )

    if has_coords and any(c["distance_km"] is not None for c in candidates):
        mode = "nearby"
        candidates.sort(key=lambda c: (c["distance_km"] if c["distance_km"] is not None else 9999.0, -(c["composite_score"] or -1)))
    else:
        mode = "similar"
        candidates.sort(
            key=lambda c: (
                0 if c["same_category"] else 1,
                -c["shared_party_tags"],
                -(c["composite_score"] or -1),
                -c["raw_review_cnt"],
            )
        )
    return mode, candidates[:limit]


def get_restaurant_detail(identifier: str) -> Optional[Dict[str, Any]]:
    all_stores = _fetch_bulk_base_stores()
    target = None
    ident = str(identifier).strip()
    for s in all_stores:
        if s["place_id"] == ident or str(s["restaurant_id"]) == ident:
            target = s
            break
    if not target:
        return None

    rid = int(target["restaurant_id"])
    pid = target["place_id"]
    preds_by_pid = _fetch_all_predictions_grouped()
    pred_rows = preds_by_pid.get(pid, [])

    info_raw = _fetch_store_information(rid, pid)
    menus, menu_price_info = _fetch_store_menus(rid, pid)
    reactions = _fetch_store_reactions(rid, pid)
    analysis_row = _fetch_store_analysis_results(rid, pid)
    collection_state = _fetch_store_collection_state(rid, pid)
    aspect_stats = _fetch_store_review_aspect_stats(rid)

    # restaurant_information에서 추가 표시 정보 정제
    info_fields: Dict[str, Any] = {}
    for logical in ("phone", "hours", "parking", "description", "url", "amenities", "address", "price_range", "visitor_review_count", "blog_review_count"):
        cname = schema_registry.col("restaurant_information", logical)
        if cname and info_raw.get(cname) not in (None, ""):
            info_fields[logical] = info_raw[cname]
    if target.get("phone"):
        info_fields.setdefault("phone", target["phone"])
    if target.get("working_time"):
        info_fields.setdefault("hours", target["working_time"])
    information_items = info_raw.get("_information_items", [])
    if information_items:
        info_fields["information_items"] = information_items

    # 가격대 결정: menus 실가격 우선 -> restaurant_information 가격대 fallback
    price_info = menu_price_info
    if not price_info.get("text"):
        info_min = _parse_price_int(info_raw.get(schema_registry.col("restaurant_information", "min_price") or ""))
        info_max = _parse_price_int(info_raw.get(schema_registry.col("restaurant_information", "max_price") or ""))
        if info_min and info_max:
            price_info = {"min": info_min, "max": info_max, "text": f"{info_min:,}~{info_max:,}원", "source": "restaurant_information"}
        elif info_fields.get("price_range"):
            price_info = {"min": None, "max": None, "text": str(info_fields["price_range"]), "source": "restaurant_information"}
        elif target.get("price_range"):
            price_info = {"min": None, "max": None, "text": str(target["price_range"]), "source": "restaurants"}

    # 핵심/유사 키워드 (reaction_summary -> analysis_results fallback)
    keywords: List[str] = []
    if reactions:
        keywords = [r["label"] for r in reactions[:5]]
    elif analysis_row:
        kw_col = schema_registry.col("analysis_results", "keywords")
        if kw_col:
            keywords = _parse_keywords_value(analysis_row.get(kw_col))

    # 종합 점수 계산
    score_info = _compute_composite_score(pred_rows, _safe_float(target.get("avg_rating")))
    external_score = None
    if analysis_row:
        sc_col = schema_registry.col("analysis_results", "score")
        if sc_col:
            external_score = _safe_float(analysis_row.get(sc_col))

    # 유사/주변 동선 추천
    rec_mode, recommendations = _find_similar_or_nearby(target, all_stores, preds_by_pid, limit=4)

    # 태그별 정렬
    tag_order = {t: idx for idx, t in enumerate(ALL_TAGS)}
    pred_rows_sorted = sorted(pred_rows, key=lambda r: tag_order.get(str(r.get("tag")), 999))

    return {
        "restaurant": {
            "restaurant_id": rid,
            "place_id": pid,
            "restaurant_name": target["restaurant_name"],
            "category": target["category"],
            "address": info_fields.get("address") or target["address"],
            "image_url": _pick_image_url(info_raw, target) or target.get("image_url"),
            "raw_review_cnt": int(target.get("raw_review_cnt") or 0),
            "pred_review_cnt": int(target.get("pred_review_cnt") or 0),
            "avg_rating": _safe_float(target.get("avg_rating")),
            "latitude": target.get("latitude"),
            "longitude": target.get("longitude"),
        },
        "information": info_fields,
        "information_raw_present": bool(info_raw),
        "price_range": price_info,
        "menus": menus,
        "keywords": keywords,
        "score": score_info,
        "analysis_score": external_score,
        "analysis_results": analysis_row,
        "collection_state": collection_state,
        "predictions": pred_rows_sorted,
        "reactions": reactions,
        "aspect_stats": aspect_stats,
        "recommendation_mode": rec_mode,
        "recommendations": recommendations,
    }


def get_restaurant_reviews(
    identifier: str,
    aspect: str = "",
    label: str = "",
    keyword: str = "",
    sort: str = "latest",
    page: int = 1,
    page_size: int = 15,
) -> Optional[Dict[str, Any]]:
    schema_registry.ensure_loaded()
    pid_expr = _place_id_expr("s")
    rid_col = schema_registry.col("restaurants", "restaurant_id") or "restaurant_id"
    store = fetch_one(
        f"""
        SELECT s.{quote_ident(rid_col)} AS restaurant_id
        FROM `restaurants` s
        WHERE {pid_expr} = %s OR CAST(s.{quote_ident(rid_col)} AS CHAR) = %s
        LIMIT 1
        """,
        (identifier, identifier),
    )
    if not store:
        return None
    rest_id = int(store["restaurant_id"])

    r_rid = schema_registry.col("reviews", "review_id") or "review_id"
    r_rest = schema_registry.col("reviews", "restaurant_id") or "restaurant_id"
    r_text = schema_registry.col("reviews", "review_text") or "review_text"
    r_date = schema_registry.col("reviews", "review_date")
    r_rating = schema_registry.col("reviews", "rating")
    r_user = schema_registry.col("reviews", "user")

    selects = [
        f"r.{quote_ident(r_rid)} AS review_id",
        f"r.{quote_ident(r_text)} AS review_text",
        f"r.{quote_ident(r_date)} AS review_date" if r_date else "NULL AS review_date",
        f"r.{quote_ident(r_rating)} AS rating" if r_rating else "NULL AS rating",
        f"r.{quote_ident(r_user)} AS author" if r_user else "NULL AS author",
    ]
    has_rp = schema_registry.has_table("review_predictions")
    if has_rp:
        for col in ASPECT_TO_DB_COL.values():
            if schema_registry.col("review_predictions", col):
                selects.append(f"rp.{quote_ident(col)} AS {quote_ident(col)}")

    where = [f"r.{quote_ident(r_rest)} = %s"]
    params: List[Any] = [rest_id]

    if has_rp and aspect in ASPECT_TO_DB_COL and label and label != "전체":
        db_col = ASPECT_TO_DB_COL[aspect]
        if schema_registry.col("review_predictions", db_col):
            where.append(f"rp.{quote_ident(db_col)} = %s")
            params.append(label)

    if keyword.strip():
        where.append(f"r.{quote_ident(r_text)} LIKE %s")
        params.append(f"%{keyword.strip()}%")

    rp_join = f"LEFT JOIN `review_predictions` rp ON rp.`review_id` = r.{quote_ident(r_rid)}" if has_rp else ""
    where_sql = " WHERE " + " AND ".join(where)

    cnt_row = fetch_one(
        f"SELECT COUNT(*) AS cnt FROM `reviews` r {rp_join}{where_sql}",
        params,
    )
    total = int((cnt_row or {}).get("cnt") or 0)

    if sort == "rating" and r_rating:
        order_sql = f"ORDER BY {_rating_num_expr('r')} DESC, r.{quote_ident(r_rid)} DESC"
    elif r_date:
        order_sql = f"ORDER BY r.{quote_ident(r_date)} DESC, r.{quote_ident(r_rid)} DESC"
    else:
        order_sql = f"ORDER BY r.{quote_ident(r_rid)} DESC"

    page = max(1, page)
    page_size = max(1, min(50, page_size))
    offset = (page - 1) * page_size

    rows = sanitize_rows(
        fetch_all(
            f"""
            SELECT {', '.join(selects)}
            FROM `reviews` r
            {rp_join}
            {where_sql}
            {order_sql}
            LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        )
    )

    # review_reactions + reaction_types 매핑
    rr_map: Dict[str, List[str]] = {}
    if rows and schema_registry.has_table("review_reactions"):
        rr_rid = schema_registry.col("review_reactions", "review_id")
        rr_tid = schema_registry.col("review_reactions", "type_id")
        rr_lbl = schema_registry.col("review_reactions", "label")
        rt_exists = schema_registry.has_table("reaction_types")
        rt_tid = schema_registry.col("reaction_types", "type_id") if rt_exists else None
        rt_lbl = schema_registry.col("reaction_types", "label") if rt_exists else None

        rev_ids = [r["review_id"] for r in rows]
        placeholders = ", ".join(["%s"] * len(rev_ids))
        if rr_rid:
            try:
                if rt_exists and rr_tid and rt_tid and rt_lbl:
                    rr_rows = fetch_all(
                        f"""
                        SELECT rr.{quote_ident(rr_rid)} AS review_id, rt.{quote_ident(rt_lbl)} AS label
                        FROM `review_reactions` rr
                        LEFT JOIN `reaction_types` rt ON rr.{quote_ident(rr_tid)} = rt.{quote_ident(rt_tid)}
                        WHERE rr.{quote_ident(rr_rid)} IN ({placeholders})
                        """,
                        rev_ids,
                    )
                elif rr_lbl:
                    rr_rows = fetch_all(
                        f"""
                        SELECT rr.{quote_ident(rr_rid)} AS review_id, rr.{quote_ident(rr_lbl)} AS label
                        FROM `review_reactions` rr
                        WHERE rr.{quote_ident(rr_rid)} IN ({placeholders})
                        """,
                        rev_ids,
                    )
                else:
                    rr_rows = []
                for rr in rr_rows:
                    lbl = str(rr.get("label") or "").strip()
                    if lbl:
                        rr_map.setdefault(str(rr["review_id"]), []).append(lbl)
            except Exception:
                pass

    items = []
    for r in rows:
        aspects = {}
        for asp, db_col in ASPECT_TO_DB_COL.items():
            if db_col in r:
                aspects[asp] = r[db_col]
        items.append(
            {
                "review_id": r["review_id"],
                "review_date": r.get("review_date"),
                "rating": r.get("rating"),
                "author": r.get("author"),
                "review_text": r.get("review_text") or "",
                "aspects": aspects,
                "reactions": rr_map.get(str(r["review_id"]), []),
            }
        )

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, math.ceil(total / page_size)),
        "items": items,
    }


def get_rankings(
    tag: str = "맛",
    tier: str = "전체",
    category: str = "",
    page: int = 1,
    page_size: int = 30,
) -> Dict[str, Any]:
    if not schema_registry.has_table("restaurants_predictions"):
        return {"tag": tag, "total": 0, "items": [], "tier_counts": {}}

    where = ["`tag` = %s"]
    params: List[Any] = [tag]
    if tier and tier != "전체":
        where.append("`tier` = %s")
        params.append(tier)
    else:
        where.append("`tier` IN ('대표', '일반', '기본')")

    if category and category != "전체":
        where.append("`category` = %s")
        params.append(category)

    where_sql = " WHERE " + " AND ".join(where)

    tier_rows = fetch_all(
        """
        SELECT `tier`, COUNT(*) AS cnt
        FROM `restaurants_predictions`
        WHERE `tag` = %s
        GROUP BY `tier`
        """,
        (tag,),
    )
    tier_counts = {str(r["tier"]): int(r["cnt"]) for r in tier_rows}

    cnt_row = fetch_one(f"SELECT COUNT(*) AS cnt FROM `restaurants_predictions`{where_sql}", params)
    total = int((cnt_row or {}).get("cnt") or 0)

    page = max(1, page)
    page_size = max(1, min(100, page_size))
    offset = (page - 1) * page_size

    rows = sanitize_rows(
        fetch_all(
            f"""
            SELECT *
            FROM `restaurants_predictions`
            {where_sql}
            ORDER BY
                FIELD(`tier`, '대표', '일반', '기본', '미통과'),
                CASE WHEN `rank_in_tag` IS NULL THEN 999999 ELSE `rank_in_tag` END ASC,
                `wilson_total` DESC,
                `wilson_n` DESC
            LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        )
    )

    return {
        "tag": tag,
        "tier_counts": tier_counts,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, math.ceil(total / page_size)),
        "items": rows,
    }


def get_system_status() -> Dict[str, Any]:
    schema_registry.ensure_loaded(force_refresh=True)
    table_counts: List[Dict[str, Any]] = []
    for diag in schema_registry.get_diagnostics():
        tname = diag["table"]
        row_cnt: Optional[int] = None
        if diag["exists"]:
            try:
                cnt_row = fetch_one(f"SELECT COUNT(*) AS cnt FROM {quote_ident(tname)}")
                row_cnt = int((cnt_row or {}).get("cnt") or 0)
            except Exception:
                row_cnt = None
        table_counts.append({**diag, "row_count": row_cnt})

    # 인원수 태그 요약
    party_summary: List[Dict[str, Any]] = []
    if schema_registry.has_table("restaurants_predictions"):
        party_summary = sanitize_rows(
            fetch_all(
                """
                SELECT
                    `tag`,
                    SUM(CASE WHEN `tier` = '대표' THEN 1 ELSE 0 END) AS strong_cnt,
                    SUM(CASE WHEN `tier` = '일반' THEN 1 ELSE 0 END) AS general_cnt,
                    SUM(CASE WHEN `tier` = '기본' THEN 1 ELSE 0 END) AS default_cnt,
                    SUM(CASE WHEN `tier` = '미통과' THEN 1 ELSE 0 END) AS failed_cnt,
                    COUNT(*) AS total_rows
                FROM `restaurants_predictions`
                WHERE `tag` IN ('인원-혼밥', '인원-2인', '인원-가족', '인원-단체')
                GROUP BY `tag`
                ORDER BY FIELD(`tag`, '인원-혼밥', '인원-2인', '인원-가족', '인원-단체')
                """
            )
        )

    # 수집 상태 요약 (restaurant_collection_state)
    collection_summary: List[Dict[str, Any]] = []
    collection_recent: List[Dict[str, Any]] = []
    if schema_registry.has_table("restaurant_collection_state"):
        st_col = schema_registry.col("restaurant_collection_state", "status")
        upd_col = schema_registry.col("restaurant_collection_state", "updated_at")
        if st_col:
            try:
                collection_summary = sanitize_rows(
                    fetch_all(
                        f"SELECT COALESCE(CAST({quote_ident(st_col)} AS CHAR), 'NULL') AS status, COUNT(*) AS cnt "
                        f"FROM `restaurant_collection_state` GROUP BY {quote_ident(st_col)} ORDER BY cnt DESC"
                    )
                )
            except Exception:
                pass
        try:
            order_sql = f" ORDER BY {quote_ident(upd_col)} DESC" if upd_col else ""
            collection_recent = sanitize_rows(
                fetch_all(f"SELECT * FROM `restaurant_collection_state`{order_sql} LIMIT 15")
            )
        except Exception:
            pass

    # 마이그레이션 이력 (collection_migrations)
    migrations_recent: List[Dict[str, Any]] = []
    if schema_registry.has_table("collection_migrations"):
        app_col = schema_registry.col("collection_migrations", "applied_at")
        id_col = schema_registry.col("collection_migrations", "id")
        ord_col = app_col or id_col
        order_sql = f" ORDER BY {quote_ident(ord_col)} DESC" if ord_col else ""
        try:
            migrations_recent = sanitize_rows(
                fetch_all(f"SELECT * FROM `collection_migrations`{order_sql} LIMIT 20")
            )
        except Exception:
            pass

    # analysis_results 미리보기
    analysis_preview: List[Dict[str, Any]] = []
    if schema_registry.has_table("analysis_results"):
        try:
            analysis_preview = sanitize_rows(fetch_all("SELECT * FROM `analysis_results` LIMIT 5"))
        except Exception:
            pass

    return {
        "tables": table_counts,
        "party_summary": party_summary,
        "collection_summary": collection_summary,
        "collection_recent": collection_recent,
        "migrations_recent": migrations_recent,
        "analysis_preview": analysis_preview,
    }
