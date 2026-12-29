"""Sample distinct DB reviews evenly across the masked reaction categories."""

import json
from collections import deque
from itertools import combinations
import math
import os
import random
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from data.database_connection import connect_database


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MASKING_DATA_PATH = PROJECT_ROOT / "workspace" / "masking_review_data.json"
OUTPUT_PATH = PROJECT_ROOT / "workspace" / "masked_review_samples.json"
BLACKLIST_PATH = PROJECT_ROOT / "blacklist.json"
CATEGORIES = ("맛", "가성비", "위생", "서비스", "인원", "분위기")
# Set an integer to use it as the fixed quota; None prompts at runtime.
SAMPLE_COUNT_PER_CATEGORY: int | None = None
# Add manually identified review IDs here when they are not in blacklist.json.
MANUAL_EXCLUDED_REVIEW_IDS: set[int] = set()

TAGGED_REVIEW_IDS_QUERY = """
    SELECT DISTINCT
        reaction_types.reaction_name AS reaction_keyword,
        reviews.review_id
    FROM review_reactions
    JOIN reaction_types
        ON reaction_types.reaction_id = review_reactions.reaction_id
    JOIN reviews
        ON reviews.review_id = review_reactions.review_id
    JOIN restaurants
        ON restaurants.restaurant_id = reviews.restaurant_id
    WHERE reaction_types.reaction_name IN ({placeholders})
      AND restaurants.place_id IS NOT NULL
      AND TRIM(restaurants.place_id) <> ''
"""

REVIEW_DETAILS_QUERY = """
    SELECT
        reviews.review_id,
        restaurants.place_id,
        reviews.rating,
        reviews.review_date,
        reviews.review_text
    FROM reviews
    JOIN restaurants
        ON restaurants.restaurant_id = reviews.restaurant_id
    WHERE reviews.review_id IN ({placeholders})
      AND restaurants.place_id IS NOT NULL
      AND TRIM(restaurants.place_id) <> ''
"""


def load_keyword_categories(path: Path) -> dict[str, str]:
    """Read reaction keywords and their six masking categories from JSON."""
    with path.open(encoding="utf-8") as input_file:
        records = json.load(input_file)
    if not isinstance(records, list):
        raise ValueError("마스킹 JSON 최상위 값은 배열이어야 합니다.")

    keyword_categories: dict[str, str] = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("마스킹 JSON의 각 항목은 객체여야 합니다.")
        keyword = record.get("reaction_keyword")
        category = record.get("category")
        if not isinstance(keyword, str) or not keyword.strip():
            raise ValueError("reaction_keyword가 비어 있거나 문자열이 아닙니다.")
        if category not in CATEGORIES:
            raise ValueError(f"지원하지 않는 마스킹 category입니다: {category!r}")
        existing_category = keyword_categories.get(keyword)
        if existing_category is not None and existing_category != category:
            raise ValueError(f"reaction_keyword에 category가 중복 지정됐습니다: {keyword}")
        keyword_categories[keyword] = category

    missing_categories = set(CATEGORIES) - set(keyword_categories.values())
    if missing_categories:
        raise ValueError(
            "마스킹 JSON에 category가 없습니다: "
            + ", ".join(sorted(missing_categories))
        )
    return keyword_categories


def build_candidate_pools(
    rows: list[dict[str, Any]],
    keyword_categories: dict[str, str],
    excluded_review_ids: set[int] | None = None,
) -> dict[str, dict[int, set[str]]]:
    """Deduplicate review IDs within each category while retaining matching tags."""
    excluded_review_ids = excluded_review_ids or set()
    pools: dict[str, dict[int, set[str]]] = {
        category: {} for category in CATEGORIES
    }
    for row in rows:
        keyword = row["reaction_keyword"]
        review_id = row["review_id"]
        category = keyword_categories.get(keyword)
        if (
            category is None
            or review_id is None
            or review_id in excluded_review_ids
        ):
            continue
        pools[category].setdefault(review_id, set()).add(keyword)
    return pools


def load_blacklisted_review_ids(path: Path) -> set[int]:
    """Read review IDs from the samples array of a masked-sample JSON file."""
    with path.open(encoding="utf-8") as input_file:
        data = json.load(input_file)
    if not isinstance(data, dict):
        raise ValueError("blacklist.json 최상위 값은 객체여야 합니다.")
    samples = data.get("samples")
    if not isinstance(samples, list):
        raise ValueError("blacklist.json에 samples 배열이 필요합니다.")

    review_ids: set[int] = set()
    for index, sample in enumerate(samples):
        if not isinstance(sample, dict):
            raise ValueError(f"blacklist.json samples[{index}]는 객체여야 합니다.")
        review_id = sample.get("review_id")
        if isinstance(review_id, bool) or not isinstance(review_id, int):
            raise ValueError(
                f"blacklist.json samples[{index}].review_id는 정수여야 합니다."
            )
        review_ids.add(review_id)
    return review_ids


def calculate_quota_bounds(
    pools: dict[str, dict[int, set[str]]],
) -> tuple[int, int]:
    """Return feasible per-category limits while enforcing globally unique IDs."""
    empty_categories = [category for category in CATEGORIES if not pools[category]]
    if empty_categories:
        raise RuntimeError(
            "실제 DB 태그 리뷰가 없는 category가 있습니다: "
            + ", ".join(empty_categories)
        )

    maximum = min(len(pools[category]) for category in CATEGORIES)
    for subset_size in range(1, len(CATEGORIES) + 1):
        for category_subset in combinations(CATEGORIES, subset_size):
            available_ids: set[int] = set()
            for category in category_subset:
                available_ids.update(pools[category])
            maximum = min(maximum, len(available_ids) // subset_size)

    if maximum < 1:
        raise RuntimeError(
            "category 간 review_id 중복 없이 모든 category에서 추출할 수 없습니다."
        )
    return 1, maximum


def prompt_sample_count(
    minimum: int,
    maximum: int,
    default: int,
) -> int:
    """Prompt for a per-category quota within the computed feasible range."""
    while True:
        answer = input(
            f"category별 추출 건수 ({minimum}~{maximum}, 기본값 {default}): "
        ).strip()
        if not answer:
            return default
        try:
            sample_count = int(answer)
        except ValueError:
            print("정수를 입력해 주세요.")
            continue
        if minimum <= sample_count <= maximum:
            return sample_count
        print(f"{minimum}부터 {maximum} 사이의 값을 입력해 주세요.")


def select_balanced_candidates(
    pools: dict[str, dict[int, set[str]]],
    rng: random.Random | None = None,
    sample_count_per_category: int | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """Select an equal quota per category without reusing review IDs."""
    minimum, maximum = calculate_quota_bounds(pools)
    gcd_default = min(
        math.gcd(*(len(pools[category]) for category in CATEGORIES)),
        maximum,
    )
    sample_count = (
        gcd_default
        if sample_count_per_category is None
        else sample_count_per_category
    )
    if (
        isinstance(sample_count, bool)
        or not isinstance(sample_count, int)
        or not minimum <= sample_count <= maximum
    ):
        raise ValueError(
            f"category별 추출 건수는 {minimum}부터 {maximum} 사이여야 합니다."
        )

    rng = rng or random.Random()
    category_indexes = list(range(len(CATEGORIES)))
    rng.shuffle(category_indexes)
    memberships: dict[int, int] = {}
    for category_index, category in enumerate(CATEGORIES):
        for review_id in pools[category]:
            memberships[review_id] = memberships.get(review_id, 0) | (
                1 << category_index
            )

    review_groups: dict[int, list[int]] = {}
    for review_id, membership in memberships.items():
        review_groups.setdefault(membership, []).append(review_id)
    pattern_groups = list(review_groups.items())
    rng.shuffle(pattern_groups)

    source = 0
    first_pattern_node = 1
    first_category_node = first_pattern_node + len(pattern_groups)
    sink = first_category_node + len(CATEGORIES)
    graph_size = sink + 1
    residual = [[0] * graph_size for _ in range(graph_size)]
    adjacency: list[list[int]] = [[] for _ in range(graph_size)]

    def add_edge(start: int, end: int, capacity: int) -> None:
        residual[start][end] += capacity
        adjacency[start].append(end)
        adjacency[end].append(start)

    pattern_category_capacity: dict[tuple[int, int], int] = {}
    for pattern_index, (membership, review_ids) in enumerate(pattern_groups):
        pattern_node = first_pattern_node + pattern_index
        add_edge(source, pattern_node, len(review_ids))
        for category_index in category_indexes:
            if membership & (1 << category_index):
                capacity = min(len(review_ids), sample_count)
                pattern_category_capacity[(pattern_index, category_index)] = capacity
                add_edge(
                    pattern_node,
                    first_category_node + category_index,
                    capacity,
                )
    for category_index in category_indexes:
        add_edge(first_category_node + category_index, sink, sample_count)

    target_flow = sample_count * len(CATEGORIES)
    total_flow = 0
    while total_flow < target_flow:
        parent = [-1] * graph_size
        parent[source] = source
        queue = deque([source])
        while queue and parent[sink] == -1:
            node = queue.popleft()
            for neighbor in adjacency[node]:
                if parent[neighbor] == -1 and residual[node][neighbor] > 0:
                    parent[neighbor] = node
                    queue.append(neighbor)

        if parent[sink] == -1:
            break
        flow = target_flow - total_flow
        node = sink
        while node != source:
            previous = parent[node]
            flow = min(flow, residual[previous][node])
            node = previous
        node = sink
        while node != source:
            previous = parent[node]
            residual[previous][node] -= flow
            residual[node][previous] += flow
            node = previous
        total_flow += flow

    if total_flow != target_flow:
        raise RuntimeError(
            "선택한 추출량을 category 간 중복 review_id 없이 구성할 수 없습니다."
        )

    selected: dict[str, list[dict[str, Any]]] = {
        category: [] for category in CATEGORIES
    }
    for pattern_index, (membership, review_ids) in enumerate(pattern_groups):
        rng.shuffle(review_ids)
        offset = 0
        for category_index in category_indexes:
            if not membership & (1 << category_index):
                continue
            pattern_node = first_pattern_node + pattern_index
            category_node = first_category_node + category_index
            initial_capacity = pattern_category_capacity[
                (pattern_index, category_index)
            ]
            assigned_count = initial_capacity - residual[pattern_node][category_node]
            category = CATEGORIES[category_index]
            for review_id in review_ids[offset : offset + assigned_count]:
                keywords = sorted(pools[category][review_id])
                selected[category].append(
                    {
                        "review_id": review_id,
                        "reaction_keyword": rng.choice(keywords),
                    }
                )
            offset += assigned_count

    for candidates in selected.values():
        rng.shuffle(candidates)

    return selected, sample_count


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"JSON으로 변환할 수 없는 값입니다: {type(value).__name__}")


def generate_masked_review_samples(
    mask_path: Path = MASKING_DATA_PATH,
    output_path: Path = OUTPUT_PATH,
    sample_count_per_category: int | None = None,
    prompt_for_count: bool = False,
    blacklist_path: Path = BLACKLIST_PATH,
) -> Path:
    """Query tagged reviews, sample an equal quota, and save it as JSON."""
    keyword_categories = load_keyword_categories(mask_path)
    blacklisted_review_ids = load_blacklisted_review_ids(blacklist_path)
    excluded_review_ids = blacklisted_review_ids | MANUAL_EXCLUDED_REVIEW_IDS
    placeholders = ", ".join(["%s"] * len(keyword_categories))
    connection = connect_database()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            cursor.execute(
                TAGGED_REVIEW_IDS_QUERY.format(placeholders=placeholders),
                tuple(keyword_categories),
            )
            candidate_rows: list[dict[str, Any]] = cursor.fetchall()
            candidate_review_ids = {
                row["review_id"]
                for row in candidate_rows
                if row["review_id"] is not None
            }
            excluded_candidate_ids = candidate_review_ids & excluded_review_ids
            pools = build_candidate_pools(
                candidate_rows,
                keyword_categories,
                excluded_review_ids,
            )
            connection.rollback()

            minimum, maximum = calculate_quota_bounds(pools)
            gcd_default = min(
                math.gcd(*(len(pools[category]) for category in CATEGORIES)),
                maximum,
            )
            print("category별 고유 DB 리뷰 후보:")
            for category in CATEGORIES:
                print(f"  {category}: {len(pools[category])}건")
            print(f"blacklist 및 수동 제외 리뷰: {len(excluded_candidate_ids)}건")
            print(f"선택 가능한 category별 추출량: {minimum}~{maximum}건")

            requested_count = sample_count_per_category
            if prompt_for_count:
                requested_count = prompt_sample_count(
                    minimum,
                    maximum,
                    default=(
                        gcd_default
                        if sample_count_per_category is None
                        else sample_count_per_category
                    ),
                )
            elif requested_count is not None:
                print(f"설정된 category별 추출량: {requested_count}건")

            selected, sample_count = select_balanced_candidates(
                pools,
                sample_count_per_category=requested_count,
            )

            selected_ids = sorted(
                {
                    candidate["review_id"]
                    for candidates in selected.values()
                    for candidate in candidates
                }
            )
            detail_placeholders = ", ".join(["%s"] * len(selected_ids))
            cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            cursor.execute(
                REVIEW_DETAILS_QUERY.format(placeholders=detail_placeholders),
                tuple(selected_ids),
            )
            details_by_id = {
                row["review_id"]: row for row in cursor.fetchall()
            }
            missing_ids = set(selected_ids) - set(details_by_id)
            if missing_ids:
                raise RuntimeError(
                    f"선택한 리뷰 상세 정보를 찾을 수 없습니다: {len(missing_ids)}건"
                )

            samples: list[dict[str, Any]] = []
            for category in CATEGORIES:
                for candidate in selected[category]:
                    samples.append(
                        {
                            "category": category,
                            "reaction_keyword": candidate["reaction_keyword"],
                            **details_by_id[candidate["review_id"]],
                        }
                    )

            available_counts = {
                category: len(pools[category])
                for category in CATEGORIES
            }
            connection.rollback()
        finally:
            cursor.close()
    finally:
        connection.close()

    output = {
        "sampling_rule": "gcd" if sample_count == gcd_default else "custom",
        "sample_ratio": "1:1:1:1:1:1",
        "sample_count_per_category": sample_count,
        "available_sample_count_range": {
            "minimum": minimum,
            "maximum": maximum,
        },
        "excluded_review_count": len(excluded_candidate_ids),
        "available_review_count_by_category": available_counts,
        "samples": samples,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_path.parent,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as output_file:
            temporary_path = Path(output_file.name)
            json.dump(
                output,
                output_file,
                ensure_ascii=False,
                indent=2,
                default=_json_default,
            )
            output_file.write("\n")
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    return output_path


def main() -> None:
    output_path = generate_masked_review_samples(
        sample_count_per_category=SAMPLE_COUNT_PER_CATEGORY,
        prompt_for_count=SAMPLE_COUNT_PER_CATEGORY is None,
    )
    print(f"균등 리뷰 샘플 생성 완료: {output_path}")


if __name__ == "__main__":
    main()
