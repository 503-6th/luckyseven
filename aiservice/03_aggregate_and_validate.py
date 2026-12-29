# 전체 리뷰 30건 이상인 식당을 대상으로, 속성별 유효 리뷰('알 수 없음' 제외 및 최소 확신도 충족)의 긍정 비율에 대한 윌슨 95% 신뢰구간 하한(wilson_n)이 속성별 기준치를 넘는 곳을 일반으로 선별하고, 그중 전체 리뷰 대비 유효 리뷰 비중(n/N)까지 기준치를 넘는 곳을 대표로 분류한 뒤 wilson_N 순으로 정렬한 코드

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


# ============================================================
# 1. 설정 (2축·2단계 기준만 반영)
# ============================================================
INPUT_CSV = Path("outputs/analysis/predictions.csv")
OUT_LONG_CSV = Path("restaurant_tags_long.csv")
OUT_SUMMARY_CSV = Path("restaurant_tags_summary.csv")

MIN_TOTAL_REVIEWS = 30
Z_95 = 1.959963984540054  # 95% 신뢰수준 상수


@dataclass(frozen=True)
class TagRule:
    tag: str          # 최종 출력 태그명
    attr: str         # predictions.csv 컬럼 접두사 ({attr}_label, {attr}_conf)
    pos_label: str    # 긍정으로 볼 라벨
    conf_min: float   # 유효 리뷰로 인정할 최소 신뢰도
    w_min: float      # 1축(품질): Wilson(k, n) 최소 하한 -> 일반(호평) 통과 기준
    vr_min: float     # 2축(현저성): 유효 비중(n/N) 최소 기준 -> 대표(강점) 추가 기준


TAG_RULES = [
    TagRule(tag="맛",          attr="맛",    pos_label="긍정", conf_min=0.7, w_min=0.96, vr_min=0.85),
    TagRule(tag="서비스",      attr="서비스", pos_label="긍정", conf_min=0.7, w_min=0.88, vr_min=0.15),
    TagRule(tag="위생",        attr="위생",  pos_label="긍정", conf_min=0.7, w_min=0.85, vr_min=0.10),
    TagRule(tag="가성비",      attr="가성비", pos_label="긍정", conf_min=0.7, w_min=0.85, vr_min=0.10),
    TagRule(tag="분위기-조용", attr="분위기", pos_label="조용", conf_min=0.0, w_min=0.75, vr_min=0.02),
]


# ============================================================
# 2. Wilson 신뢰구간 하한 함수 (외부 라이브러리 불필요)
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
# 3. 입력 데이터 검증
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

    for r in rules:
        lc, cc = f"{r.attr}_label", f"{r.attr}_conf"
        assert df[lc].notna().all(), f"{lc} 결측치 존재"
        assert df[cc].notna().all(), f"{cc} 결측치 존재"
        c_min, c_max = float(df[cc].min()), float(df[cc].max())
        assert 0.0 <= c_min and c_max <= 1.0, f"{cc} 범위 이탈: [{c_min}, {c_max}]"
        labels = sorted(df[lc].unique().tolist())
        assert r.pos_label in labels, f"{lc}에 '{r.pos_label}' 라벨 없음: {labels}"


# ============================================================
# 4. 2축·2단계 집계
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
        )  # k / n (유효 내 긍정률)
        g["pos_share_all"] = g["pos_cnt"] / g["total_reviews"]  # k / N = (n/N) * (k/n)

        g["wilson_n"] = [
            wilson_lower(k, n) for k, n in zip(g["pos_cnt"], g["valid_cnt"])
        ]  # 1축: 품질 점수
        g["wilson_N"] = [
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
            ["wilson_N", "wilson_n", "valid_cnt"], ascending=False
        ).index
        g.loc[passed_idx, "rank_in_tag"] = np.arange(1, len(passed_idx) + 1)
        g["rank_in_tag"] = g["rank_in_tag"].astype("Int64")

        frames.append(g)

    cols = [
        "tag", "rank_in_tag", "tier", "pass_general", "pass_strong",
        "place_id", "restaurant_name", "category",
        "pos_cnt", "neg_or_other_cnt", "valid_cnt", "total_reviews",
        "valid_ratio", "pos_ratio", "pos_share_all",
        "wilson_n", "wilson_N",
        "conf_min", "w_min", "vr_min",
    ]
    return pd.concat(frames, ignore_index=True)[cols]


# ============================================================
# 5. 집계 결과 불변식 & 경계 사례 검증
# ============================================================
def validate_results(long_df: pd.DataFrame, rules: list[TagRule]) -> None:
    # (A) 수학적·논리적 불변식 assert
    assert (long_df["valid_cnt"] <= long_df["total_reviews"]).all(), "valid_cnt > total_reviews"
    assert (long_df["pos_cnt"] <= long_df["valid_cnt"]).all(), "pos_cnt > valid_cnt"
    assert (long_df["neg_or_other_cnt"] >= 0).all(), "neg_or_other_cnt < 0"
    assert ((long_df["valid_ratio"] >= 0) & (long_df["valid_ratio"] <= 1)).all()
    assert ((long_df["pos_ratio"] >= 0) & (long_df["pos_ratio"] <= 1)).all()
    assert ((long_df["wilson_n"] >= 0) & (long_df["wilson_n"] <= 1)).all()
    assert ((long_df["wilson_N"] >= 0) & (long_df["wilson_N"] <= 1)).all()
    assert (long_df["wilson_N"] <= long_df["wilson_n"] + 1e-12).all(), "wilson_N > wilson_n"

    # 항등식 k/N == (n/N) * (k/n) 검증
    nz = long_df["valid_cnt"] > 0
    assert np.allclose(
        long_df.loc[nz, "pos_share_all"],
        long_df.loc[nz, "valid_ratio"] * long_df.loc[nz, "pos_ratio"],
        atol=1e-12,
    ), "항등식 k/N = (n/N)*(k/n) 불일치"

    # 등급 조건 검증
    assert (long_df.loc[long_df["tier"] == "대표", "pass_general"]).all()
    assert (long_df.loc[long_df["tier"] == "대표", "valid_ratio"] >= long_df.loc[long_df["tier"] == "대표", "vr_min"]).all()
    assert (long_df.loc[long_df["tier"] == "일반", "valid_ratio"] < long_df.loc[long_df["tier"] == "일반", "vr_min"]).all()
    assert (long_df.loc[long_df["tier"] == "미통과", "wilson_n"] < long_df.loc[long_df["tier"] == "미통과", "w_min"]).all()
    assert long_df.loc[long_df["pass_general"], "rank_in_tag"].notna().all()
    assert long_df.loc[~long_df["pass_general"], "rank_in_tag"].isna().all()

    print(f"\n[2/4] 집계 불변식 assert 전체 통과 ({long_df['place_id'].nunique()}곳 × {len(rules)}개 태그 = {len(long_df):,}행)")

    # (B) 태그별 통과 현황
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
            "미통과": int((sub["tier"] == "미통과").sum()),
        })
    print("\n[3/4] 태그별 통과 현황 요약")
    print(pd.DataFrame(summary_rows).to_string(index=False))

    # (C) 경계 사례 검증
    print("\n[4/4] 태그별 경계 사례 & 랭킹 검증")
    for r in rules:
        sub = long_df[long_df["tag"] == r.tag]
        print(f"\n--- [{r.tag}] (conf≥{r.conf_min}, wilson_n≥{r.w_min}, n/N≥{r.vr_min*100:.0f}%) ---")

        top = sub[sub["pass_general"]].sort_values("rank_in_tag").head(3)
        print("  ▶ 랭킹 TOP 3 (일반 통과 내 Wilson(k,N) 순):")
        for _, x in top.iterrows():
            print(
                f"    #{int(x['rank_in_tag'])} [{x['tier']}] {x['restaurant_name']} | "
                f"{x['pos_cnt']}/{x['valid_cnt']} (전체 {x['total_reviews']}) | "
                f"n/N={x['valid_ratio']*100:.1f}%, k/n={x['pos_ratio']*100:.1f}%, "
                f"w_n={x['wilson_n']:.3f}, w_N={x['wilson_N']:.3f}"
            )

        only_gen = sub[sub["tier"] == "일반"].sort_values("valid_cnt", ascending=False).head(3)
        print("  ▶ 일반만 통과 (품질 OK, 비중 미달 -> 대표 제외) TOP 3:")
        if only_gen.empty:
            print("    (없음)")
        else:
            for _, x in only_gen.iterrows():
                print(
                    f"    - {x['restaurant_name']} | {x['pos_cnt']}/{x['valid_cnt']} (전체 {x['total_reviews']}) | "
                    f"n/N={x['valid_ratio']*100:.1f}%, w_n={x['wilson_n']:.3f}, w_N={x['wilson_N']:.3f}"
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

    # (D) w_min ±0.02 민감도 점검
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
# 6. 매장별 1행 요약 테이블 생성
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
    summary = base.merge(strong_tags, on="place_id", how="left")
    summary = summary.merge(general_only_tags, on="place_id", how="left")
    summary["대표_태그"] = summary["대표_태그"].fillna("")
    summary["일반_태그"] = summary["일반_태그"].fillna("")
    summary["대표_개수"] = summary["대표_태그"].apply(lambda s: len(s.split(", ")) if s else 0)
    summary["일반_개수"] = summary["일반_태그"].apply(lambda s: len(s.split(", ")) if s else 0)
    return summary.reset_index(drop=True)


def main() -> None:
    df = pd.read_csv(INPUT_CSV, encoding="utf-8-sig")
    validate_input(df, TAG_RULES)

    long_df = aggregate_tags(df, TAG_RULES, min_total=MIN_TOTAL_REVIEWS)
    validate_results(long_df, TAG_RULES)

    summary_df = build_store_summary(long_df)

    long_df.to_csv(OUT_LONG_CSV, index=False, encoding="utf-8-sig")
    summary_df.to_csv(OUT_SUMMARY_CSV, index=False, encoding="utf-8-sig")
    print(f"\n저장 완료: {OUT_LONG_CSV} ({len(long_df):,}행), {OUT_SUMMARY_CSV} ({len(summary_df):,}행)")
    print("\n대표 태그 최다 보유 매장 TOP 5:")
    print(
        summary_df.sort_values(["대표_개수", "일반_개수", "total_reviews"], ascending=False)
        .head(5)[["restaurant_name", "total_reviews", "대표_개수", "대표_태그", "일반_태그"]]
        .to_string(index=False)
    )


if __name__ == "__main__":
    main()
