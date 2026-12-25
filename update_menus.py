"""Registry-driven version 2 menu collector."""

from __future__ import annotations

import datetime as dt
import json
import urllib.error
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

from menu_contract import CATEGORIES, WEEKDAYS, validate_document
from parsers import MiaMariasParser, P2Parser, ParserContext, SourceDocument, UbåtshallenParser, VarvParser
from registry import active_restaurants, load_registry


ROOT = Path(__file__).resolve().parent
PARSERS = {"miamarias_html": MiaMariasParser(), "p2_html": P2Parser(), "varv_html": VarvParser(), "ubatshallen_html": UbåtshallenParser()}


def fetch(url: str, now: dt.datetime) -> SourceDocument:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; LunchScout/2.0)"},
    )
    with urllib.request.urlopen(request, timeout=18) as response:
        max_bytes = 700000
        raw = response.read(max_bytes + 1)
        download_complete = len(raw) <= max_bytes
        raw = raw[:max_bytes]
        return SourceDocument(
            url=url,
            raw_bytes=raw,
            retrieved_at=now.isoformat(timespec="minutes"),
            content_type=response.headers.get("Content-Type", "application/octet-stream").split(";", 1)[0].strip(),
            http_status=getattr(response, "status", 200),
            download_complete=download_complete,
        )


def unavailable_record(restaurant: dict, now: dt.datetime, reason: str) -> dict:
    return {
        "restaurant_id": restaurant["id"],
        "source": {
            "url": restaurant["official_url"],
            "retrieved_at": now.isoformat(timespec="minutes"),
            "status": "unavailable",
            "error": reason,
            "content_type": None,
            "content_sha256": None,
            "parser_version": restaurant["parser"],
            "coverage": "unknown",
            "evidence": [],
        },
        "current": {
            "freshness": {"verified": False, "failure_reason": "source_unavailable"},
            "days": {
                day: {
                    "status": "unknown",
                    "categories": {category: {"state": "unavailable"} for category in CATEGORIES},
                }
                for day in WEEKDAYS
            },
        },
        "diagnostics": {"last_known_good": None},
    }


def current_period(now: dt.datetime) -> dict[str, object]:
    iso = now.date().isocalendar()
    starts_on = now.date() - dt.timedelta(days=now.weekday())
    return {
        "iso_year": iso.year,
        "iso_week": iso.week,
        "starts_on": starts_on.isoformat(),
        "ends_on": (starts_on + dt.timedelta(days=6)).isoformat(),
    }


def previous_verified_data(previous: dict | None, period: dict[str, object]) -> dict | None:
    """Return only the latest prior verified period for diagnostics."""
    if not previous:
        return None
    current = previous.get("current", {})
    freshness = current.get("freshness", {}) if isinstance(current, dict) else {}
    if freshness.get("verified") is True:
        validity = {
            "iso_year": freshness.get("iso_year"),
            "iso_week": freshness.get("iso_week"),
        }
        if (validity["iso_year"], validity["iso_week"]) != (period["iso_year"], period["iso_week"]):
            return {"validity": validity, "source": previous.get("source"), "current": current}
    diagnostics = previous.get("diagnostics", {})
    return diagnostics.get("last_known_good") if isinstance(diagnostics, dict) else None


def apply_configured_closures(record: dict, restaurant: dict, period: dict[str, object]) -> dict:
    """Apply configured closures for this week without treating end dates as reopening evidence."""
    week_start = dt.date.fromisoformat(str(period["starts_on"]))
    for closure in restaurant.get("closure_periods", []):
        start_on = dt.date.fromisoformat(closure["start_on"])
        end_on = dt.date.fromisoformat(closure["end_on"])
        for offset, day in enumerate(WEEKDAYS):
            day_date = week_start + dt.timedelta(days=offset)
            if start_on <= day_date <= end_on:
                existing = record["current"]["days"].get(day, {})
                if existing.get("status") == "closed" and existing.get("closure", {}).get("origin") == "official_source":
                    continue
                record["current"]["days"][day] = {
                    "status": "closed",
                    "reason": f"configured_closure:{closure['reason']}",
                    "closure": {
                        "origin": "configured_registry",
                        "reason": closure["reason"],
                        "evidence_refs": [],
                    },
                }
    return record


def main() -> None:
    now = dt.datetime.now(ZoneInfo("Europe/Stockholm"))
    period = current_period(now)
    registry = load_registry(ROOT / "restaurants.json")
    old_document = {}
    old_path = ROOT / "menus.json"
    if old_path.exists():
        try:
            candidate = json.loads(old_path.read_text(encoding="utf-8"))
            if candidate.get("schema_version") == 2:
                old_document = candidate
        except (json.JSONDecodeError, AttributeError):
            old_document = {}
    old_by_id = {item.get("restaurant_id"): item for item in old_document.get("restaurants", [])}
    result = {
        "schema_version": 2,
        "generated_at": now.isoformat(timespec="minutes"),
        "timezone": "Europe/Stockholm",
        "current_period": period,
        "category_order": list(CATEGORIES),
        "restaurants": [],
    }

    for restaurant in active_restaurants(registry):
        parser = PARSERS.get(restaurant["parser"])
        if parser is None:
            parsed = unavailable_record(restaurant, now, "parser_not_implemented")
            parsed["diagnostics"]["last_known_good"] = previous_verified_data(old_by_id.get(restaurant["id"]), period)
            parsed = apply_configured_closures(parsed, restaurant, period)
            result["restaurants"].append(parsed)
            continue
        try:
            source = fetch(restaurant["official_url"], now)
            parsed = parser.parse(source, ParserContext(period, restaurant["id"], restaurant["official_url"]))
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            parsed = unavailable_record(restaurant, now, type(exc).__name__)
        parsed = apply_configured_closures(parsed, restaurant, period)
        parsed["diagnostics"]["last_known_good"] = previous_verified_data(old_by_id.get(restaurant["id"]), period)
        result["restaurants"].append(parsed)

    validate_document(result)
    (ROOT / "menus.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {now.isoformat(timespec='minutes')}; restaurants: {len(result['restaurants'])}")


if __name__ == "__main__":
    main()
