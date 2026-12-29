import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from data.reaction_statistics import (
    REACTION_REVIEW_QUERY,
    REVIEWS_FILE_NAME,
    STATISTICS_FILE_NAME,
    get_reaction_report,
    write_reaction_statistics_json,
)


class FakeCursor:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows
        self.query = ""
        self.closed = False

    def execute(self, query: str) -> None:
        self.query = query

    def fetchall(self) -> list[dict[str, object]]:
        return self.rows

    def close(self) -> None:
        self.closed = True


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self.fake_cursor = cursor
        self.closed = False

    def cursor(self, dictionary: bool = False) -> FakeCursor:
        if not dictionary:
            raise AssertionError("Reaction statistics require dictionary rows.")
        return self.fake_cursor

    def close(self) -> None:
        self.closed = True


class ReactionStatisticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = [
            {
                "reaction_keyword": "친절해요",
                "review_id": 12,
                "restaurant_id": 4,
                "place_id": "place-4",
                "restaurant_name": "식당 B",
                "reviewer_name": "작성자",
                "rating": 4.5,
                "review_date": date(2026, 1, 2),
                "review_text": "직원이 친절해요.",
            },
            {
                "reaction_keyword": "맛있어요",
                "review_id": 10,
                "restaurant_id": 4,
                "place_id": "place-4",
                "restaurant_name": "식당 B",
                "reviewer_name": "작성자",
                "rating": 5.0,
                "review_date": date(2026, 1, 1),
                "review_text": "맛있어요.",
            },
            {
                "reaction_keyword": "맛있어요",
                "review_id": 11,
                "restaurant_id": 5,
                "place_id": "place-5",
                "restaurant_name": "식당 A",
                "reviewer_name": None,
                "rating": None,
                "review_date": None,
                "review_text": "또 방문할게요.",
            },
            {
                "reaction_keyword": "주차하기 편해요",
                "review_id": None,
                "restaurant_id": None,
                "place_id": None,
                "restaurant_name": None,
                "reviewer_name": None,
                "rating": None,
                "review_date": None,
                "review_text": None,
            },
        ]

    def test_statistics_and_reviews_are_grouped_and_sorted_by_keyword(self) -> None:
        cursor = FakeCursor(self.rows)
        connection = FakeConnection(cursor)

        with patch(
            "data.reaction_statistics.connect_database",
            return_value=connection,
        ):
            statistics, reviews = get_reaction_report()

        self.assertEqual(cursor.query, REACTION_REVIEW_QUERY)
        self.assertTrue(cursor.closed)
        self.assertTrue(connection.closed)
        self.assertEqual(
            [item["reaction_keyword"] for item in statistics],
            ["맛있어요", "주차하기 편해요", "친절해요"],
        )
        self.assertEqual(
            [item["reaction_keyword"] for item in reviews],
            ["맛있어요", "주차하기 편해요", "친절해요"],
        )
        self.assertEqual(statistics[0]["review_count"], 2)
        self.assertEqual(statistics[0]["restaurant_count"], 2)
        self.assertEqual(statistics[0]["average_rating"], 5.0)
        self.assertEqual(reviews[0]["reviews"][0]["rating"], 5.0)
        self.assertEqual(
            reviews[0]["reviews"][0]["review_date"],
            "2026-01-01",
        )
        self.assertEqual(statistics[1]["review_count"], 0)
        self.assertIsNone(statistics[1]["average_rating"])

    def test_both_json_files_are_written_to_the_scraper_data_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            expected_statistics = [{"reaction_keyword": "가성비 좋아요", "review_count": 2}]
            expected_reviews = [{"reaction_keyword": "가성비 좋아요", "reviews": []}]
            with (
                patch("data.reaction_statistics.common_utils.DATA_DIR", output_dir),
                patch(
                    "data.reaction_statistics.get_reaction_report",
                    return_value=(expected_statistics, expected_reviews),
                ),
            ):
                statistics_path, reviews_path = write_reaction_statistics_json()

            self.assertEqual(statistics_path, output_dir / STATISTICS_FILE_NAME)
            self.assertEqual(reviews_path, output_dir / REVIEWS_FILE_NAME)
            with statistics_path.open(encoding="utf-8") as output_file:
                self.assertEqual(json.load(output_file), expected_statistics)
            with reviews_path.open(encoding="utf-8") as output_file:
                self.assertEqual(json.load(output_file), expected_reviews)


if __name__ == "__main__":
    unittest.main()
