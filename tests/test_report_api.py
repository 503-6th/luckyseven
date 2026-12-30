import json
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from data.report_api import (
    REPORT_API_PATH,
    REPORT_RESTAURANTS_QUERY,
    SERVER_HOST,
    SERVER_PORT,
    app,
    fetch_report_restaurants,
    main,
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
            raise AssertionError("Report query requires dictionary rows.")
        return self.fake_cursor

    def close(self) -> None:
        self.closed = True


class ReportApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app.test_client()

    def test_fetch_uses_schema_query_and_closes_database_resources(self) -> None:
        rows = [{"restaurant_id": 7, "name": "예시 식당"}]
        cursor = FakeCursor(rows)
        connection = FakeConnection(cursor)

        with patch("data.report_api.connect_database", return_value=connection):
            result = fetch_report_restaurants()

        self.assertEqual(result, rows)
        self.assertIn("analysis_results AS ar", cursor.query)
        self.assertIn("reviews AS rv", cursor.query)
        self.assertEqual(cursor.query, REPORT_RESTAURANTS_QUERY)
        self.assertTrue(cursor.closed)
        self.assertTrue(connection.closed)

    def test_api_returns_database_rows_as_json(self) -> None:
        rows = [
            {
                "restaurant_id": 7,
                "name": "예시 식당",
                "average_rating": Decimal("4.5"),
                "collected_at": date(2026, 12, 30),
            }
        ]

        with patch("data.report_api.fetch_report_restaurants", return_value=rows):
            response = self.client.get(REPORT_API_PATH)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            json.loads(response.get_data(as_text=True)),
            {
                "restaurants": [
                    {
                        "restaurant_id": 7,
                        "name": "예시 식당",
                        "average_rating": 4.5,
                        "collected_at": "2026-12-30",
                    }
                ]
            },
        )
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_api_reports_database_failure(self) -> None:
        with patch(
            "data.report_api.fetch_report_restaurants",
            side_effect=RuntimeError("DB unavailable"),
        ):
            with self.assertLogs(level="ERROR"):
                response = self.client.get(REPORT_API_PATH)

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            response.get_json(),
            {"error": "DB 데이터 조회에 실패했습니다."},
        )

    def test_server_does_not_serve_project_env_file(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 302)
        board_response = self.client.get("/board_fin.html")
        self.assertEqual(board_response.status_code, 200)
        board_response.close()
        self.assertEqual(self.client.get("/.env").status_code, 404)

    def test_server_binds_to_all_network_interfaces(self) -> None:
        with patch("data.report_api.app.run") as run:
            main()

        run.assert_called_once_with(
            host=SERVER_HOST,
            port=SERVER_PORT,
            threaded=True,
            debug=False,
            use_reloader=False,
        )
        self.assertEqual(SERVER_HOST, "0.0.0.0")


if __name__ == "__main__":
    unittest.main()
