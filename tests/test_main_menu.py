import unittest
from unittest.mock import call, patch

import main


class MainMenuTests(unittest.TestCase):
    def test_statistics_menu_routes_to_each_feature(self) -> None:
        with (
            patch("builtins.input", side_effect=["1", "2", "3", "4"]),
            patch.object(main, "show_summary_statistics") as show_summary,
            patch.object(main, "create_reaction_statistics_file") as reaction_report,
            patch.object(main, "create_masked_review_sample_file") as sample_reviews,
        ):
            main.run_statistics_menu()

        show_summary.assert_called_once_with()
        reaction_report.assert_called_once_with()
        sample_reviews.assert_called_once_with()

    def test_main_menu_routes_statistics_and_exits_with_new_menu_number(self) -> None:
        with (
            patch("builtins.input", side_effect=["3", "4"]),
            patch.object(main, "run_statistics_menu") as statistics_menu,
        ):
            main.run_menu()

        statistics_menu.assert_called_once_with()

    def test_collection_refresh_menu_resets_statuses(self) -> None:
        with (
            patch("builtins.input", side_effect=["5", "6"]),
            patch.object(main, "get_all_place_ids", return_value=["place-1", "place-2"]),
            patch.object(main, "set_collection_status") as set_status,
            patch.object(main.scraper, "main") as run_scraper,
        ):
            main.run_collection_menu()

        self.assertEqual(
            set_status.call_args_list,
            [
                call("place-1", "pending"),
                call("place-2", "pending"),
            ],
        )
        run_scraper.assert_called_once_with(confirm_each_store=False)


if __name__ == "__main__":
    unittest.main()
