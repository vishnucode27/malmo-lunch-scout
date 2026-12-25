from __future__ import annotations

import datetime as dt
import unittest
from pathlib import Path

from menu_contract import CATEGORIES, validate_document
from parsers import ParserContext, SourceDocument, VarvParser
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
        url="https://example.test/varv/menus",
        raw_bytes=(ROOT / "fixtures" / name).read_bytes(),
        retrieved_at="2026-12-25T08:00:00+01:00",
        content_type="text/html",
        http_status=200,
    )


def parse_fixture(name: str, period: dict = PERIOD) -> dict:
    return VarvParser().parse(
        source_fixture(name),
        ParserContext(period, "varv", "https://www.varvmalmo.com/menus"),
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


class VarvParserTests(unittest.TestCase):
    def test_weekday_association_uses_lunch_section_only(self) -> None:
        restaurant = parse_fixture("varv_complete.html")
        self.assertEqual(
            restaurant["current"]["days"]["mon"]["categories"]["meat"]["items"][0]["text_sv"],
            "TEST beef tartare with fries",
        )
        self.assertEqual(
            restaurant["current"]["days"]["fri"]["categories"]["vegetarian"]["items"][0]["text_sv"],
            "TEST Puy lentils with pumpkin",
        )
        self.assertNotIn("dinner", str(restaurant["source"]["evidence"]))

    def test_classifies_meat_fish_and_vegetarian_from_descriptions(self) -> None:
        restaurant = parse_fixture("varv_complete.html")
        days = restaurant["current"]["days"]
        self.assertEqual(days["mon"]["categories"]["meat"]["state"], "confirmed")
        self.assertEqual(days["tue"]["categories"]["fish"]["state"], "confirmed")
        self.assertEqual(days["wed"]["categories"]["vegetarian"]["state"], "confirmed")
        self.assertEqual(days["thu"]["categories"]["meat"]["state"], "confirmed")
        self.assertEqual(days["mon"]["categories"]["fish"]["state"], "absent")

    def test_completeness_requires_two_nonempty_dishes_per_weekday(self) -> None:
        restaurant = parse_fixture("varv_incomplete.html")
        self.assertEqual(restaurant["source"]["coverage"], "partial")
        for category in CATEGORIES:
            self.assertEqual(restaurant["current"]["days"]["mon"]["categories"][category]["state"], "not_confirmed")

    def test_freshness_requires_iso_year_and_week(self) -> None:
        restaurant = parse_fixture("varv_complete.html")
        self.assertTrue(restaurant["current"]["freshness"]["verified"])
        stale = source_fixture("varv_complete.html")
        stale = SourceDocument(stale.url, stale.raw_bytes.replace(b"Week 52, 2026", b"Week 51"), stale.retrieved_at, stale.content_type, stale.http_status)
        parsed = VarvParser().parse(stale, ParserContext(PERIOD, "varv", "https://www.varvmalmo.com/menus"))
        self.assertFalse(parsed["current"]["freshness"]["verified"])
        self.assertEqual(parsed["current"]["days"]["mon"]["categories"]["meat"]["state"], "not_confirmed")

    def test_ambiguous_dish_is_preserved_and_not_confirmed(self) -> None:
        source = source_fixture("varv_complete.html")
        source = SourceDocument(source.url, source.raw_bytes.replace(b"TEST Puy lentils with pumpkin", b"TEST today's special"), source.retrieved_at, source.content_type, source.http_status)
        restaurant = VarvParser().parse(source, ParserContext(PERIOD, "varv", "https://www.varvmalmo.com/menus"))
        friday = restaurant["current"]["days"]["fri"]["categories"]
        for category in CATEGORIES:
            self.assertEqual(friday[category]["state"], "not_confirmed")
            self.assertEqual(friday[category]["unclassified_items"][0]["text_sv"], "TEST today's special")

    def test_explicit_holiday_closure_does_not_create_missing_dishes(self) -> None:
        restaurant = parse_fixture("varv_holiday_closed.html")
        self.assertEqual(restaurant["source"]["coverage"], "complete")
        self.assertEqual(restaurant["current"]["freshness"]["failure_reason"], "holiday_closure")
        self.assertTrue(all(day["status"] == "closed" for day in restaurant["current"]["days"].values()))
        validate_document(document_with(restaurant))

    def test_unavailable_source_has_no_displayable_items(self) -> None:
        restaurant = unavailable_record(
            {"id": "varv", "name": "Varv", "official_url": "https://www.varvmalmo.com/menus", "parser": "varv_html"},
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
