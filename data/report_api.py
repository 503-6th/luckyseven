"""Serve the restaurant report and its read-only MySQL API."""

import json
import logging
from datetime import date, datetime
from decimal import Decimal
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import mysql.connector

from .database_connection import connect_database


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BOARD_ROOT = PROJECT_ROOT / "data" / "boards" / "board_fin"
REPORT_API_PATH = "/api/report/restaurants"
SERVER_HOST = "127.0.0.1"
SERVER_PORT = 8000

REPORT_RESTAURANTS_QUERY = """
    SELECT
        r.restaurant_id,
        r.name,
        r.category,
        r.price_range,
        r.address,
        ar.solo_score,
        ar.two_person_score,
        ar.multi_person_score,
        ar.price_score,
        ar.service_score,
        COUNT(DISTINCT rv.review_id) AS review_count,
        AVG(rv.rating) AS average_rating,
        GROUP_CONCAT(
            DISTINCT m.menu_name
            ORDER BY m.menu_id
            SEPARATOR ', '
        ) AS menu_names
    FROM restaurants AS r
    LEFT JOIN analysis_results AS ar
        ON ar.restaurant_id = r.restaurant_id
    LEFT JOIN reviews AS rv
        ON rv.restaurant_id = r.restaurant_id
    LEFT JOIN menus AS m
        ON m.restaurant_id = r.restaurant_id
    GROUP BY
        r.restaurant_id,
        r.name,
        r.category,
        r.price_range,
        r.address,
        ar.solo_score,
        ar.two_person_score,
        ar.multi_person_score,
        ar.price_score,
        ar.service_score
"""


def fetch_report_restaurants() -> list[dict[str, Any]]:
    """Fetch report fields from the database configured in the project .env."""
    connection = connect_database()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(REPORT_RESTAURANTS_QUERY)
            return cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Unsupported JSON value: {type(value).__name__}")


class ReportRequestHandler(SimpleHTTPRequestHandler):
    """Serve only the report files and the report data API."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(BOARD_ROOT), **kwargs)

    def do_GET(self) -> None:
        request_path = urlsplit(self.path).path
        if request_path == REPORT_API_PATH:
            self._serve_report_data()
            return
        if request_path == "/":
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/board_fin.html")
            self.end_headers()
            return
        super().do_GET()

    def _serve_report_data(self) -> None:
        try:
            restaurants = fetch_report_restaurants()
        except (mysql.connector.Error, ValueError, RuntimeError):
            logging.exception("리포트 DB 데이터 조회에 실패했습니다.")
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "DB 데이터 조회에 실패했습니다."},
            )
            return

        self._send_json(HTTPStatus.OK, {"restaurants": restaurants})

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = json.dumps(
            payload,
            ensure_ascii=False,
            default=_json_default,
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    """Run the local report website and database API."""
    logging.basicConfig(level=logging.INFO)
    with ThreadingHTTPServer((SERVER_HOST, SERVER_PORT), ReportRequestHandler) as server:
        logging.info("리포트 서버 시작: http://%s:%s/", SERVER_HOST, SERVER_PORT)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            logging.info("리포트 서버를 종료합니다.")


if __name__ == "__main__":
    main()
