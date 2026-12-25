from __future__ import annotations

import datetime as dt
import unittest
from dataclasses import replace
from pathlib import Path

from menu_contract import CATEGORIES, validate_document
from parsers import P2Parser, ParserContext, SourceDocument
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
        url="https://example.test/restaurangp2",
        raw_bytes=(ROOT / "fixtures" / name).read_bytes(),
        retrieved_at="2026-12-25T08:00:00+01:00",
        content_type="text/html",
        http_status=200,
    )


def parse_fixture(name: str, period: dict = PERIOD) -> dict:
    return P2Parser().parse(
        source_fixture(name),
        ParserContext(period, "p2", "https://restaurangp2.se/"),
    )


class P2ParserTests(unittest.TestCase):
    def test_weekday_association_and_category_classification(self) -> None:
        restaurant = parse_fixture("p2_complete.html")
        monday = restaurant["current"]["days"]["mon"]["categories"]
        self.assertEqual(monday["vegetarian"]["items"][0]["text_sv"], "TEST vegetarisk gryta med sojafärs")
        self.assertEqual(monday["meat"]["items"][0]["text_sv"], "TEST pannbiff med potatis")
        self.assertEqual(monday["fish"]["items"][0]["text_sv"], "TEST sej med dill")
        self.assertEqual(
            restaurant["current"]["days"]["fri"]["categories"]["fish"]["items"][0]["text_sv"],
            "TEST lax med citron",
        )

    def test_freshness_requires_matching_iso_year_and_week(self) -> None:
        current = parse_fixture("p2_complete.html")
        self.assertTrue(current["current"]["freshness"]["verified"])
        previous = source_fixture("p2_complete.html")
        previous = replace(previous, raw_bytes=previous.raw_bytes.replace(b"Vecka 52, 2026", b"Vecka 51, 2026"))
        record = P2Parser().parse(previous, ParserContext(PERIOD, "p2", "https://restaurangp2.se/"))
        self.assertFalse(record["current"]["freshness"]["verified"])
        self.assertEqual(record["current"]["freshness"]["failure_reason"], "previous_period")
        self.assertEqual(record["current"]["days"]["mon"]["categories"]["meat"]["state"], "not_confirmed")

    def test_week_number_without_year_is_not_current_evidence(self) -> None:
        source = source_fixture("p2_complete.html")
        source = replace(source, raw_bytes=source.raw_bytes.replace(b"Vecka 52, 2026", b"Vecka 52"))
        record = P2Parser().parse(source, ParserContext(PERIOD, "p2", "https://restaurangp2.se/"))
        self.assertFalse(record["current"]["freshness"]["verified"])
        self.assertEqual(record["current"]["freshness"]["failure_reason"], "missing_iso_period")
        self.assertEqual(record["source"]["coverage"], "complete")
        self.assertEqual(record["current"]["days"]["mon"]["categories"]["fish"]["state"], "not_confirmed")

    def test_incomplete_source_never_establishes_absence_or_confirmation(self) -> None:
        restaurant = parse_fixture("p2_incomplete.html")
        self.assertEqual(restaurant["source"]["coverage"], "partial")
        for category in CATEGORIES:
            self.assertEqual(restaurant["current"]["days"]["mon"]["categories"][category]["state"], "not_confirmed")

    def test_green_requires_positive_vegetarian_description(self) -> None:
        restaurant = parse_fixture("p2_complete.html")
        self.assertEqual(restaurant["current"]["days"]["mon"]["categories"]["vegetarian"]["state"], "confirmed")

    def test_local_and_world_wide_use_descriptions_not_labels(self) -> None:
        restaurant = parse_fixture("p2_complete.html")
        self.assertEqual(restaurant["current"]["days"]["mon"]["categories"]["meat"]["items"][0]["text_sv"], "TEST pannbiff med potatis")
        self.assertEqual(restaurant["current"]["days"]["mon"]["categories"]["fish"]["items"][0]["text_sv"], "TEST sej med dill")

    def test_ambiguous_dish_is_preserved_and_not_confirmed(self) -> None:
        restaurant = parse_fixture("p2_complete.html")
        categories = restaurant["current"]["days"]["tue"]["categories"]
        for category in CATEGORIES:
            self.assertEqual(categories[category]["state"], "not_confirmed")
            self.assertEqual(categories[category]["unclassified_items"][0]["text_sv"], "TEST dagens special")

    def test_explicit_source_closure_has_no_categories(self) -> None:
        restaurant = parse_fixture("p2_complete.html")
        thursday = restaurant["current"]["days"]["thu"]
        self.assertEqual(thursday["status"], "closed")
        self.assertNotIn("categories", thursday)
        validate_document({
            "schema_version": 2,
            "generated_at": "2026-12-25T08:00:00+01:00",
            "timezone": "Europe/Stockholm",
            "current_period": PERIOD,
            "category_order": list(CATEGORIES),
            "restaurants": [restaurant],
        })

    def test_unavailable_source_has_no_displayable_items(self) -> None:
        restaurant = unavailable_record(
            {"id": "p2", "name": "P2", "official_url": "https://restaurangp2.se/", "parser": "p2_html"},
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
