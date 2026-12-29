import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

from data.report_api import (
    REPORT_API_PATH,
    REPORT_RESTAURANTS_QUERY,
    ReportRequestHandler,
    fetch_report_restaurants,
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
        rows = [{"restaurant_id": 7, "name": "예시 식당"}]
        server = ThreadingHTTPServer(("127.0.0.1", 0), ReportRequestHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch("data.report_api.fetch_report_restaurants", return_value=rows):
                with urlopen(
                    f"http://127.0.0.1:{server.server_port}{REPORT_API_PATH}"
                ) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(
                        json.loads(response.read()),
                        {"restaurants": rows},
                    )
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_server_does_not_serve_project_env_file(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), ReportRequestHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with self.assertRaises(HTTPError) as error:
                urlopen(f"http://127.0.0.1:{server.server_port}/.env")
            self.assertEqual(error.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
