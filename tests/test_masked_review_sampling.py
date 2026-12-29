import json
import random
import tempfile
import unittest
from pathlib import Path

from aiservice.sample_masked_reviews import (
    CATEGORIES,
    build_candidate_pools,
    calculate_quota_bounds,
    load_blacklisted_review_ids,
    select_balanced_candidates,
)


class MaskedReviewSamplingTests(unittest.TestCase):
    def test_gcd_sample_is_balanced_and_has_unique_review_ids(self) -> None:
        pools = {
            CATEGORIES[0]: {
                100: {"맛 키워드 A"},
                101: {"맛 키워드 B"},
            },
            CATEGORIES[1]: {
                100: {"가성비 키워드 A"},
                201: {"가성비 키워드 B"},
            },
            CATEGORIES[2]: {
                review_id: {f"위생 키워드 {review_id}"}
                for review_id in range(300, 303)
            },
            CATEGORIES[3]: {
                review_id: {f"서비스 키워드 {review_id}"}
                for review_id in range(400, 404)
            },
            CATEGORIES[4]: {
                review_id: {f"인원 키워드 {review_id}"}
                for review_id in range(500, 505)
            },
            CATEGORIES[5]: {
                review_id: {f"분위기 키워드 {review_id}"}
                for review_id in range(600, 606)
            },
        }

        self.assertEqual(calculate_quota_bounds(pools), (1, 1))
        selected, sample_count = select_balanced_candidates(
            pools,
            rng=random.Random(42),
        )

        self.assertEqual(sample_count, 1)
        self.assertTrue(all(len(selected[category]) == 1 for category in CATEGORIES))
        selected_ids = [
            candidate["review_id"]
            for category in CATEGORIES
            for candidate in selected[category]
        ]
        self.assertEqual(len(selected_ids), len(set(selected_ids)))

    def test_configured_quota_is_used_when_within_feasible_bounds(self) -> None:
        pools = {
            category: {
                review_id: {f"{category} keyword {review_id}"}
                for review_id in range(index * 10, index * 10 + 3)
            }
            for index, category in enumerate(CATEGORIES)
        }

        selected, sample_count = select_balanced_candidates(
            pools,
            rng=random.Random(42),
            sample_count_per_category=2,
        )

        self.assertEqual(sample_count, 2)
        self.assertTrue(all(len(selected[category]) == 2 for category in CATEGORIES))
        selected_ids = [
            candidate["review_id"]
            for category in CATEGORIES
            for candidate in selected[category]
        ]
        self.assertEqual(len(selected_ids), len(set(selected_ids)))

    def test_maximum_quota_handles_reviews_shared_across_categories(self) -> None:
        pools = {
            category: {
                1: {f"{category} common keyword"},
                2: {f"{category} second common keyword"},
                index * 10 + 3: {f"{category} private keyword A"},
                index * 10 + 4: {f"{category} private keyword B"},
            }
            for index, category in enumerate(CATEGORIES)
        }

        self.assertEqual(calculate_quota_bounds(pools), (1, 2))
        selected, sample_count = select_balanced_candidates(
            pools,
            rng=random.Random(42),
            sample_count_per_category=2,
        )

        self.assertEqual(sample_count, 2)
        selected_ids = [
            candidate["review_id"]
            for category in CATEGORIES
            for candidate in selected[category]
        ]
        self.assertEqual(len(selected_ids), 12)
        self.assertEqual(len(selected_ids), len(set(selected_ids)))

    def test_configured_quota_outside_feasible_bounds_is_rejected(self) -> None:
        pools = {
            category: {
                review_id: {f"{category} keyword {review_id}"}
                for review_id in range(index * 10, index * 10 + 2)
            }
            for index, category in enumerate(CATEGORIES)
        }

        with self.assertRaisesRegex(ValueError, "1부터 2 사이"):
            select_balanced_candidates(
                pools,
                sample_count_per_category=3,
            )

    def test_candidate_pool_deduplicates_reviews_but_keeps_matching_keywords(self) -> None:
        keyword_categories = {
            "맛 키워드 A": CATEGORIES[0],
            "맛 키워드 B": CATEGORIES[0],
        }
        rows = [
            {"reaction_keyword": "맛 키워드 A", "review_id": 17},
            {"reaction_keyword": "맛 키워드 B", "review_id": 17},
        ]

        pools = build_candidate_pools(rows, keyword_categories)

        self.assertEqual(len(pools[CATEGORIES[0]]), 1)
        self.assertEqual(
            pools[CATEGORIES[0]][17],
            {"맛 키워드 A", "맛 키워드 B"},
        )

    def test_blacklist_review_ids_are_loaded_from_samples_layout(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            blacklist_path = Path(temp_dir) / "blacklist.json"
            blacklist_path.write_text(
                json.dumps(
                    {
                        "sampling_rule": "blacklist",
                        "samples": [
                            {"category": CATEGORIES[0], "review_id": 17},
                            {"category": CATEGORIES[1], "review_id": 17},
                            {"category": CATEGORIES[2], "review_id": 18},
                        ],
                    }
                ),
                encoding="utf-8",
            )

            blacklisted_ids = load_blacklisted_review_ids(blacklist_path)

        self.assertEqual(blacklisted_ids, {17, 18})

    def test_blacklist_excludes_ids_from_every_category(self) -> None:
        keyword_categories = {
            "맛 키워드": CATEGORIES[0],
            "가성비 키워드": CATEGORIES[1],
        }
        rows = [
            {"reaction_keyword": "맛 키워드", "review_id": 17},
            {"reaction_keyword": "가성비 키워드", "review_id": 17},
            {"reaction_keyword": "맛 키워드", "review_id": 18},
        ]

        pools = build_candidate_pools(
            rows,
            keyword_categories,
            excluded_review_ids={17},
        )

        self.assertEqual(pools[CATEGORIES[0]], {18: {"맛 키워드"}})
        self.assertEqual(pools[CATEGORIES[1]], {})

    def test_empty_category_pool_fails_instead_of_returning_unbalanced_data(self) -> None:
        pools = {category: {} for category in CATEGORIES}
        pools[CATEGORIES[0]][1] = {"맛 키워드"}

        with self.assertRaisesRegex(RuntimeError, "실제 DB 태그 리뷰가 없는"):
            select_balanced_candidates(pools, rng=random.Random(42))


if __name__ == "__main__":
    unittest.main()
