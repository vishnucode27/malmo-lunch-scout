"""Conservative parser for Varv Malmö's embedded lunch HTML."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Any

from menu_contract import CATEGORIES, WEEKDAYS, freshness_failure_reason, sha256_bytes

from .base import MenuParser, ParserContext, SourceDocument


DAY_NAMES = {
    "monday": "mon",
    "tuesday": "tue",
    "wednesday": "wed",
    "thursday": "thu",
    "friday": "fri",
}
MEAT_TERMS = ("beef", "meatball", "pork", "chicken", "duck", "lamb", "veal", "schnitzel", "steak")
FISH_TERMS = ("fish", "pollock", "salmon", "cod", "haddock", "hake", "char", "trout", "tuna", "anchov", "mussel", "shrimp", "prawn", "hamachi")
VEGETARIAN_TERMS = (
    "gnocchi",
    "farrotto",
    "hummus",
    "lentil",
    "mushroom",
    "pasta",
    "artichoke",
    "vegetarian",
    "vegetable",
    "tofu",
    "bean",
    "chickpea",
    "pumpkin",
    "potato dumpling",
)


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


class _VarvHTMLParser(HTMLParser):
    """Extract only the lunch section, excluding Varv's evening menu."""

    def __init__(self) -> None:
        super().__init__()
        self.week_heading: str | None = None
        self.days: dict[str, list[str]] = {}
        self.closure_notices: list[str] = []
        self._in_lunch = False
        self._current_day: str | None = None
        self._heading_tag: str | None = None
        self._heading_text: list[str] = []
        self._li_depth = 0
        self._li_text: list[str] = []
        self._paragraph_depth = 0
        self._paragraph_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        element_id = attributes.get("id", "")
        classes = set(attributes.get("class", "").split())

        if element_id == "varv-lunch":
            self._in_lunch = True
            return
        if not self._in_lunch:
            return
        if tag in {"h2", "h3"}:
            self._heading_tag = tag
            self._heading_text = []
        if tag == "li" and self._current_day is not None:
            self._li_depth = 1
            self._li_text = []
        elif self._li_depth:
            self._li_depth += 1
        if tag == "p":
            self._paragraph_depth = 1
            self._paragraph_text = []
        elif self._paragraph_depth:
            self._paragraph_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if not self._in_lunch:
            return
        if self._heading_tag == tag:
            text = _clean("".join(self._heading_text))
            if tag == "h2" and re.search(r"\blunch\s+week\s+\d{1,2}", text, re.I):
                self.week_heading = text
            elif tag == "h3":
                day = DAY_NAMES.get(text.casefold())
                if day:
                    self._current_day = day
                    self.days.setdefault(day, [])
            self._heading_tag = None
            self._heading_text = []

        if self._li_depth:
            if tag == "li" and self._li_depth == 1:
                text = _clean("".join(self._li_text))
                if self._current_day is not None:
                    self.days[self._current_day].append(text)
                self._li_depth = 0
                self._li_text = []
            else:
                self._li_depth -= 1

        if self._paragraph_depth:
            if tag == "p" and self._paragraph_depth == 1:
                text = _clean("".join(self._paragraph_text))
                lowered = text.casefold()
                if any(term in lowered for term in ("closed", "christmas", "new year")):
                    self.closure_notices.append(text)
                self._paragraph_depth = 0
                self._paragraph_text = []
            else:
                self._paragraph_depth -= 1

        if tag == "section":
            self._in_lunch = False

    def handle_data(self, data: str) -> None:
        if not self._in_lunch:
            return
        if self._heading_tag is not None:
            self._heading_text.append(data)
        if self._li_depth:
            self._li_text.append(data)
        if self._paragraph_depth:
            self._paragraph_text.append(data)


class VarvParser(MenuParser):
    parser_version = "varv-html-v1"

    def parse(self, source: SourceDocument, context: ParserContext) -> dict[str, Any]:
        parser = _VarvHTMLParser()
        parser.feed(source.raw_bytes.decode("utf-8", "replace"))
        evidence: list[dict[str, Any]] = []

        source_period = self._parse_period(parser.week_heading)
        if parser.week_heading:
            evidence.append({"id": "week-label", "type": "current_period_label", "quote": parser.week_heading, "location": "#varv-lunch"})
        for index, notice in enumerate(parser.closure_notices, start=1):
            evidence.append({"id": f"closure-{index}", "type": "explicit_closure", "quote": notice, "location": "#varv-lunch"})

        days, menu_complete = self._parse_days(parser, evidence)
        global_closure = bool(parser.closure_notices and not parser.days)
        structure_complete = source.download_complete and (
            (set(parser.days) == set(WEEKDAYS) and menu_complete) or global_closure
        )
        freshness_verified = bool(
            source_period
            and source_period["iso_year"] == context.current_period["iso_year"]
            and source_period["iso_week"] == context.current_period["iso_week"]
            and not global_closure
        )
        failure_reason = None if freshness_verified and structure_complete else freshness_failure_reason(
            source_period,
            context.current_period,
            structure_complete=structure_complete,
            holiday_closure=global_closure,
        )
        if not freshness_verified or not structure_complete:
            reason = (
                "Menu structure found, but current ISO week and year were not verified."
                if not freshness_verified
                else "Menu extraction was incomplete, so category completeness was not established."
            )
            self._downgrade_open_days(days, reason)

        freshness: dict[str, Any] = {"verified": freshness_verified}
        if failure_reason:
            freshness["failure_reason"] = failure_reason
        if freshness_verified:
            freshness.update({
                "method": "explicit_iso_week_and_year",
                "iso_year": context.current_period["iso_year"],
                "iso_week": context.current_period["iso_week"],
                "evidence_refs": ["week-label"],
            })

        return {
            "restaurant_id": context.restaurant_id,
            "source": {
                "url": source.url,
                "retrieved_at": source.retrieved_at,
                "status": "success",
                "content_type": source.content_type,
                "content_sha256": sha256_bytes(source.raw_bytes),
                "parser_version": self.parser_version,
                "coverage": "complete" if structure_complete else "partial",
                "evidence": evidence,
            },
            "current": {"freshness": freshness, "days": days},
            "diagnostics": {"last_known_good": None},
        }

    @staticmethod
    def _parse_period(week_heading: str | None) -> dict[str, int] | None:
        if not week_heading:
            return None
        match = re.search(r"\blunch\s+week\s+(\d{1,2})(?:\s*[,/]?\s*(\d{4}))?", week_heading, re.I)
        if not match or not match.group(2):
            return None
        return {"iso_week": int(match.group(1)), "iso_year": int(match.group(2))}

    @classmethod
    def _parse_days(cls, parser: _VarvHTMLParser, evidence: list[dict[str, Any]]) -> tuple[dict[str, Any], bool]:
        days: dict[str, Any] = {}
        all_complete = set(parser.days) == set(WEEKDAYS)
        for day in WEEKDAYS:
            dishes = parser.days.get(day, [])
            if len(dishes) == 1 and "closed" in dishes[0].casefold():
                evidence_id = f"{day}-closure"
                evidence.append({"id": evidence_id, "type": "explicit_closure", "quote": dishes[0], "location": "#varv-lunch"})
                days[day] = {
                    "status": "closed",
                    "reason": "source_explicitly_marks_closed",
                    "closure": {
                        "origin": "official_source",
                        "reason": "source_explicitly_marks_closed",
                        "evidence_refs": [evidence_id],
                    },
                }
                continue
            if len(dishes) != 2 or any(not dish for dish in dishes):
                all_complete = False
            classified: list[tuple[str, str, str]] = []
            ambiguous: list[dict[str, Any]] = []
            for index, dish in enumerate(dishes):
                evidence_id = f"{day}-dish-{index + 1}"
                evidence.append({"id": evidence_id, "type": "menu_text", "quote": dish, "location": "#varv-lunch"})
                category = cls._classify(dish)
                if category is None:
                    ambiguous.append({"text_sv": dish, "text_original": dish, "evidence_refs": [evidence_id]})
                else:
                    classified.append((category, dish, evidence_id))
            categories: dict[str, Any] = {}
            if ambiguous:
                for category in CATEGORIES:
                    categories[category] = {
                        "state": "not_confirmed",
                        "coverage": "partial",
                        "reason": "One or more Varv dishes could not be classified conservatively.",
                        "unclassified_items": ambiguous,
                    }
            else:
                for category in CATEGORIES:
                    matches = [(text, ref) for item_category, text, ref in classified if item_category == category]
                    if matches:
                        categories[category] = {
                            "state": "confirmed",
                            "coverage": "complete",
                            "items": [{"text_sv": text, "evidence_refs": [ref]} for text, ref in matches],
                        }
                    else:
                        evidence_id = f"{day}-classified"
                        evidence.append({"id": evidence_id, "type": "complete_day_classification", "quote": f"All Varv lunch dishes for {day} were classified; no {category} item was found.", "location": "#varv-lunch"})
                        categories[category] = {"state": "absent", "coverage": "complete", "evidence_refs": [evidence_id]}
            days[day] = {"status": "open", "categories": categories}

        if parser.closure_notices and not parser.days:
            for day in WEEKDAYS:
                days[day] = {
                    "status": "closed",
                    "reason": "source_explicitly_marks_holiday_closure",
                    "closure": {
                        "origin": "official_source",
                        "reason": "source_explicitly_marks_holiday_closure",
                        "evidence_refs": [f"closure-{index}" for index, _ in enumerate(parser.closure_notices, start=1)],
                    },
                }
            all_complete = True
        return days, all_complete

    @staticmethod
    def _classify(dish: str) -> str | None:
        text = dish.casefold()
        has_meat = any(term in text for term in MEAT_TERMS)
        has_fish = any(term in text for term in FISH_TERMS)
        has_vegetarian = any(term in text for term in VEGETARIAN_TERMS)
        if has_meat and has_fish:
            return None
        if has_meat:
            return "meat"
        if has_fish:
            return "fish"
        if has_vegetarian:
            return "vegetarian"
        return None

    @staticmethod
    def _downgrade_open_days(days: dict[str, Any], reason: str) -> None:
        for record in days.values():
            if record["status"] != "open":
                continue
            for category in record["categories"].values():
                if category["state"] in {"confirmed", "absent"}:
                    category["state"] = "not_confirmed"
                    category["coverage"] = "partial"
                    category.pop("items", None)
                    category.pop("evidence_refs", None)
                    category["reason"] = reason
