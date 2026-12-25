from __future__ import annotations

import datetime as dt
import json
import unittest
from dataclasses import replace
from pathlib import Path

from menu_contract import ContractError, CATEGORIES, validate_document
from parsers import MiaMariasParser, ParserContext, SourceDocument
from registry import add_restaurant, active_restaurants, remove_restaurant, set_enabled, validate_registry
from update_menus import apply_configured_closures, previous_verified_data, unavailable_record


ROOT = Path(__file__).parent
FIXTURES = ROOT / "fixtures"
PERIOD = {
    "iso_year": 2026,
    "iso_week": 52,
    "starts_on": "2026-12-21",
    "ends_on": "2026-12-27",
}


def source_fixture(name: str) -> SourceDocument:
    raw = (FIXTURES / name).read_bytes()
    return SourceDocument(
        url="https://example.test/miamarias-lunch",
        raw_bytes=raw,
        retrieved_at="2026-12-25T08:00:00+01:00",
        content_type="text/html",
        http_status=200,
    )


def parse_fixture(name: str, period: dict = PERIOD) -> dict:
    return MiaMariasParser().parse(
        source_fixture(name),
        ParserContext(period, "miamarias", "https://miamarias.nu/lunch/"),
    )


def document_with(*restaurants: dict) -> dict:
    return {
        "schema_version": 2,
        "generated_at": "2026-12-25T08:00:00+01:00",
        "timezone": "Europe/Stockholm",
        "current_period": PERIOD,
        "category_order": list(CATEGORIES),
        "restaurants": list(restaurants),
    }


class ContractTests(unittest.TestCase):
    def test_iso_year_and_week_validation(self) -> None:
        restaurant = parse_fixture("miamarias_tabbed.html")
        validate_document(document_with(restaurant))
        restaurant["current"]["freshness"]["iso_year"] = 2025
        with self.assertRaises(ContractError):
            validate_document(document_with(restaurant))

    def test_previous_week_menu_is_not_verified(self) -> None:
        restaurant = parse_fixture("miamarias_previous_week.html")
        self.assertFalse(restaurant["current"]["freshness"]["verified"])
        self.assertEqual(restaurant["source"]["coverage"], "partial")

    def test_incomplete_source_is_partial_and_not_confirmed(self) -> None:
        restaurant = parse_fixture("miamarias_incomplete_tabbed.html")
        self.assertEqual(restaurant["source"]["coverage"], "partial")
        monday = restaurant["current"]["days"]["mon"]
        self.assertEqual(monday["categories"]["fish"]["state"], "not_confirmed")
        self.assertEqual(monday["categories"]["meat"]["state"], "not_confirmed")
        self.assertEqual(monday["categories"]["vegetarian"]["state"], "not_confirmed")

    def test_truncated_download_cannot_produce_confirmed_categories(self) -> None:
        source = replace(source_fixture("miamarias_tabbed.html"), download_complete=False)
        restaurant = MiaMariasParser().parse(
            source,
            ParserContext(PERIOD, "miamarias", "https://miamarias.nu/lunch/"),
        )
        self.assertEqual(restaurant["source"]["coverage"], "partial")
        self.assertEqual(restaurant["current"]["days"]["mon"]["categories"]["fish"]["state"], "not_confirmed")

    def test_ambiguous_classification_is_not_confirmed(self) -> None:
        restaurant = parse_fixture("miamarias_tabbed.html")
        category = restaurant["current"]["days"]["mon"]["categories"]["meat"]
        category["state"] = "not_confirmed"
        category["coverage"] = "partial"
        category.pop("items")
        category["reason"] = "Ambiguous test dish."
        category["unclassified_items"] = [{"text_sv": "TEST oklassificerad rätt"}]
        validate_document(document_with(restaurant))

    def test_explicit_closure_is_not_absence(self) -> None:
        restaurant = parse_fixture("miamarias_tabbed.html")
        self.assertEqual(restaurant["current"]["days"]["wed"]["status"], "closed")
        self.assertNotIn("categories", restaurant["current"]["days"]["wed"])
        self.assertEqual(restaurant["current"]["days"]["thu"]["status"], "open")
        self.assertEqual(
            restaurant["current"]["days"]["thu"]["categories"]["fish"]["items"][0]["text_sv"],
            "TEST torsdag fisk",
        )
        validate_document(document_with(restaurant))

    def test_reopening_is_based_on_new_source_not_elapsed_date(self) -> None:
        old_source = parse_fixture("miamarias_reopened_no_current_menu.html")
        fresh_source = parse_fixture("miamarias_tabbed.html")
        self.assertFalse(old_source["current"]["freshness"]["verified"])
        self.assertEqual(old_source["current"]["days"]["wed"]["status"], "open")
        self.assertTrue(fresh_source["current"]["freshness"]["verified"])
        self.assertEqual(fresh_source["current"]["days"]["mon"]["status"], "open")

    def test_unavailable_source_has_no_displayable_items(self) -> None:
        restaurant = {
            "id": "miamarias",
            "name": "MiaMarias",
            "official_url": "https://miamarias.nu/lunch/",
            "parser": "miamarias_html",
        }
        record = unavailable_record(restaurant, dt.datetime(2026, 12, 25, 8, tzinfo=dt.timezone(dt.timedelta(hours=1))), "timeout")
        validate_document(document_with(record))
        self.assertTrue(all(
            category["state"] == "unavailable"
            for day in record["current"]["days"].values()
            for category in day["categories"].values()
        ))

    def test_last_known_good_is_separate_and_previous(self) -> None:
        restaurant = parse_fixture("miamarias_tabbed.html")
        restaurant["diagnostics"]["last_known_good"] = {
            "validity": {"iso_year": 2026, "iso_week": 51},
            "note": "Diagnostics only",
        }
        validate_document(document_with(restaurant))
        self.assertNotIn("last_known_good", restaurant["current"])
        restaurant["diagnostics"]["last_known_good"]["validity"]["iso_week"] = 52
        with self.assertRaises(ContractError):
            validate_document(document_with(restaurant))

    def test_latest_previous_verified_period_is_retained_only_for_diagnostics(self) -> None:
        previous = parse_fixture("miamarias_tabbed.html")
        retained = previous_verified_data(previous, PERIOD)
        self.assertIsNone(retained)
        previous["current"]["freshness"]["iso_week"] = 51
        retained = previous_verified_data(previous, PERIOD)
        self.assertEqual(retained["validity"]["iso_week"], 51)
        self.assertIn("current", retained)

    def test_tabbed_source_associates_each_dish_with_its_panel_weekday(self) -> None:
        restaurant = parse_fixture("miamarias_tabbed.html")
        self.assertEqual(
            restaurant["current"]["days"]["tue"]["categories"]["fish"]["items"][0]["text_sv"],
            "TEST tisdag fisk",
        )
        self.assertEqual(
            restaurant["current"]["days"]["thu"]["categories"]["vegetarian"]["items"][0]["text_sv"],
            "TEST torsdag vegetarisk",
        )

    def test_configured_closure_overrides_menu_for_days_in_period(self) -> None:
        restaurant = parse_fixture("miamarias_tabbed.html")
        configured = {
            "closure_periods": [{
                "start_on": "2026-12-22",
                "end_on": "2026-12-22",
                "reason": "holiday",
            }]
        }
        apply_configured_closures(restaurant, configured, PERIOD)
        self.assertEqual(restaurant["current"]["days"]["tue"]["status"], "closed")
        validate_document(document_with(restaurant))

    def test_expired_configured_closure_does_not_reopen_a_source_closed_day(self) -> None:
        restaurant = parse_fixture("miamarias_tabbed.html")
        configured = {
            "closure_periods": [{
                "start_on": "2026-12-01",
                "end_on": "2026-12-20",
                "reason": "holiday",
            }]
        }
        apply_configured_closures(restaurant, configured, PERIOD)
        self.assertEqual(restaurant["current"]["days"]["wed"]["status"], "closed")

    def test_reopened_source_without_current_menu_is_open_but_not_confirmed(self) -> None:
        restaurant = parse_fixture("miamarias_reopened_no_current_menu.html")
        self.assertEqual(restaurant["current"]["days"]["wed"]["status"], "open")
        self.assertEqual(restaurant["current"]["days"]["wed"]["categories"]["fish"]["state"], "not_confirmed")


class RegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = {
            "schema_version": 1,
            "restaurants": [
                {
                    "id": "one",
                    "name": "One",
                    "official_url": "https://example.test/one",
                    "enabled": True,
                    "parser": "unimplemented",
                }
            ],
        }

    def test_add_disable_reenable_delete_restaurant(self) -> None:
        add_restaurant(self.registry, {
            "id": "two",
            "name": "Two",
            "official_url": "https://example.test/two",
            "enabled": True,
            "parser": "unimplemented",
        })
        self.assertEqual(len(active_restaurants(self.registry)), 2)
        set_enabled(self.registry, "two", False)
        self.assertEqual([item["id"] for item in active_restaurants(self.registry)], ["one"])
        set_enabled(self.registry, "two", True)
        self.assertEqual(len(active_restaurants(self.registry)), 2)
        remove_restaurant(self.registry, "two")
        validate_registry(self.registry)
        self.assertEqual(len(self.registry["restaurants"]), 1)

    def test_explicit_closure_period_is_validated_as_registry_metadata(self) -> None:
        self.registry["restaurants"][0]["closure_periods"] = [{
            "start_on": "2026-12-24",
            "end_on": "2027-01-04",
            "reason": "holiday",
        }]
        validate_registry(self.registry)


if __name__ == "__main__":
    unittest.main()
