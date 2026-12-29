import unittest

from data.database_writer import _clean_category, _upsert_restaurant


class FakeCursor:
    def __init__(self, existing: dict[str, object] | None) -> None:
        self.existing = existing
        self.queries: list[tuple[str, tuple[object, ...]]] = []

    def execute(self, query: str, params: tuple[object, ...]) -> None:
        self.queries.append((query, params))

    def fetchone(self) -> dict[str, object] | None:
        return self.existing


class RestaurantCategoryTests(unittest.TestCase):
    def test_working_time_text_is_not_accepted_as_a_category(self) -> None:
        self.assertIsNone(_clean_category("영업 중 월 09:00 - 22:00 접기"))

    def test_upsert_clears_a_stored_working_time_category(self) -> None:
        cursor = FakeCursor(
            {
                "restaurant_id": 7,
                "category": "영업 중 월 09:00 - 22:00 접기",
            }
        )

        restaurant_id = _upsert_restaurant(
            cursor,
            {
                "place_id": "12345",
                "name": "테스트 식당",
                "category": "NoneData",
                "working_time": "매일 09:00 - 21:00",
            },
        )

        update_params = cursor.queries[-1][1]
        self.assertEqual(restaurant_id, 7)
        self.assertEqual(update_params[1], None)
        self.assertEqual(update_params[2], None)
        self.assertEqual(update_params[3], "매일 09:00 - 21:00")

    def test_upsert_preserves_an_existing_valid_category_when_missing(self) -> None:
        cursor = FakeCursor({"restaurant_id": 7, "category": "라멘"})

        _upsert_restaurant(
            cursor,
            {
                "place_id": "12345",
                "name": "테스트 식당",
                "category": "NoneData",
                "working_time": "매일 09:00 - 21:00",
            },
        )

        update_params = cursor.queries[-1][1]
        self.assertIsNone(update_params[1])
        self.assertEqual(update_params[2], "라멘")


if __name__ == "__main__":
    unittest.main()
