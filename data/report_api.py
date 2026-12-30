"""Serve the restaurant report and its read-only MySQL API with Flask.
Flask로 업체 리포트와 읽기 전용 MySQL API를 제공합니다.
"""

import json
import logging
from datetime import date, datetime
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path
from typing import Any

from flask import Flask, Response, redirect, send_from_directory
import mysql.connector

from .database_connection import connect_database


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BOARD_ROOT = PROJECT_ROOT / "data" / "boards" / "board_fin"
REPORT_API_PATH = "/api/report/restaurants"
SERVER_HOST = "0.0.0.0"
SERVER_PORT = 8000
app = Flask(__name__, static_folder=None)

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


@app.get("/")
def index() -> Response:
    """Redirect the root URL to the report board."""
    return redirect("/board_fin.html")


@app.get(REPORT_API_PATH)
def report_restaurants() -> Response:
    """Return report data without exposing database connection details."""
    try:
        restaurants = fetch_report_restaurants()
    except (mysql.connector.Error, ValueError, RuntimeError):
        logging.exception("리포트 DB 데이터 조회에 실패했습니다.")
        return _send_json(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            {"error": "DB 데이터 조회에 실패했습니다."},
        )

    return _send_json(HTTPStatus.OK, {"restaurants": restaurants})


@app.get("/<path:filename>")
def report_file(filename: str) -> Response:
    """Serve files only from the report board directory."""
    return send_from_directory(str(BOARD_ROOT), filename)


def _send_json(
    status: HTTPStatus, payload: dict[str, Any]
) -> Response:
    response = Response(
        json.dumps(payload, ensure_ascii=False, default=_json_default),
        status=status,
        content_type="application/json; charset=utf-8",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def main() -> None:
    """Run the report website on all network interfaces."""
    logging.basicConfig(level=logging.INFO)
    logging.info(
        "리포트 서버 시작: http://<이 컴퓨터의 LAN IP>:%s/",
        SERVER_PORT,
    )
    app.run(
        host=SERVER_HOST,
        port=SERVER_PORT,
        threaded=True,
        debug=False,
        use_reloader=False,
    )


if __name__ == "__main__":
    main()
