from __future__ import annotations

import datetime as dt
import unittest
from pathlib import Path

from menu_contract import CATEGORIES, validate_document
from parsers import ParserContext, SourceDocument, UbåtshallenParser
from update_menus import unavailable_record


ROOT = Path(__file__).parent
PERIOD = {
    "iso_year": 2026,
    "iso_week": 52,
    "starts_on": "2026-12-21",
    "ends_on": "2026-12-27",
}


def source_fixture(name: str) -> SourceDocument:
    return SourceDocument(
        url="https://example.test/ubatshallen/modern-svensk-husmanskost/",
        raw_bytes=(ROOT / "fixtures" / name).read_bytes(),
        retrieved_at="2026-12-25T08:00:00+01:00",
        content_type="text/html",
        http_status=200,
    )


def parse_fixture(name: str, period: dict = PERIOD) -> dict:
    return UbåtshallenParser().parse(
        source_fixture(name),
        ParserContext(period, "ubatshallen", "https://www.ubatshallen.se/modern-svensk-husmanskost/"),
    )


def document_with(restaurant: dict) -> dict:
    return {
        "schema_version": 2,
        "generated_at": "2026-12-25T08:00:00+01:00",
        "timezone": "Europe/Stockholm",
        "current_period": PERIOD,
        "category_order": list(CATEGORIES),
        "restaurants": [restaurant],
    }


class UbåtshallenParserTests(unittest.TestCase):
    def test_weekday_mapping_handles_labels_embedded_in_shared_paragraphs(self) -> None:
        restaurant = parse_fixture("ubatshallen_complete.html")
        self.assertEqual(
            restaurant["current"]["days"]["wed"]["categories"]["meat"]["items"][0]["text_sv"],
            "TEST pannbiff med lök",
        )
        self.assertEqual(
            restaurant["current"]["days"]["fri"]["categories"]["vegetarian"]["items"][0]["text_sv"],
            "TEST gnocchi med tomat",
        )

    def test_classifies_source_categories_and_descriptions_conservatively(self) -> None:
        restaurant = parse_fixture("ubatshallen_complete.html")
        monday = restaurant["current"]["days"]["mon"]["categories"]
        self.assertEqual(monday["vegetarian"]["state"], "confirmed")
        self.assertEqual(monday["meat"]["state"], "confirmed")
        self.assertEqual(monday["fish"]["state"], "confirmed")
        thursday = restaurant["current"]["days"]["thu"]["categories"]
        for category in CATEGORIES:
            self.assertEqual(thursday[category]["state"], "not_confirmed")
            self.assertEqual(thursday[category]["unclassified_items"][0]["text_sv"], "TEST oklart dagens special")

    def test_freshness_requires_matching_iso_week_and_year(self) -> None:
        restaurant = parse_fixture("ubatshallen_complete.html")
        self.assertTrue(restaurant["current"]["freshness"]["verified"])
        stale = source_fixture("ubatshallen_complete.html")
        stale = SourceDocument(stale.url, stale.raw_bytes.replace(b"Vecka 52, 2026", b"Vecka 51"), stale.retrieved_at, stale.content_type, stale.http_status)
        parsed = UbåtshallenParser().parse(stale, ParserContext(PERIOD, "ubatshallen", stale.url))
        self.assertFalse(parsed["current"]["freshness"]["verified"])
        self.assertEqual(parsed["current"]["days"]["mon"]["categories"]["meat"]["state"], "not_confirmed")

    def test_incomplete_source_never_produces_confirmed_or_absent_categories(self) -> None:
        restaurant = parse_fixture("ubatshallen_incomplete.html")
        self.assertEqual(restaurant["source"]["coverage"], "partial")
        for category in CATEGORIES:
            self.assertEqual(restaurant["current"]["days"]["mon"]["categories"][category]["state"], "not_confirmed")

    def test_explicit_holiday_closure_has_no_menu_categories(self) -> None:
        restaurant = parse_fixture("ubatshallen_closed.html")
        self.assertEqual(restaurant["source"]["coverage"], "complete")
        self.assertEqual(restaurant["current"]["freshness"]["failure_reason"], "holiday_closure")
        self.assertTrue(all(day["status"] == "closed" for day in restaurant["current"]["days"].values()))
        validate_document(document_with(restaurant))

    def test_unavailable_source_has_no_displayable_items(self) -> None:
        restaurant = unavailable_record(
            {"id": "ubatshallen", "name": "Ubåtshallen", "official_url": "https://www.ubatshallen.se/modern-svensk-husmanskost/", "parser": "ubatshallen_html"},
            dt.datetime(2026, 12, 25, 8, tzinfo=dt.timezone(dt.timedelta(hours=1))),
            "timeout",
        )
        self.assertTrue(all(
            category["state"] == "unavailable"
            for day in restaurant["current"]["days"].values()
            for category in day["categories"].values()
        ))


if __name__ == "__main__":
    unittest.main()
