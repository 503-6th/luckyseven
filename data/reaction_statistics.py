"""Export collected reviews grouped by their reaction keywords."""

from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import common_utils
from .database_connection import connect_database


REACTION_REVIEW_QUERY = """
    SELECT
        reaction_types.reaction_name AS reaction_keyword,
        reviews.review_id,
        restaurants.restaurant_id,
        restaurants.place_id,
        restaurants.name AS restaurant_name,
        reviews.reviewer_name,
        reviews.rating,
        reviews.review_date,
        reviews.review_text
    FROM reaction_types
    LEFT JOIN review_reactions
        ON review_reactions.reaction_id = reaction_types.reaction_id
    LEFT JOIN reviews
        ON reviews.review_id = review_reactions.review_id
    LEFT JOIN restaurants
        ON restaurants.restaurant_id = reviews.restaurant_id
    ORDER BY
        reaction_types.reaction_name ASC,
        restaurants.restaurant_id ASC,
        reviews.review_id ASC
"""

STATISTICS_FILE_NAME = "reaction_statistics.json"
REVIEWS_FILE_NAME = "reaction_reviews_by_keyword.json"


def _review_record(row: dict[str, Any]) -> dict[str, Any]:
    review_date = row["review_date"]
    if isinstance(review_date, (date, datetime)):
        review_date = review_date.isoformat()

    rating = row["rating"]
    return {
        "review_id": row["review_id"],
        "restaurant_id": row["restaurant_id"],
        "place_id": row["place_id"],
        "restaurant_name": row["restaurant_name"],
        "reviewer_name": row["reviewer_name"],
        "rating": float(rating) if rating is not None else None,
        "review_date": review_date,
        "review_text": row["review_text"],
    }


def get_reaction_report() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return compact reaction statistics and detailed reviews grouped by keyword."""
    connection = connect_database()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(REACTION_REVIEW_QUERY)
            rows: list[dict[str, Any]] = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()

    statistics_by_keyword: dict[str, dict[str, Any]] = {}
    reviews_by_keyword: dict[str, dict[str, Any]] = {}
    restaurant_ids_by_keyword: dict[str, set[int]] = {}
    rating_totals: dict[str, float] = {}
    rating_counts: dict[str, int] = {}

    for row in rows:
        keyword = row["reaction_keyword"]
        if keyword not in statistics_by_keyword:
            statistics_by_keyword[keyword] = {
                "reaction_keyword": keyword,
                "review_count": 0,
                "restaurant_count": 0,
                "average_rating": None,
            }
            reviews_by_keyword[keyword] = {
                "reaction_keyword": keyword,
                "review_count": 0,
                "reviews": [],
            }
            restaurant_ids_by_keyword[keyword] = set()
            rating_totals[keyword] = 0.0
            rating_counts[keyword] = 0

        if row["review_id"] is None:
            continue

        statistic = statistics_by_keyword[keyword]
        review = _review_record(row)
        reviews_by_keyword[keyword]["reviews"].append(review)
        statistic["review_count"] += 1
        reviews_by_keyword[keyword]["review_count"] += 1
        restaurant_ids_by_keyword[keyword].add(row["restaurant_id"])
        if review["rating"] is not None:
            rating_totals[keyword] += review["rating"]
            rating_counts[keyword] += 1

    for keyword, statistic in statistics_by_keyword.items():
        statistic["restaurant_count"] = len(restaurant_ids_by_keyword[keyword])
        if rating_counts[keyword]:
            statistic["average_rating"] = round(
                rating_totals[keyword] / rating_counts[keyword],
                2,
            )

    return (
        sorted(
            statistics_by_keyword.values(),
            key=lambda statistic: statistic["reaction_keyword"],
        ),
        sorted(
            reviews_by_keyword.values(),
            key=lambda statistic: statistic["reaction_keyword"],
        ),
    )


def write_reaction_statistics_json() -> tuple[Path, Path]:
    """Overwrite compact statistics and detailed reaction-review JSON files."""
    statistics, reviews = get_reaction_report()
    statistics_path = common_utils.save_json(
        statistics,
        common_utils.DATA_DIR,
        STATISTICS_FILE_NAME,
        append=False,
    )
    reviews_path = common_utils.save_json(
        reviews,
        common_utils.DATA_DIR,
        REVIEWS_FILE_NAME,
        append=False,
    )
    return statistics_path, reviews_path
