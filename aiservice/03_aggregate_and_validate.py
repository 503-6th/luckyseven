# 전체 리뷰 30건 이상인 식당을 대상으로, MySQL DB(restaurants, reviews, review_predictions)를 조회해
# 속성별 유효 리뷰('알 수 없음' 제외 및 최소 확신도 충족)의 긍정 비율에 대한 윌슨 95% 신뢰구간 하한(wilson_n)을 계산하고,
# 인원수 태그가 모두 미통과인 매장(유효 인원 언급 1건 이상)에는 '기본' 태그 1개를 보정 부여한 뒤
# 결과를 MySQL restaurants_predictions 테이블에 UPSERT하는 코드

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pymysql
import pymysql.cursors
from dotenv import load_dotenv


# ============================================================
# 1. 설정 (DB 및 2축·2단계 기준)
# ============================================================
DEFAULT_ENV_FILE = ".env"
PREDICTIONS_TABLE = "review_predictions"
RESTAURANTS_PREDICTIONS_TABLE = "restaurants_predictions"

# 필요 시 로컬 CSV 백업도 유지 (False로 바꾸면 DB에만 저장)
SAVE_LOCAL_CSV = True
OUT_LONG_CSV = Path("restaurant_tags_long.csv")
OUT_SUMMARY_CSV = Path("restaurant_tags_summary.csv")

MIN_TOTAL_REVIEWS = 30
MIN_PARTY_FALLBACK_CNT = 2  # 기본 인원수 보정 시 우선 적용할 최소 언급 건수
Z_95 = 1.959963984540054    # 95% 신뢰수준 상수


@dataclass(frozen=True)
class TagRule:
    tag: str          # 최종 출력 태그명
    attr: str         # 컬럼 접두사 ({attr}_label, {attr}_conf)
    pos_label: str    # 긍정(또는 해당 유형)으로 볼 라벨
    conf_min: float   # 유효 리뷰로 인정할 최소 신뢰도
    w_min: float      # 1축(품질): Wilson(k, n) 최소 하한 -> 일반(호평) 통과 기준
    vr_min: float     # 2축(현저성): 유효 비중(n/N) 최소 기준 -> 대표(강점) 추가 기준


TAG_RULES = [
    # 기존 속성 (맛 / 서비스 / 위생 / 가성비 / 분위기)
    TagRule(tag="맛",          attr="맛",    pos_label="긍정",            conf_min=0.7, w_min=0.96, vr_min=0.85),
    TagRule(tag="서비스",      attr="서비스", pos_label="긍정",            conf_min=0.7, w_min=0.88, vr_min=0.15),
    TagRule(tag="위생",        attr="위생",  pos_label="긍정",            conf_min=0.7, w_min=0.85, vr_min=0.10),
    TagRule(tag="가성비",      attr="가성비", pos_label="긍정",            conf_min=0.7, w_min=0.85, vr_min=0.10),
    TagRule(tag="분위기-조용", attr="분위기", pos_label="조용",            conf_min=0.0, w_min=0.75, vr_min=0.02),

    # 인원수 속성 (상위 10~20% 커트라인 & Wilson 하한 보정 반영)
    TagRule(tag="인원-혼밥",   attr="인원",  pos_label="1인(혼밥)",        conf_min=0.0, w_min=0.05, vr_min=0.15),
    TagRule(tag="인원-2인",    attr="인원",  pos_label="2인(연인)",        conf_min=0.0, w_min=0.30, vr_min=0.15),
    TagRule(tag="인원-가족",   attr="인원",  pos_label="3~4인(가족)",      conf_min=0.0, w_min=0.60, vr_min=0.20),
    TagRule(tag="인원-단체",   attr="인원",  pos_label="5인 이상(동호회)", conf_min=0.0, w_min=0.25, vr_min=0.15),
]

CREATE_RESTAURANTS_PREDICTIONS_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {RESTAURANTS_PREDICTIONS_TABLE} (
    place_id VARCHAR(64) NOT NULL,
    tag VARCHAR(50) NOT NULL,
    rank_in_tag INT NULL,
    tier VARCHAR(20) NOT NULL,
    pass_general TINYINT(1) NOT NULL,
    pass_strong TINYINT(1) NOT NULL,
    restaurant_name VARCHAR(255) NOT NULL,
    category VARCHAR(100) NULL,
    pos_cnt INT NOT NULL,
    neg_or_other_cnt INT NOT NULL,
    valid_cnt INT NOT NULL,
    total_reviews INT NOT NULL,
    valid_ratio DOUBLE NOT NULL,
    pos_ratio DOUBLE NOT NULL,
    pos_share_all DOUBLE NOT NULL,
    wilson_n DOUBLE NOT NULL,
    wilson_total DOUBLE NOT NULL,
    conf_min DOUBLE NOT NULL,
    w_min DOUBLE NOT NULL,
    vr_min DOUBLE NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (place_id, tag)
) CHARACTER SET utf8mb4
"""


# ============================================================
# 2. MySQL 연결 / 조회 / 테이블 생성 / UPSERT
# ============================================================
def load_db_config(env_file: str = DEFAULT_ENV_FILE) -> Dict[str, Any]:
    load_dotenv(env_file)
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
        raise ValueError(f"{env_file} 파일에 host, user, dbname를 설정하세요.")
    return db_config


def connect_mysql(db_config: Dict[str, Any]) -> pymysql.connections.Connection:
    return pymysql.connect(
        host=db_config["host"],
        port=db_config["port"],
        user=db_config["user"],
        password=db_config["password"],
        database=db_config["database"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=10,
        read_timeout=120,
        write_timeout=120,
    )


def ensure_restaurants_predictions_table(db_config: Dict[str, Any]) -> None:
    conn = connect_mysql(db_config)
    try:
        with conn.cursor() as cursor:
            cursor.execute(CREATE_RESTAURANTS_PREDICTIONS_TABLE_SQL)
        conn.commit()
    finally:
        conn.close()


def load_predictions_from_mysql(db_config: Dict[str, Any]) -> pd.DataFrame:
    sql = f"""
        SELECT
            rp.review_id,
            COALESCE(NULLIF(TRIM(s.place_id), ''), CAST(s.restaurant_id AS CHAR)) AS place_id,
            COALESCE(NULLIF(TRIM(s.name), ''), CONCAT('이름없음_', s.restaurant_id)) AS restaurant_name,
            s.category,
            rp.taste_label AS `맛_label`,
            rp.taste_conf AS `맛_conf`,
            rp.value_label AS `가성비_label`,
            rp.value_conf AS `가성비_conf`,
            rp.hygiene_label AS `위생_label`,
            rp.hygiene_conf AS `위생_conf`,
            rp.service_label AS `서비스_label`,
            rp.service_conf AS `서비스_conf`,
            rp.party_size_label AS `인원_label`,
            rp.party_size_conf AS `인원_conf`,
            rp.atmosphere_label AS `분위기_label`,
            rp.atmosphere_conf AS `분위기_conf`
        FROM {PREDICTIONS_TABLE} AS rp
        INNER JOIN reviews AS r
            ON r.review_id = rp.review_id
        INNER JOIN restaurants AS s
            ON s.restaurant_id = r.restaurant_id
    """
    conn = connect_mysql(db_config)
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql)
            rows = cursor.fetchall()
    except pymysql.err.OperationalError as exc:
        if exc.args and exc.args[0] == 1054:
            raise RuntimeError(
                f"{PREDICTIONS_TABLE} 테이블에 *_conf 컬럼이 없습니다. "
                "수정된 02_analyze_reviews_db.py를 먼저 실행하거나 "
                "관리자 계정으로 *_conf 컬럼을 추가한 뒤 다시 실행하세요."
            ) from exc
        raise
    finally:
        conn.close()

    df = pd.DataFrame(rows)
    if df.empty:
        raise ValueError(f"{PREDICTIONS_TABLE} 조인 조회 결과가 비어 있습니다.")

    # DB에서 조회한 실제 확신도(*_conf)를 숫자형으로 변환 (결측/비정상 값은 NaN으로 남겨 검증 단계에서 검출)
    seen_conf_cols = set()
    for r in TAG_RULES:
        conf_col = f"{r.attr}_conf"
        if conf_col not in seen_conf_cols and conf_col in df.columns:
            df[conf_col] = pd.to_numeric(df[conf_col], errors="coerce")
            seen_conf_cols.add(conf_col)

    return df


def save_restaurants_predictions_to_mysql(
    db_config: Dict[str, Any],
    long_df: pd.DataFrame,
    batch_size: int = 500,
) -> int:
    # MySQL 컬럼명 대소문자 비구분 충돌 방지를 위해 wilson_total -> wilson_total로 매핑
    df_to_save = long_df.rename(columns={"wilson_total": "wilson_total"})

    cols = [
        "place_id", "tag", "rank_in_tag", "tier", "pass_general", "pass_strong",
        "restaurant_name", "category",
        "pos_cnt", "neg_or_other_cnt", "valid_cnt", "total_reviews",
        "valid_ratio", "pos_ratio", "pos_share_all",
        "wilson_n", "wilson_total",
        "conf_min", "w_min", "vr_min",
    ]
    placeholders = ", ".join(["%s"] * len(cols))
    update_clause = ",\n            ".join(
        f"{c} = VALUES({c})" for c in cols if c not in ("place_id", "tag")
    )
    sql = f"""
        INSERT INTO {RESTAURANTS_PREDICTIONS_TABLE} ({", ".join(cols)})
        VALUES ({placeholders})
        ON DUPLICATE KEY UPDATE
            {update_clause}
    """

    rows: List[tuple] = []
    for rec in df_to_save[cols].itertuples(index=False, name=None):
        cleaned = []
        for col_name, val in zip(cols, rec):
            if pd.isna(val):
                cleaned.append(None)
            elif col_name in ("pass_general", "pass_strong"):
                cleaned.append(1 if bool(val) else 0)
            elif col_name in ("rank_in_tag", "pos_cnt", "neg_or_other_cnt", "valid_cnt", "total_reviews"):
                cleaned.append(int(val))
            elif col_name in ("valid_ratio", "pos_ratio", "pos_share_all", "wilson_n", "wilson_total", "conf_min", "w_min", "vr_min"):
                cleaned.append(float(val))
            else:
                cleaned.append(str(val))
        rows.append(tuple(cleaned))

    saved_count = 0
    conn = connect_mysql(db_config)
    try:
        with conn.cursor() as cursor:
            for start in range(0, len(rows), batch_size):
                batch = rows[start : start + batch_size]
                cursor.executemany(sql, batch)
                conn.commit()
                saved_count += len(batch)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return saved_count


# ============================================================
# 3. Wilson 신뢰구간 하한 함수 (외부 라이브러리 불필요)
# ============================================================
def wilson_lower(pos: int, total: int, z: float = Z_95) -> float:
    if total <= 0:
        return 0.0
    p = pos / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = p + z2 / (2.0 * total)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)
    return max(0.0, (center - margin) / denom)


# ============================================================
# 4. 입력 데이터 검증
# ============================================================
def validate_input(df: pd.DataFrame, rules: list[TagRule]) -> None:
    required_cols = {"review_id", "place_id", "restaurant_name", "category"}
    for r in rules:
        required_cols.add(f"{r.attr}_label")
        required_cols.add(f"{r.attr}_conf")

    missing = sorted(required_cols - set(df.columns))
    assert not missing, f"필수 컬럼 누락: {missing}"

    dup_cnt = int(df["review_id"].duplicated().sum())
    assert dup_cnt == 0, f"중복 review_id 발견: {dup_cnt}건"
    assert df["place_id"].notna().all(), "place_id 결측치 존재"

    print("[1/4] 입력 데이터 검증 통과")
    print(f"  - 전체 리뷰 수: {len(df):,}건 | 전체 매장 수: {df['place_id'].nunique():,}곳")
    print(f"  - 중복 review_id: {dup_cnt}건 | category 결측: {int(df['category'].isna().sum()):,}건")

    checked_attrs = set()
    for r in rules:
        lc, cc = f"{r.attr}_label", f"{r.attr}_conf"
        if r.attr not in checked_attrs:
            assert df[lc].notna().all(), f"{lc} 결측치 존재"
            null_cnt = int(df[cc].isna().sum())
            assert null_cnt == 0, (
                f"{cc} 결측치(NULL) {null_cnt:,}건 존재: "
                "02_analyze_reviews_db.py --only-unpredicted를 실행해 확신도(*_conf)를 적재하세요."
            )
            c_min, c_max = float(df[cc].min()), float(df[cc].max())
            assert 0.0 <= c_min and c_max <= 1.0, f"{cc} 범위 이탈: [{c_min}, {c_max}]"
            checked_attrs.add(r.attr)
        labels = sorted(df[lc].unique().tolist())
        assert r.pos_label in labels, f"{lc}에 '{r.pos_label}' 라벨 없음: {labels}"
        if r.conf_min > 0:
            mentioned_mask = df[lc] != "알 수 없음"
            mentioned_cnt = int(mentioned_mask.sum())
            filtered_cnt = int((mentioned_mask & (df[cc] < r.conf_min)).sum())
            ratio = (filtered_cnt / mentioned_cnt * 100) if mentioned_cnt > 0 else 0.0
            print(
                f"  - [{r.tag}] conf<{r.conf_min} 제외: "
                f"{filtered_cnt:,}/{mentioned_cnt:,}건 ({ratio:.1f}%)"
            )


# ============================================================
# 5. 2축·2단계 집계 및 기본 인원수 보정
# ============================================================
def aggregate_tags(
    df: pd.DataFrame,
    rules: list[TagRule],
    min_total: int = MIN_TOTAL_REVIEWS,
) -> pd.DataFrame:
    place_meta = (
        df.groupby("place_id", as_index=False)
        .agg(
            restaurant_name=("restaurant_name", "first"),
            category=("category", lambda s: s.dropna().mode().iloc[0] if not s.dropna().empty else "미상"),
            total_reviews=("review_id", "count"),
        )
    )
    place_meta = place_meta[place_meta["total_reviews"] >= min_total].copy()
    place_meta = place_meta.sort_values("place_id").reset_index(drop=True)

    df_f = df[df["place_id"].isin(set(place_meta["place_id"]))]

    frames = []
    for r in rules:
        lc, cc = f"{r.attr}_label", f"{r.attr}_conf"
        valid_df = df_f[(df_f[lc] != "알 수 없음") & (df_f[cc] >= r.conf_min)]

        valid_cnt = valid_df.groupby("place_id").size().rename("valid_cnt")
        pos_cnt = (
            valid_df[valid_df[lc] == r.pos_label]
            .groupby("place_id")
            .size()
            .rename("pos_cnt")
        )

        g = place_meta.merge(valid_cnt, on="place_id", how="left")
        g = g.merge(pos_cnt, on="place_id", how="left")
        g[["valid_cnt", "pos_cnt"]] = g[["valid_cnt", "pos_cnt"]].fillna(0).astype(int)
        g["neg_or_other_cnt"] = g["valid_cnt"] - g["pos_cnt"]

        g["tag"] = r.tag
        g["conf_min"] = r.conf_min
        g["w_min"] = r.w_min
        g["vr_min"] = r.vr_min

        # 핵심 지표
        g["valid_ratio"] = g["valid_cnt"] / g["total_reviews"]  # n / N (현저성)
        g["pos_ratio"] = np.where(
            g["valid_cnt"] > 0, g["pos_cnt"] / g["valid_cnt"], 0.0
        )  # k / n (유효 내 비율)
        g["pos_share_all"] = g["pos_cnt"] / g["total_reviews"]  # k / N = (n/N) * (k/n)

        g["wilson_n"] = [
            wilson_lower(k, n) for k, n in zip(g["pos_cnt"], g["valid_cnt"])
        ]  # 1축: 품질 점수
        g["wilson_total"] = [
            wilson_lower(k, N) for k, N in zip(g["pos_cnt"], g["total_reviews"])
        ]  # 정렬(랭킹) 점수

        # 2단계 판정
        g["pass_general"] = g["wilson_n"] >= r.w_min
        g["pass_strong"] = g["pass_general"] & (g["valid_ratio"] >= r.vr_min)
        g["tier"] = np.where(
            g["pass_strong"], "대표", np.where(g["pass_general"], "일반", "미통과")
        )

        # 통과 매장 내 Wilson(k, N) 순 랭킹 (동점은 wilson_n, valid_cnt 순)
        g["rank_in_tag"] = pd.NA
        passed_idx = g[g["pass_general"]].sort_values(
            ["wilson_total", "wilson_n", "valid_cnt"], ascending=False
        ).index
        g.loc[passed_idx, "rank_in_tag"] = np.arange(1, len(passed_idx) + 1)
        g["rank_in_tag"] = g["rank_in_tag"].astype("Int64")

        frames.append(g)

    cols = [
        "tag", "rank_in_tag", "tier", "pass_general", "pass_strong",
        "place_id", "restaurant_name", "category",
        "pos_cnt", "neg_or_other_cnt", "valid_cnt", "total_reviews",
        "valid_ratio", "pos_ratio", "pos_share_all",
        "wilson_n", "wilson_total",
        "conf_min", "w_min", "vr_min",
    ]
    return pd.concat(frames, ignore_index=True)[cols]


def compute_party_priors(
    df: pd.DataFrame,
    party_rules: List[TagRule],
) -> Dict[str, float]:
    """전체 유효 인원 언급 분포('알 수 없음' 제외)에서 태그별 기준 비중 계산."""
    attr = party_rules[0].attr
    valid_series = df.loc[df[f"{attr}_label"] != "알 수 없음", f"{attr}_label"]
    total_valid = len(valid_series)
    if total_valid == 0:
        return {r.tag: 1.0 / len(party_rules) for r in party_rules}
    counts = valid_series.value_counts()
    return {r.tag: float(counts.get(r.pos_label, 0)) / total_valid for r in party_rules}


def ensure_min_one_party_tag(
    long_df: pd.DataFrame,
    priors: Dict[str, float],
    min_fallback_cnt: int = MIN_PARTY_FALLBACK_CNT,
) -> pd.DataFrame:
    """인원 태그가 모두 미통과이고 valid_cnt가 1 이상인 매장에 '기본' 태그 1개 보정 부여."""
    out = long_df.copy()
    party_tags = list(priors.keys())
    party_df = out[out["tag"].isin(party_tags)]

    passed_places = set(party_df.loc[party_df["pass_general"], "place_id"])
    target_places = party_df.loc[
        (~party_df["place_id"].isin(passed_places)) & (party_df["valid_cnt"] > 0),
        "place_id",
    ].unique()
    if len(target_places) == 0:
        return out

    fb = party_df[
        party_df["place_id"].isin(target_places) & (party_df["pos_cnt"] > 0)
    ].copy()
    if fb.empty:
        return out

    fb["prior"] = fb["tag"].map(priors)
    fb["enough_cnt"] = (fb["pos_cnt"] >= min_fallback_cnt).astype(int)
    fb["wilson_lift"] = np.where(
        (fb["enough_cnt"] == 1) & (fb["prior"] > 0),
        fb["wilson_n"] / fb["prior"],
        0.0,
    )

    # 정렬 우선순위: (1) pos_cnt>=min_fallback_cnt -> (2) wilson_n/prior -> (3) pos_cnt -> (4) wilson_n -> (5) prior
    best_idx = (
        fb.sort_values(
            ["place_id", "enough_cnt", "wilson_lift", "pos_cnt", "wilson_n", "prior"],
            ascending=[True, False, False, False, False, False],
        )
        .groupby("place_id", as_index=False)
        .head(1)
        .index
    )

    out.loc[best_idx, "tier"] = "기본"
    return out


# ============================================================
# 6. 집계 결과 불변식 & 경계 사례 검증
# ============================================================
def validate_results(long_df: pd.DataFrame, rules: list[TagRule]) -> None:
    assert (long_df["valid_cnt"] <= long_df["total_reviews"]).all(), "valid_cnt > total_reviews"
    assert (long_df["pos_cnt"] <= long_df["valid_cnt"]).all(), "pos_cnt > valid_cnt"
    assert (long_df["neg_or_other_cnt"] >= 0).all(), "neg_or_other_cnt < 0"
    assert ((long_df["valid_ratio"] >= 0) & (long_df["valid_ratio"] <= 1)).all()
    assert ((long_df["pos_ratio"] >= 0) & (long_df["pos_ratio"] <= 1)).all()
    assert ((long_df["wilson_n"] >= 0) & (long_df["wilson_n"] <= 1)).all()
    assert ((long_df["wilson_total"] >= 0) & (long_df["wilson_total"] <= 1)).all()
    assert (long_df["wilson_total"] <= long_df["wilson_n"] + 1e-12).all(), "wilson_total > wilson_n"

    nz = long_df["valid_cnt"] > 0
    assert np.allclose(
        long_df.loc[nz, "pos_share_all"],
        long_df.loc[nz, "valid_ratio"] * long_df.loc[nz, "pos_ratio"],
        atol=1e-12,
    ), "항등식 k/N = (n/N)*(k/n) 불일치"

    assert (long_df.loc[long_df["tier"] == "대표", "pass_general"]).all()
    assert (long_df.loc[long_df["tier"] == "대표", "valid_ratio"] >= long_df.loc[long_df["tier"] == "대표", "vr_min"]).all()
    assert (long_df.loc[long_df["tier"] == "일반", "valid_ratio"] < long_df.loc[long_df["tier"] == "일반", "vr_min"]).all()
    assert (~long_df.loc[long_df["tier"] == "기본", "pass_general"]).all()
    assert (long_df.loc[long_df["tier"] == "기본", "pos_cnt"] > 0).all()
    assert (long_df.loc[long_df["tier"] == "미통과", "wilson_n"] < long_df.loc[long_df["tier"] == "미통과", "w_min"]).all()
    assert long_df.loc[long_df["pass_general"], "rank_in_tag"].notna().all()
    assert long_df.loc[~long_df["pass_general"], "rank_in_tag"].isna().all()

    party_tags = [r.tag for r in rules if r.attr == "인원"]
    if party_tags:
        p_df = long_df[long_df["tag"].isin(party_tags)]
        valid_places = set(p_df.loc[p_df["pos_cnt"] > 0, "place_id"])
        tagged_places = set(p_df.loc[p_df["tier"].isin(["대표", "일반", "기본"]), "place_id"])
        assert valid_places.issubset(tagged_places), "인원 태그 누락 매장 존재"
        zero_valid_cnt = p_df.loc[p_df["valid_cnt"] == 0, "place_id"].nunique()
    else:
        zero_valid_cnt = 0

    print(f"\n[2/4] 집계 불변식 assert 전체 통과 ({long_df['place_id'].nunique()}곳 × {len(rules)}개 태그 = {len(long_df):,}행)")
    if party_tags:
        print(f"  - 인원 언급 0건 매장(미통과 유지): {zero_valid_cnt:,}곳")

    summary_rows = []
    for r in rules:
        sub = long_df[long_df["tag"] == r.tag]
        summary_rows.append({
            "태그": r.tag,
            "n/N중앙값(%)": round(sub["valid_ratio"].median() * 100, 2),
            "일반기준(w_n≥)": r.w_min,
            "대표기준(n/N≥%)": round(r.vr_min * 100, 1),
            "일반통과(전체)": int(sub["pass_general"].sum()),
            "대표(2단계)": int((sub["tier"] == "대표").sum()),
            "일반만(1단계)": int((sub["tier"] == "일반").sum()),
            "기본(보정)": int((sub["tier"] == "기본").sum()),
            "미통과": int((sub["tier"] == "미통과").sum()),
        })
    print("\n[3/4] 태그별 통과 현황 요약")
    print(pd.DataFrame(summary_rows).to_string(index=False))

    print("\n[4/4] 태그별 경계 사례 & 랭킹 검증")
    for r in rules:
        sub = long_df[long_df["tag"] == r.tag]
        print(f"\n--- [{r.tag}] (conf≥{r.conf_min}, wilson_n≥{r.w_min}, n/N≥{r.vr_min*100:.0f}%) ---")

        top = sub[sub["pass_general"]].sort_values("rank_in_tag").head(3)
        print("  ▶ 랭킹 TOP 3 (일반 통과 내 Wilson(k,N) 순):")
        if top.empty:
            print("    (없음)")
        else:
            for _, x in top.iterrows():
                print(
                    f"    #{int(x['rank_in_tag'])} [{x['tier']}] {x['restaurant_name']} | "
                    f"{x['pos_cnt']}/{x['valid_cnt']} (전체 {x['total_reviews']}) | "
                    f"n/N={x['valid_ratio']*100:.1f}%, k/n={x['pos_ratio']*100:.1f}%, "
                    f"w_n={x['wilson_n']:.3f}, w_N={x['wilson_total']:.3f}"
                )

        only_gen = sub[sub["tier"] == "일반"].sort_values("valid_cnt", ascending=False).head(3)
        print("  ▶ 일반만 통과 (품질 OK, 비중 미달 -> 대표 제외) TOP 3:")
        if only_gen.empty:
            print("    (없음)")
        else:
            for _, x in only_gen.iterrows():
                print(
                    f"    - {x['restaurant_name']} | {x['pos_cnt']}/{x['valid_cnt']} (전체 {x['total_reviews']}) | "
                    f"n/N={x['valid_ratio']*100:.1f}%, w_n={x['wilson_n']:.3f}, w_N={x['wilson_total']:.3f}"
                )

        noisy = (
            sub[(~sub["pass_general"]) & (sub["valid_ratio"] >= r.vr_min)]
            .sort_values("valid_ratio", ascending=False)
            .head(3)
        )
        print("  ▶ 고비중·품질 미달 차단 (n/N 충족했으나 wilson_n 미달) TOP 3:")
        if noisy.empty:
            print("    (없음)")
        else:
            for _, x in noisy.iterrows():
                print(
                    f"    - {x['restaurant_name']} | {x['pos_cnt']}/{x['valid_cnt']} (전체 {x['total_reviews']}) | "
                    f"n/N={x['valid_ratio']*100:.1f}%, k/n={x['pos_ratio']*100:.1f}%, w_n={x['wilson_n']:.3f}"
                )

    print("\n--- 임계값 민감도 점검 (일반 / 대표 매장 수) ---")
    sens_rows = []
    for r in rules:
        sub = long_df[long_df["tag"] == r.tag]
        row = {"태그": r.tag, "기준_w_min": r.w_min}
        for label, delta in [("w_min-0.02", -0.02), ("현재_기준", 0.0), ("w_min+0.02", 0.02)]:
            w_t = round(r.w_min + delta, 2)
            gen_cnt = int((sub["wilson_n"] >= w_t).sum())
            str_cnt = int(((sub["wilson_n"] >= w_t) & (sub["valid_ratio"] >= r.vr_min)).sum())
            row[label] = f"{gen_cnt} / {str_cnt} (w≥{w_t:.2f})"
        sens_rows.append(row)
    print(pd.DataFrame(sens_rows).to_string(index=False))


# ============================================================
# 7. 매장별 1행 요약 테이블 생성
# ============================================================
def build_store_summary(long_df: pd.DataFrame) -> pd.DataFrame:
    base = (
        long_df[["place_id", "restaurant_name", "category", "total_reviews"]]
        .drop_duplicates()
        .sort_values("total_reviews", ascending=False)
    )
    strong_tags = (
        long_df[long_df["tier"] == "대표"]
        .groupby("place_id")["tag"]
        .apply(lambda s: ", ".join(s))
        .rename("대표_태그")
    )
    general_only_tags = (
        long_df[long_df["tier"] == "일반"]
        .groupby("place_id")["tag"]
        .apply(lambda s: ", ".join(s))
        .rename("일반_태그")
    )
    default_tags = (
        long_df[long_df["tier"] == "기본"]
        .groupby("place_id")["tag"]
        .apply(lambda s: ", ".join(s))
        .rename("기본_태그")
    )
    summary = base.merge(strong_tags, on="place_id", how="left")
    summary = summary.merge(general_only_tags, on="place_id", how="left")
    summary = summary.merge(default_tags, on="place_id", how="left")
    summary["대표_태그"] = summary["대표_태그"].fillna("")
    summary["일반_태그"] = summary["일반_태그"].fillna("")
    summary["기본_태그"] = summary["기본_태그"].fillna("")
    summary["대표_개수"] = summary["대표_태그"].apply(lambda s: len(s.split(", ")) if s else 0)
    summary["일반_개수"] = summary["일반_태그"].apply(lambda s: len(s.split(", ")) if s else 0)
    summary["기본_개수"] = summary["기본_태그"].apply(lambda s: len(s.split(", ")) if s else 0)
    return summary.reset_index(drop=True)


def main() -> None:
    db_config = load_db_config(DEFAULT_ENV_FILE)
    print(f"[DB] {db_config['database']}에서 리뷰 예측 데이터를 조회합니다...")

    df = load_predictions_from_mysql(db_config)
    validate_input(df, TAG_RULES)

    long_df = aggregate_tags(df, TAG_RULES, min_total=MIN_TOTAL_REVIEWS)

    party_rules = [r for r in TAG_RULES if r.attr == "인원"]
    if party_rules:
        party_priors = compute_party_priors(df, party_rules)
        print(
            "[인원 기준 비중] "
            + ", ".join(f"{tag}={p*100:.2f}%" for tag, p in party_priors.items())
        )
        long_df = ensure_min_one_party_tag(
            long_df,
            party_priors,
            min_fallback_cnt=MIN_PARTY_FALLBACK_CNT,
        )

    validate_results(long_df, TAG_RULES)

    # DB 테이블 생성 및 UPSERT
    ensure_restaurants_predictions_table(db_config)
    saved_cnt = save_restaurants_predictions_to_mysql(db_config, long_df)
    print(f"\n[DB 저장 완료] {RESTAURANTS_PREDICTIONS_TABLE} 테이블에 {saved_cnt:,}행 UPSERT 완료")

    summary_df = build_store_summary(long_df)

    if SAVE_LOCAL_CSV:
        long_df.to_csv(OUT_LONG_CSV, index=False, encoding="utf-8-sig")
        summary_df.to_csv(OUT_SUMMARY_CSV, index=False, encoding="utf-8-sig")
        print(f"[CSV 백업 완료] {OUT_LONG_CSV} ({len(long_df):,}행), {OUT_SUMMARY_CSV} ({len(summary_df):,}행)")

    print("\n대표 태그 최다 보유 매장 TOP 5:")
    print(
        summary_df.sort_values(["대표_개수", "일반_개수", "total_reviews"], ascending=False)
        .head(5)[["restaurant_name", "total_reviews", "대표_개수", "대표_태그", "일반_태그", "기본_태그"]]
        .to_string(index=False)
    )


if __name__ == "__main__":
    main()
