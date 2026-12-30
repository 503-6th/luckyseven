"""전주맛AI · restaurant_db 12개 테이블 연동 Flask 웹 서비스."""

from flask import Flask, jsonify, render_template, request

import repository
from config import APP_HOST, APP_PORT, DB_CONFIG, FLASK_DEBUG
from db import check_connection, to_jsonable
from db_schema import schema_registry

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False


@app.errorhandler(500)
def handle_500(exc):
    return jsonify({"error": "서버 내부 오류가 발생했습니다.", "detail": str(exc)}), 500


@app.route("/")
@app.route("/board_fin.html")
def index():
    return render_template("index.html")


@app.route("/api/health")
def api_health():
    ok, err = check_connection()
    return (
        jsonify(
            {
                "ok": ok,
                "database": DB_CONFIG["database"],
                "error": err,
                "schema_loaded": schema_registry._loaded,
            }
        ),
        200 if ok else 503,
    )


@app.route("/api/meta")
def api_meta():
    try:
        return jsonify(to_jsonable(repository.get_meta()))
    except Exception as exc:
        return jsonify({"error": f"메타데이터 조회 실패: {exc}"}), 500


@app.route("/api/restaurants")
def api_restaurants():
    party = request.args.get("party", "").strip()
    tier_mode = request.args.get("tier_mode", "all_assigned").strip()
    category = request.args.get("category", "").strip()
    keyword = request.args.get("keyword", "").strip()
    sort = request.args.get("sort", "score").strip()
    try:
        page = int(request.args.get("page", 1))
        page_size = int(request.args.get("page_size", 20))
    except ValueError:
        return jsonify({"error": "page와 page_size는 정수여야 합니다."}), 400

    try:
        data = repository.list_restaurants(
            party=party,
            tier_mode=tier_mode,
            category=category,
            keyword=keyword,
            sort=sort,
            page=page,
            page_size=page_size,
        )
        return jsonify(to_jsonable(data))
    except Exception as exc:
        return jsonify({"error": f"매장 목록 조회 실패: {exc}"}), 500


@app.route("/api/restaurants/<path:identifier>")
def api_restaurant_detail(identifier: str):
    try:
        detail = repository.get_restaurant_detail(identifier)
        if not detail:
            return jsonify({"error": "해당 매장을 찾을 수 없습니다."}), 404
        return jsonify(to_jsonable(detail))
    except Exception as exc:
        return jsonify({"error": f"매장 상세 조회 실패: {exc}"}), 500


@app.route("/api/restaurants/<path:identifier>/reviews")
def api_restaurant_reviews(identifier: str):
    aspect = request.args.get("aspect", "").strip()
    label = request.args.get("label", "").strip()
    keyword = request.args.get("keyword", "").strip()
    sort = request.args.get("sort", "latest").strip()
    try:
        page = int(request.args.get("page", 1))
        page_size = int(request.args.get("page_size", 15))
    except ValueError:
        return jsonify({"error": "page와 page_size는 정수여야 합니다."}), 400

    try:
        data = repository.get_restaurant_reviews(
            identifier=identifier,
            aspect=aspect,
            label=label,
            keyword=keyword,
            sort=sort,
            page=page,
            page_size=page_size,
        )
        if not data:
            return jsonify({"error": "해당 매장을 찾을 수 없습니다."}), 404
        return jsonify(to_jsonable(data))
    except Exception as exc:
        return jsonify({"error": f"리뷰 조회 실패: {exc}"}), 500


@app.route("/api/rankings")
def api_rankings():
    tag = request.args.get("tag", "맛").strip()
    tier = request.args.get("tier", "전체").strip()
    category = request.args.get("category", "").strip()
    try:
        page = int(request.args.get("page", 1))
        page_size = int(request.args.get("page_size", 30))
    except ValueError:
        return jsonify({"error": "page와 page_size는 정수여야 합니다."}), 400

    try:
        data = repository.get_rankings(
            tag=tag,
            tier=tier,
            category=category,
            page=page,
            page_size=page_size,
        )
        return jsonify(to_jsonable(data))
    except Exception as exc:
        return jsonify({"error": f"랭킹 조회 실패: {exc}"}), 500


@app.route("/api/status")
def api_status():
    try:
        return jsonify(to_jsonable(repository.get_system_status()))
    except Exception as exc:
        return jsonify({"error": f"시스템 상태 조회 실패: {exc}"}), 500


if __name__ == "__main__":
    print(f"[전주맛AI] http://{APP_HOST}:{APP_PORT} (DB: {DB_CONFIG['database']})")
    app.run(host=APP_HOST, port=APP_PORT, debug=FLASK_DEBUG)
