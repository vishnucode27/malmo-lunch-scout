"""Conservative parser for MiaMarias' tabbed HTML lunch page."""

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
    "fisk": "fish",
    "kött": "meat",
    "vegetariskt": "vegetarian",
}
PRICE_RE = re.compile(r"^\d+(?:[,.]\d+)?\s*:-?$")


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


class _TabbedMenuParser(HTMLParser):
    """Extract tab labels and the semantic panel blocks linked to them."""

    def __init__(self) -> None:
        super().__init__()
        self.tabs: list[dict[str, str]] = []
        self.panels: dict[str, list[tuple[str, str]]] = {}
        self._tab: dict[str, str] | None = None
        self._tab_text: list[str] = []
        self._panel_id: str | None = None
        self._panel_depth = 0
        self._block_tag: str | None = None
        self._block_text: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        role = attributes.get("role")
        if role == "tab":
            self._tab = {
                "id": attributes.get("id", ""),
                "controls": attributes.get("aria-controls", ""),
            }
            self._tab_text = []
        elif role == "tabpanel":
            panel_id = attributes.get("id", "")
            self._panel_id = panel_id
            self._panel_depth = 1
            self.panels.setdefault(panel_id, [])
        elif self._panel_id is not None:
            self._panel_depth += 1

        if tag in {"script", "style", "nav", "footer"}:
            self._skip_depth += 1
        if self._panel_id is not None and tag in {"h1", "h2", "h3", "h4", "p"} and not self._skip_depth:
            self._block_tag = tag
            self._block_text = []

    def handle_endtag(self, tag: str) -> None:
        if self._tab is not None and tag in {"button", "a"}:
            label = _clean("".join(self._tab_text))
            if label and self._tab["id"] and self._tab["controls"]:
                self.tabs.append({**self._tab, "label": label})
            self._tab = None
            self._tab_text = []

        if self._panel_id is not None and self._block_tag == tag:
            text = _clean("".join(self._block_text))
            if text:
                self.panels[self._panel_id].append((tag, text))
            self._block_tag = None
            self._block_text = []

        if tag in {"script", "style", "nav", "footer"}:
            self._skip_depth = max(0, self._skip_depth - 1)

        if self._panel_id is not None:
            self._panel_depth -= 1
            if self._panel_depth == 0:
                self._panel_id = None
                self._block_tag = None
                self._block_text = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._tab is not None:
            self._tab_text.append(data)
        if self._block_tag is not None:
            self._block_text.append(data)


class MiaMariasParser(MenuParser):
    parser_version = "miamarias-html-v2"

    def parse(self, source: SourceDocument, context: ParserContext) -> dict[str, Any]:
        parser = _TabbedMenuParser()
        parser.feed(source.raw_bytes.decode("utf-8", "replace"))
        evidence: list[dict[str, Any]] = []

        week_text = self._find_week_text(source.raw_bytes)
        source_period = self._parse_period(week_text)
        if week_text:
            evidence.append({"id": "week-label", "type": "current_period_label", "quote": week_text, "location": "html"})

        day_panels = self._associate_panels(parser)
        days, menu_complete = self._parse_days(day_panels, evidence)
        structure_complete = (
            source.download_complete
            and len(parser.tabs) == len(WEEKDAYS)
            and set(day_panels) == set(WEEKDAYS)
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
            for record in days.values():
                if record["status"] == "open":
                    for category in record["categories"].values():
                        if category["state"] == "confirmed":
                            category["state"] = "not_confirmed"
                            category["coverage"] = "partial"
                            category.pop("items", None)
                            category["reason"] = (
                                "Menu structure found, but current ISO week and year were not verified."
                                if not freshness_verified
                                else "Menu extraction was incomplete, so category completeness was not established."
                            )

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
    def _find_week_text(raw: bytes) -> str | None:
        text = raw.decode("utf-8", "replace")
        match = re.search(r"Vecka\s+\d{1,2}(?:\s*[,/]?\s*\d{4})?", html.unescape(text), re.I)
        return _clean(match.group(0)) if match else None

    @staticmethod
    def _parse_period(week_text: str | None) -> dict[str, int] | None:
        if not week_text:
            return None
        match = re.search(r"Vecka\s+(\d{1,2})(?:\s*[,/]?\s*(\d{4}))?", week_text, re.I)
        if not match or not match.group(2):
            return None
        return {"iso_week": int(match.group(1)), "iso_year": int(match.group(2))}

    @staticmethod
    def _associate_panels(parser: _TabbedMenuParser) -> dict[str, list[tuple[str, str]]]:
        labels = {tab["controls"]: DAY_NAMES.get(tab["label"].casefold()) for tab in parser.tabs}
        return {
            day: parser.panels[panel_id]
            for panel_id, day in labels.items()
            if day in WEEKDAYS and panel_id in parser.panels
        }

    @staticmethod
    def _parse_days(
        day_panels: dict[str, list[tuple[str, str]]],
        evidence: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], bool]:
        days: dict[str, Any] = {}
        all_complete = len(day_panels) == len(WEEKDAYS)
        for day in WEEKDAYS:
            blocks = day_panels.get(day, [])
            if not blocks:
                days[day] = {
                    "status": "unknown",
                    "categories": {
                        category: {
                            "state": "not_confirmed",
                            "coverage": "unknown",
                            "reason": "Weekday panel was not found.",
                        }
                        for category in CATEGORIES
                    },
                }
                all_complete = False
                continue
            first_heading = blocks[0][1].casefold()
            if first_heading in {"stängt", "stängt!"}:
                evidence_id = f"{day}-closure"
                evidence.append({"id": evidence_id, "type": "explicit_closure", "quote": blocks[0][1], "location": "tabpanel"})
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

            categories: dict[str, Any] = {}
            for category_name in CATEGORIES:
                heading_indexes = [
                    index for index, (tag, text) in enumerate(blocks)
                    if tag in {"h1", "h2", "h3", "h4"} and text.casefold() == {
                        "meat": "kött",
                        "fish": "fisk",
                        "vegetarian": "vegetariskt",
                    }[category_name]
                ]
                item_text = None
                for heading_index in heading_indexes:
                    candidate = next(
                        (text for tag, text in blocks[heading_index + 1:] if tag == "p" and not PRICE_RE.fullmatch(text)),
                        None,
                    )
                    if candidate:
                        item_text = candidate
                        break
                if item_text:
                    evidence_id = f"{day}-{category_name}"
                    evidence.append({"id": evidence_id, "type": "menu_text", "quote": item_text, "location": "tabpanel"})
                    categories[category_name] = {
                        "state": "confirmed",
                        "coverage": "complete",
                        "items": [{"text_sv": item_text, "evidence_refs": [evidence_id]}],
                    }
                else:
                    categories[category_name] = {
                        "state": "not_confirmed",
                        "coverage": "partial",
                        "reason": "Category heading or complete dish text was not found in the weekday panel.",
                    }
                    all_complete = False
            days[day] = {"status": "open", "categories": categories}
        return days, all_complete
