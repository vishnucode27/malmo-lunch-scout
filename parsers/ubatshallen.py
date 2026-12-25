"""Conservative parser for Ubåtshallen's Swedish HTML lunch menu."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Any

from menu_contract import CATEGORIES, WEEKDAYS, freshness_failure_reason, sha256_bytes

from .base import MenuParser, ParserContext, SourceDocument


DAY_NAMES = {
    "måndag": "mon",
    "tisdag": "tue",
    "onsdag": "wed",
    "torsdag": "thu",
    "fredag": "fri",
}
CATEGORY_NAMES = {
    "det gröna": "vegetarian",
    "det gröna:": "vegetarian",
    "husman": "meat",
    "husman:": "meat",
    "internationell": "international",
    "internationell:": "international",
}
MEAT_TERMS = (
    "kött",
    "karré",
    "kyckling",
    "bacon",
    "wallenbergare",
    "pannbiff",
    "högrev",
    "kåldolmar",
    "cevapcici",
)
FISH_TERMS = ("fisk", "kolj", "lax", "torsk", "sill", "räk", "skaldjur")
VEGETARIAN_TERMS = (
    "vegetar",
    "dahl",
    "aubergine",
    "quinoa",
    "spetskål",
    "majsfritter",
    "rotfrukter",
    "gnocchi",
)


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def _label(value: str) -> str:
    return _clean(value).casefold().rstrip(":")


class _UbåtshallenHTMLParser(HTMLParser):
    """Parse weekday/category labels even when several share one paragraph."""

    def __init__(self) -> None:
        super().__init__()
        self.week_heading: str | None = None
        self.paragraphs: list[str] = []
        self.days: dict[str, dict[str, list[str]]] = {}
        self.closure_notices: list[str] = []
        self._heading_tag: str | None = None
        self._heading_text: list[str] = []
        self._in_paragraph = False
        self._paragraph_text: list[str] = []
        self._strong_text: list[str] | None = None
        self._current_day: str | None = None
        self._current_category: str | None = None
        self._segment_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"h1", "h2", "h3"}:
            self._heading_tag = tag
            self._heading_text = []
        if tag == "p":
            self._in_paragraph = True
            self._paragraph_text = []
            self._current_category = None
            self._segment_text = []
        if tag == "strong" and self._in_paragraph:
            self._flush_segment()
            self._strong_text = []

    def handle_endtag(self, tag: str) -> None:
        if self._heading_tag == tag:
            text = _clean("".join(self._heading_text))
            if re.search(r"\bvecka\s+\d{1,2}", text, re.I):
                self.week_heading = text
            self._heading_tag = None
            self._heading_text = []

        if tag == "strong" and self._strong_text is not None:
            text = _label("".join(self._strong_text))
            if text in DAY_NAMES:
                self._flush_segment()
                self._current_day = DAY_NAMES[text]
                self.days.setdefault(self._current_day, {})
                self._current_category = None
            elif text in CATEGORY_NAMES:
                self._flush_segment()
                self._current_category = CATEGORY_NAMES[text]
            self._strong_text = None

        if tag == "p" and self._in_paragraph:
            self._flush_segment()
            paragraph = _clean("".join(self._paragraph_text))
            if paragraph:
                self.paragraphs.append(paragraph)
                lowered = paragraph.casefold()
                if "stängt" in lowered or "juluppehåll" in lowered or "closed" in lowered:
                    self.closure_notices.append(paragraph)
            self._in_paragraph = False
            self._paragraph_text = []

    def handle_data(self, data: str) -> None:
        if self._heading_tag is not None:
            self._heading_text.append(data)
        if not self._in_paragraph:
            return
        self._paragraph_text.append(data)
        if self._strong_text is not None:
            self._strong_text.append(data)
        elif self._current_category is not None:
            self._segment_text.append(data)

    def _flush_segment(self) -> None:
        if self._current_day is None or self._current_category is None:
            self._segment_text = []
            return
        text = _clean("".join(self._segment_text))
        if text:
            self.days.setdefault(self._current_day, {}).setdefault(self._current_category, []).append(text)
        self._segment_text = []


class UbåtshallenParser(MenuParser):
    parser_version = "ubatshallen-html-v1"

    def parse(self, source: SourceDocument, context: ParserContext) -> dict[str, Any]:
        parser = _UbåtshallenHTMLParser()
        parser.feed(source.raw_bytes.decode("utf-8", "replace"))
        evidence: list[dict[str, Any]] = []

        source_period = self._parse_period(parser.week_heading)
        if parser.week_heading:
            evidence.append({"id": "week-label", "type": "current_period_label", "quote": parser.week_heading, "location": "html"})
        for index, notice in enumerate(parser.closure_notices, start=1):
            evidence.append({"id": f"closure-{index}", "type": "explicit_closure", "quote": notice, "location": "html"})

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
        match = re.search(r"\bvecka\s+(\d{1,2})(?:\s*[,/]?\s*(\d{4}))?", week_heading, re.I)
        if not match or not match.group(2):
            return None
        return {"iso_week": int(match.group(1)), "iso_year": int(match.group(2))}

    @classmethod
    def _parse_days(cls, parser: _UbåtshallenHTMLParser, evidence: list[dict[str, Any]]) -> tuple[dict[str, Any], bool]:
        days: dict[str, Any] = {}
        source_categories = ("vegetarian", "meat", "international")
        all_complete = set(parser.days) == set(WEEKDAYS)
        for day in WEEKDAYS:
            raw_categories = parser.days.get(day, {})
            if set(raw_categories) != set(source_categories):
                all_complete = False
            ambiguous: list[dict[str, Any]] = []
            classified: list[tuple[str, str, str]] = []
            for source_category in source_categories:
                dishes = raw_categories.get(source_category, [])
                if len(dishes) != 1:
                    all_complete = False
                for index, dish in enumerate(dishes):
                    evidence_id = f"{day}-{source_category}-{index + 1}"
                    evidence.append({"id": evidence_id, "type": "menu_text", "quote": dish, "location": "html"})
                    category = cls._classify(source_category, dish)
                    if category is None:
                        ambiguous.append({"text_sv": dish, "evidence_refs": [evidence_id]})
                    else:
                        classified.append((category, dish, evidence_id))

            categories: dict[str, Any] = {}
            if ambiguous:
                for category in CATEGORIES:
                    categories[category] = {
                        "state": "not_confirmed",
                        "coverage": "partial",
                        "reason": "One or more Ubåtshallen dishes could not be classified conservatively.",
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
                        evidence_id = f"{day}-{category}-classified"
                        evidence.append({"id": evidence_id, "type": "complete_day_classification", "quote": f"All Ubåtshallen menu categories for {day} were classified; no {category} item was found.", "location": "html"})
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
    def _classify(source_category: str, dish: str) -> str | None:
        text = dish.casefold()
        has_meat = any(term in text for term in MEAT_TERMS)
        has_fish = any(term in text for term in FISH_TERMS)
        has_vegetarian = any(term in text for term in VEGETARIAN_TERMS)
        if has_meat and has_fish:
            return None
        if source_category == "vegetarian" and not has_meat and not has_fish:
            return "vegetarian"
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
