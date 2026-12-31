import sys
import unittest
from pathlib import Path
from unittest.mock import patch


WEB_ROOT = Path(__file__).resolve().parents[1] / "jeonju_mat_ai_web"
sys.path.insert(0, str(WEB_ROOT))

from jeonju_mat_ai_web import app as web_app
from jeonju_mat_ai_web import db_schema, repository


class WebRepositoryTests(unittest.TestCase):
    def test_homepage_serves_the_final_web_board(self) -> None:
        response = web_app.app.test_client().get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"/static/js/app.js", response.data)
        self.assertIn(b"/static/css/style.css", response.data)

    def test_schema_registry_maps_columns_from_current_database(self) -> None:
        rows = [
            {"table_name": table, "column_name": column}
            for table, columns in {
                "restaurants": ["phone", "working_time", "price_range"],
                "restaurant_information": ["restaurant_id", "information_text"],
                "menus": ["menu_name", "menu_content"],
                "reviews": ["reviewer_name"],
                "reaction_summary": [
                    "review_reaction_count",
                    "naver_reaction_count",
                ],
            }.items()
            for column in columns
        ]

        with patch.object(db_schema, "fetch_all", return_value=rows):
            registry = db_schema.SchemaRegistry()
            registry.ensure_loaded()

        self.assertEqual(registry.col("restaurants", "phone"), "phone")
        self.assertEqual(
            registry.col("restaurant_information", "information_text"),
            "information_text",
        )
        self.assertEqual(registry.col("menus", "description"), "menu_content")
        self.assertEqual(registry.col("reviews", "user"), "reviewer_name")
        self.assertEqual(
            registry.col("reaction_summary", "review_count"),
            "review_reaction_count",
        )
        self.assertEqual(
            registry.col("reaction_summary", "naver_count"),
            "naver_reaction_count",
        )

    def test_information_text_returns_every_stored_detail(self) -> None:
        columns = {
            ("restaurant_information", "restaurant_id"): "restaurant_id",
            ("restaurant_information", "place_id"): None,
            ("restaurant_information", "information_text"): "information_text",
        }
        rows = [
            {"information_text": "주차 주차가능"},
            {"information_text": "편의시설 및 서비스 포장"},
        ]

        with (
            patch.object(repository.schema_registry, "has_table", return_value=True),
            patch.object(
                repository.schema_registry,
                "col",
                side_effect=lambda table, name: columns.get((table, name)),
            ),
            patch.object(repository, "fetch_all", return_value=rows) as fetch_all,
        ):
            result = repository._fetch_store_information(55, "place-55")

        self.assertEqual(
            result["_information_items"],
            ["주차 주차가능", "편의시설 및 서비스 포장"],
        )
        self.assertNotIn("LIMIT 1", fetch_all.call_args.args[0])

    def test_reaction_summary_combines_both_database_counts(self) -> None:
        columns = {
            ("reaction_summary", "review_count"): "review_reaction_count",
            ("reaction_summary", "naver_count"): "naver_reaction_count",
            ("reaction_summary", "count"): None,
        }

        with patch.object(
            repository.schema_registry,
            "col",
            side_effect=lambda table, name: columns.get((table, name)),
        ):
            expression = repository._reaction_count_sql()

        self.assertEqual(
            expression,
            "(COALESCE(rs.`review_reaction_count`, 0) + "
            "COALESCE(rs.`naver_reaction_count`, 0))",
        )

    def test_detail_reactions_expose_both_source_counts(self) -> None:
        columns = {
            ("reaction_summary", "restaurant_id"): "restaurant_id",
            ("reaction_summary", "place_id"): None,
            ("reaction_summary", "type_id"): "reaction_id",
            ("reaction_summary", "label"): None,
            ("reaction_summary", "count"): None,
            ("reaction_summary", "review_count"): "review_reaction_count",
            ("reaction_summary", "naver_count"): "naver_reaction_count",
            ("reaction_summary", "ratio"): None,
            ("reaction_types", "type_id"): "reaction_id",
            ("reaction_types", "label"): "reaction_name",
            ("reaction_types", "category"): None,
        }
        table_exists = {
            "reaction_summary": True,
            "reaction_types": True,
            "review_reactions": False,
            "reviews": False,
        }
        rows = [
            {
                "label": "음식이 맛있어요",
                "count": 103,
                "review_count": 3,
                "naver_count": 100,
                "category": None,
                "ratio": None,
            }
        ]

        with (
            patch.object(
                repository.schema_registry,
                "has_table",
                side_effect=lambda name: table_exists.get(name, False),
            ),
            patch.object(
                repository.schema_registry,
                "col",
                side_effect=lambda table, name: columns.get((table, name)),
            ),
            patch.object(repository, "fetch_all", return_value=rows) as fetch_all,
        ):
            result = repository._fetch_store_reactions(55, "place-55")

        self.assertEqual(
            result[0],
            {
                "label": "음식이 맛있어요",
                "count": 103,
                "review_count": 3,
                "naver_count": 100,
                "category": None,
                "ratio": None,
            },
        )
        self.assertIn("review_reaction_count", fetch_all.call_args.args[0])
        self.assertIn("naver_reaction_count", fetch_all.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
