import unittest
from unittest.mock import patch

from data.scraper import NONE_DATA, get_homes


class FakeElement:
    def __init__(self) -> None:
        self.clicked = False

    def click(self) -> None:
        self.clicked = True


class FakeDriver:
    def __init__(self) -> None:
        self.url = ""
        self.time_toggle = FakeElement()

    def get(self, url: str) -> None:
        self.url = url

    def find_element(self, *_args: object) -> FakeElement:
        del _args
        return self.time_toggle


class GetHomesTests(unittest.TestCase):
    def collect_home(self, category: str) -> tuple[dict[str, str], FakeDriver]:
        driver = FakeDriver()
        values = {
            "name": "테스트 식당",
            "category": category,
            "address": "전주시",
            "phone": "000-0000",
            "working_time": "매일 09:00 - 21:00",
        }

        def read_text(
            _driver: FakeDriver,
            _section: str,
            key: str,
            timeout: int = 3,
        ) -> str:
            del _driver, _section, timeout
            return values[key]

        with (
            patch("data.scraper._element_text", side_effect=read_text),
            patch("data.scraper.sm.get", return_value="time-toggle"),
            patch("data.scraper._sleep_for"),
            patch("data.scraper._sleep_randomly"),
        ):
            home = get_homes(driver, "12345")

        return home, driver

    def test_discards_working_time_text_returned_as_category(self) -> None:
        home, driver = self.collect_home(
            "영업 중매장 22:00에 영업 종료 월 09:00 - 22:00 접기"
        )

        self.assertEqual(home["category"], NONE_DATA)
        self.assertEqual(home["working_time"], "매일 09:00 - 21:00")
        self.assertTrue(driver.time_toggle.clicked)

    def test_keeps_a_regular_category(self) -> None:
        home, _ = self.collect_home("한식")

        self.assertEqual(home["category"], "한식")
        self.assertEqual(home["working_time"], "매일 09:00 - 21:00")


if __name__ == "__main__":
    unittest.main()
