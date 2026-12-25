"""Conservative parser for Restaurang P2's lunch HTML structure."""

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
SLOT_NAMES = {"green", "local", "world wide"}
MEAT_TERMS = ("kött", "biff", "fläsk", "kyckling", "anka", "kalv", "nöt", "lamm", "pluma", "schnitzel", "karré")
FISH_TERMS = ("fisk", "sej", "lax", "torsk", "kolja", "kummel", "räk", "skaldjur", "sill", "spätta")
VEGETARIAN_TERMS = ("vegetar", "vegansk", "sojafärs", "tofu", "linser", "kikärt", "bön", "svamp", "halloumi", "pannoumi", "ost", "grönsaker")


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


class _P2HTMLParser(HTMLParser):
    """Extract P2's weekday headings and lunch containers."""

    def __init__(self) -> None:
        super().__init__()
        self.week_texts: list[str] = []
        self.current_day: str | None = None
        self.days: dict[str, list[dict[str, str]]] = {}
        self._capture: str | None = None
        self._capture_text: list[str] = []
        self._container: dict[str, str] | None = None
        self._container_depth = 0
        self._heading_text: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        classes = set(attributes.get("class", "").split())
        if tag in {"h2", "h3"}:
            self._heading_text = []
        if self._container is not None:
            self._container_depth += 1
        if "lunchmeny_container" in classes:
            self._container = {"title": "", "description": ""}
            self._container_depth = 1
        if self._container is not None and "lunch_title" in classes:
            self._capture = "title"
            self._capture_text = []
        elif self._container is not None and "lunch_desc" in classes:
            self._capture = "description"
            self._capture_text = []

    def handle_endtag(self, tag: str) -> None:
        if self._capture is not None and tag in {"span", "div"}:
            self._container[self._capture] = _clean("".join(self._capture_text))
            self._capture = None
            self._capture_text = []

        if self._heading_text is not None and tag in {"h2", "h3"}:
            text = _clean("".join(self._heading_text))
            if re.search(r"\bvecka\s+\d{1,2}", text, re.I):
                self.week_texts.append(text)
            day = DAY_NAMES.get(text.casefold())
            if day:
                self.current_day = day
                self.days.setdefault(day, [])
            self._heading_text = None

        if self._container is not None:
            self._container_depth -= 1
            if self._container_depth == 0:
                if self.current_day is not None:
                    self.days[self.current_day].append(self._container)
                self._container = None

    def handle_data(self, data: str) -> None:
        if self._heading_text is not None:
            self._heading_text.append(data)
        if self._capture is not None:
            self._capture_text.append(data)


class P2Parser(MenuParser):
    parser_version = "p2-html-v1"

    def parse(self, source: SourceDocument, context: ParserContext) -> dict[str, Any]:
        parser = _P2HTMLParser()
        parser.feed(source.raw_bytes.decode("utf-8", "replace"))
        evidence: list[dict[str, Any]] = []
        week_text = parser.week_texts[0] if parser.week_texts else None
        source_period = self._parse_period(week_text)
        if week_text:
            evidence.append({"id": "week-label", "type": "current_period_label", "quote": week_text, "location": "html"})

        days, menu_complete = self._parse_days(parser.days, evidence)
        structure_complete = (
            source.download_complete
            and set(parser.days) == set(WEEKDAYS)
            and all(len(parser.days[day]) == 3 for day in WEEKDAYS)
            and menu_complete
        )
        freshness_verified = bool(
            source_period
            and source_period["iso_year"] == context.current_period["iso_year"]
            and source_period["iso_week"] == context.current_period["iso_week"]
        )
        failure_reason = None if freshness_verified and structure_complete else freshness_failure_reason(
            source_period,
            context.current_period,
            structure_complete=structure_complete,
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
    def _parse_period(week_text: str | None) -> dict[str, int] | None:
        if not week_text:
            return None
        match = re.search(r"\bvecka\s+(\d{1,2})(?:\s*[,/]?\s*(\d{4}))?", week_text, re.I)
        if not match or not match.group(2):
            return None
        return {"iso_week": int(match.group(1)), "iso_year": int(match.group(2))}

    @classmethod
    def _parse_days(cls, raw_days: dict[str, list[dict[str, str]]], evidence: list[dict[str, Any]]) -> tuple[dict[str, Any], bool]:
        days: dict[str, Any] = {}
        all_complete = set(raw_days) == set(WEEKDAYS)
        for day in WEEKDAYS:
            slots = raw_days.get(day, [])
            if len(slots) != 3:
                all_complete = False
            if any("stängt" in slot["description"].casefold() for slot in slots):
                evidence_id = f"{day}-closure"
                evidence.append({"id": evidence_id, "type": "explicit_closure", "quote": next(slot["description"] for slot in slots if "stängt" in slot["description"].casefold()), "location": "lunchmeny_container"})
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

            classified: list[tuple[str, str, str]] = []
            ambiguous: list[dict[str, Any]] = []
            for index, slot in enumerate(slots):
                title = _clean(slot.get("title", "")).casefold()
                description = _clean(slot.get("description", ""))
                if not description:
                    all_complete = False
                    continue
                evidence_id = f"{day}-slot-{index + 1}"
                evidence.append({"id": evidence_id, "type": "menu_text", "quote": description, "location": "lunchmeny_container"})
                category = cls._classify_slot(title, description)
                if category is None:
                    ambiguous.append({"text_sv": description, "evidence_refs": [evidence_id]})
                else:
                    classified.append((category, description, evidence_id))

            categories: dict[str, Any] = {}
            if ambiguous:
                reason = "One or more P2 dishes could not be classified conservatively."
                for category in CATEGORIES:
                    categories[category] = {
                        "state": "not_confirmed",
                        "coverage": "partial",
                        "reason": reason,
                        "unclassified_items": ambiguous,
                    }
            else:
                classified_categories = {category for category, _, _ in classified}
                for category in CATEGORIES:
                    matches = [(text, ref) for item_category, text, ref in classified if item_category == category]
                    if matches:
                        categories[category] = {
                            "state": "confirmed",
                            "coverage": "complete",
                            "items": [{"text_sv": text, "evidence_refs": [ref]} for text, ref in matches],
                        }
                    else:
                        evidence_ref = f"{day}-classified"
                        evidence.append({"id": evidence_ref, "type": "complete_day_classification", "quote": f"All P2 lunch slots for {day} were classified; no {category} item was found.", "location": "lunchmeny_container"})
                        categories[category] = {
                            "state": "absent",
                            "coverage": "complete",
                            "evidence_refs": [evidence_ref],
                        }
            days[day] = {"status": "open", "categories": categories}
        return days, all_complete

    @staticmethod
    def _classify_slot(title: str, description: str) -> str | None:
        text = description.casefold()
        has_meat = any(term in text for term in MEAT_TERMS)
        has_fish = any(term in text for term in FISH_TERMS)
        has_vegetarian = any(term in text for term in VEGETARIAN_TERMS)
        if has_meat and (has_fish or has_vegetarian):
            return None
        if has_fish and has_meat:
            return None
        if has_fish:
            return "fish"
        if has_meat:
            return "meat"
        if title == "green" and has_vegetarian:
            return "vegetarian"
        if has_vegetarian:
            return "vegetarian"
        return None

    @staticmethod
    def _downgrade_open_days(days: dict[str, Any], reason: str) -> None:
        for record in days.values():
            if record["status"] != "open":
                continue
            for category in record["categories"].values():
                if category["state"] == "confirmed" or category["state"] == "absent":
                    category["state"] = "not_confirmed"
                    category["coverage"] = "partial"
                    category.pop("items", None)
                    category.pop("evidence_refs", None)
                    category["reason"] = reason
