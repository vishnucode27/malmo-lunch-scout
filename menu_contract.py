"""Version 2 menu contract construction and strict validation."""

from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any, Mapping


CATEGORIES = ("meat", "fish", "vegetarian")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri")
CATEGORY_STATES = ("confirmed", "not_offered", "absent", "not_confirmed", "unavailable")
DAY_STATES = ("open", "closed", "unknown")
FRESHNESS_FAILURE_REASONS = (
    "missing_iso_period",
    "previous_period",
    "wrong_period",
    "incomplete_source",
    "source_unavailable",
    "holiday_closure",
)
CLOSURE_ORIGINS = ("official_source", "configured_registry")
WEEKLY_CATEGORIES = ("vegetarian",)


class ContractError(ValueError):
    """Raised when menu data does not satisfy the version 2 contract."""


def sha256_bytes(raw: bytes) -> str:
    """Return the SHA-256 digest of raw downloaded response bytes."""

    return hashlib.sha256(raw).hexdigest()


def iso_period(value: dt.date | dt.datetime) -> dict[str, Any]:
    """Return the Stockholm-local ISO period for a date or datetime."""

    date = value.date() if isinstance(value, dt.datetime) else value
    iso = date.isocalendar()
    starts_on = date - dt.timedelta(days=date.weekday())
    return {
        "iso_year": iso.year,
        "iso_week": iso.week,
        "starts_on": starts_on.isoformat(),
        "ends_on": (starts_on + dt.timedelta(days=6)).isoformat(),
    }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def _is_mapping(value: Any) -> bool:
    return isinstance(value, Mapping)


def _validate_period(period: Any, path: str) -> None:
    _require(_is_mapping(period), f"{path} must be an object")
    year = period.get("iso_year")
    week = period.get("iso_week")
    _require(isinstance(year, int) and not isinstance(year, bool), f"{path}.iso_year must be an integer")
    _require(isinstance(week, int) and 1 <= week <= 53, f"{path}.iso_week must be 1..53")


def _validate_item(item: Any, path: str) -> None:
    _require(_is_mapping(item), f"{path} must be an object")
    _require(isinstance(item.get("text_sv"), str) and item["text_sv"].strip(), f"{path}.text_sv is required")
    refs = item.get("evidence_refs", [])
    _require(isinstance(refs, list) and all(isinstance(ref, str) for ref in refs), f"{path}.evidence_refs must be strings")


def _validate_category(category: Any, path: str, *, current_verified: bool, day_open: bool) -> None:
    _require(_is_mapping(category), f"{path} must be an object")
    state = category.get("state")
    _require(state in CATEGORY_STATES, f"{path}.state is invalid")
    coverage = category.get("coverage")
    if coverage is not None:
        _require(coverage in ("complete", "partial", "unknown"), f"{path}.coverage is invalid")

    items = category.get("items", [])
    _require(isinstance(items, list), f"{path}.items must be a list")
    for index, item in enumerate(items):
        _validate_item(item, f"{path}.items[{index}]")

    if state == "confirmed":
        _require(current_verified and day_open, f"{path}: confirmed requires verified current open day")
        _require(coverage == "complete", f"{path}: confirmed requires complete coverage")
        _require(bool(items), f"{path}: confirmed requires an item")
    elif state == "absent":
        _require(current_verified and day_open, f"{path}: absent requires verified current open day")
        _require(coverage == "complete", f"{path}: absent requires complete coverage")
        _require(not items, f"{path}: absent cannot contain items")
        _require(category.get("evidence_refs"), f"{path}: absent requires evidence_refs")
    elif state in ("not_offered", "not_confirmed", "unavailable"):
        _require(not items, f"{path}: {state} cannot contain displayable items")

    if state == "not_offered":
        _require(category.get("evidence_refs"), f"{path}: not_offered requires evidence_refs")
    if state == "not_confirmed":
        _require(category.get("reason"), f"{path}: not_confirmed requires reason")

    unclassified = category.get("unclassified_items", [])
    _require(isinstance(unclassified, list), f"{path}.unclassified_items must be a list")
    for index, item in enumerate(unclassified):
        _validate_item(item, f"{path}.unclassified_items[{index}]")


def _validate_weekly_category(category: Any, path: str, *, current_verified: bool) -> None:
    _require(_is_mapping(category), f"{path} must be an object")
    _require(category.get("scope") == "week", f"{path}.scope must be week")
    state = category.get("state")
    _require(state in CATEGORY_STATES, f"{path}.state is invalid")
    coverage = category.get("coverage")
    _require(coverage in ("complete", "partial", "unknown"), f"{path}.coverage is invalid")
    applies_to = category.get("applies_to")
    _require(
        isinstance(applies_to, list)
        and bool(applies_to)
        and len(applies_to) == len(set(applies_to))
        and all(day in WEEKDAYS for day in applies_to),
        f"{path}.applies_to must contain unique weekdays",
    )
    items = category.get("items", [])
    _require(isinstance(items, list), f"{path}.items must be a list")
    for index, item in enumerate(items):
        _validate_item(item, f"{path}.items[{index}]")
    if state == "confirmed":
        _require(current_verified, f"{path}: confirmed requires verified current data")
        _require(coverage == "complete" and bool(items), f"{path}: confirmed requires complete items")
    elif state == "absent":
        _require(current_verified and coverage == "complete" and not items, f"{path}: absent requires verified complete coverage")
        _require(category.get("evidence_refs"), f"{path}: absent requires evidence_refs")
    elif state in ("not_offered", "not_confirmed", "unavailable"):
        _require(not items, f"{path}: {state} cannot contain displayable items")
    if state == "not_offered":
        _require(category.get("evidence_refs"), f"{path}: not_offered requires evidence_refs")
    if state == "not_confirmed":
        _require(category.get("reason"), f"{path}: not_confirmed requires reason")


def _validate_closure(closure: Any, path: str) -> None:
    _require(_is_mapping(closure), f"{path} must be an object")
    _require(closure.get("origin") in CLOSURE_ORIGINS, f"{path}.origin is invalid")
    _require(isinstance(closure.get("reason"), str) and closure["reason"], f"{path}.reason is required")
    refs = closure.get("evidence_refs", [])
    _require(isinstance(refs, list) and all(isinstance(ref, str) for ref in refs), f"{path}.evidence_refs must be strings")


def freshness_failure_reason(
    source_period: Mapping[str, Any] | None,
    current_period: Mapping[str, Any],
    *,
    structure_complete: bool,
    holiday_closure: bool = False,
) -> str:
    """Return the conservative reason a retrieved menu is not current."""

    if holiday_closure:
        return "holiday_closure"
    if not structure_complete:
        return "incomplete_source"
    if not source_period:
        return "missing_iso_period"
    source_key = (source_period.get("iso_year"), source_period.get("iso_week"))
    current_key = (current_period.get("iso_year"), current_period.get("iso_week"))
    if source_key < current_key:
        return "previous_period"
    return "wrong_period"


def effective_category_for_day(current: Mapping[str, Any], day: str, category_name: str) -> Mapping[str, Any] | None:
    """Resolve a safe category for one day, with daily data taking precedence.

    Closed days and unverified current data never return displayable category data.
    A confirmed daily vegetarian category wins over a confirmed weekly category;
    an explicit daily absence can use the verified weekly fallback.
    """

    if category_name not in CATEGORIES or day not in WEEKDAYS:
        return None
    freshness = current.get("freshness", {})
    if not isinstance(freshness, Mapping) or freshness.get("verified") is not True:
        return None
    day_record = current.get("days", {}).get(day, {})
    if not isinstance(day_record, Mapping) or day_record.get("status") != "open":
        return None
    daily_categories = day_record.get("categories", {})
    daily = daily_categories.get(category_name) if isinstance(daily_categories, Mapping) else None
    if isinstance(daily, Mapping):
        if daily.get("state") == "confirmed":
            return daily
        if daily.get("state") in {"not_offered", "not_confirmed", "unavailable"}:
            return None
    weekly_categories = current.get("weekly_categories", {})
    weekly = weekly_categories.get(category_name) if isinstance(weekly_categories, Mapping) else None
    if isinstance(weekly, Mapping) and weekly.get("state") == "confirmed" and day in weekly.get("applies_to", []):
        return weekly
    return daily if isinstance(daily, Mapping) and daily.get("state") == "absent" else None


def _validate_current(current: Any, path: str, root_period: Mapping[str, Any]) -> None:
    _require(_is_mapping(current), f"{path} must be an object")
    freshness = current.get("freshness")
    _require(_is_mapping(freshness), f"{path}.freshness must be an object")
    verified = freshness.get("verified") is True
    if verified:
        _require(freshness.get("failure_reason") is None, f"{path}.failure_reason must be absent when verified")
        _validate_period(freshness, f"{path}.freshness")
        _require(freshness["iso_year"] == root_period["iso_year"], f"{path}: ISO year does not match root period")
        _require(freshness["iso_week"] == root_period["iso_week"], f"{path}: ISO week does not match root period")
        _require(freshness.get("method") in {
            "explicit_iso_week_and_year",
            "explicit_date_range",
            "restaurant_specific_rule",
        }, f"{path}: invalid freshness method")
    else:
        failure_reason = freshness.get("failure_reason")
        if failure_reason is not None:
            _require(failure_reason in FRESHNESS_FAILURE_REASONS, f"{path}.failure_reason is invalid")

    days = current.get("days")
    _require(_is_mapping(days), f"{path}.days must be an object")
    for day, record in days.items():
        _require(day in WEEKDAYS, f"{path}.days has invalid weekday {day}")
        _require(_is_mapping(record), f"{path}.days.{day} must be an object")
        day_state = record.get("status")
        _require(day_state in DAY_STATES, f"{path}.days.{day}.status is invalid")
        if day_state == "closed":
            _require(record.get("reason"), f"{path}.days.{day}: closed requires reason")
            _require("categories" not in record, f"{path}.days.{day}: closed day cannot have categories")
            if "closure" in record:
                _validate_closure(record["closure"], f"{path}.days.{day}.closure")
            continue
        categories = record.get("categories")
        _require(_is_mapping(categories), f"{path}.days.{day}.categories must be an object")
        _require(set(categories) == set(CATEGORIES), f"{path}.days.{day} must contain all categories")
        for category_name in CATEGORIES:
            _validate_category(
                categories[category_name],
                f"{path}.days.{day}.categories.{category_name}",
                current_verified=verified,
                day_open=day_state == "open",
            )

    weekly_categories = current.get("weekly_categories", {})
    _require(_is_mapping(weekly_categories), f"{path}.weekly_categories must be an object")
    for category_name, category in weekly_categories.items():
        _require(category_name in WEEKLY_CATEGORIES, f"{path}.weekly_categories has invalid category {category_name}")
        _validate_weekly_category(category, f"{path}.weekly_categories.{category_name}", current_verified=verified)


def validate_document(document: Mapping[str, Any]) -> None:
    """Validate the complete version 2 menu document or raise ContractError."""

    _require(_is_mapping(document), "document must be an object")
    _require(document.get("schema_version") == 2, "schema_version must be 2")
    root_period = document.get("current_period")
    _validate_period(root_period, "current_period")
    _require(document.get("timezone") == "Europe/Stockholm", "timezone must be Europe/Stockholm")
    _require(document.get("category_order") == list(CATEGORIES), "category_order is invalid")
    restaurants = document.get("restaurants")
    _require(isinstance(restaurants, list), "restaurants must be a list")
    ids: set[str] = set()
    for index, restaurant in enumerate(restaurants):
        path = f"restaurants[{index}]"
        _require(_is_mapping(restaurant), f"{path} must be an object")
        restaurant_id = restaurant.get("restaurant_id")
        _require(isinstance(restaurant_id, str) and restaurant_id, f"{path}.restaurant_id is required")
        _require(restaurant_id not in ids, f"duplicate restaurant_id: {restaurant_id}")
        ids.add(restaurant_id)
        source = restaurant.get("source")
        _require(_is_mapping(source), f"{path}.source is required")
        _require(isinstance(source.get("url"), str) and source["url"], f"{path}.source.url is required")
        _require(isinstance(source.get("retrieved_at"), str) and source["retrieved_at"], f"{path}.source.retrieved_at is required")
        _require(source.get("status") in ("success", "unavailable"), f"{path}.source.status is invalid")
        _require(source.get("coverage") in ("complete", "partial", "unknown"), f"{path}.source.coverage is invalid")
        _require(isinstance(source.get("evidence"), list), f"{path}.source.evidence must be a list")
        if source.get("status") == "success":
            _require(isinstance(source.get("content_type"), str) and source["content_type"], f"{path}.source.content_type is required")
            digest = source.get("content_sha256")
            _require(isinstance(digest, str) and len(digest) == 64 and all(char in "0123456789abcdef" for char in digest), f"{path}.source.content_sha256 is invalid")
            _require(isinstance(source.get("parser_version"), str) and source["parser_version"], f"{path}.source.parser_version is required")
        else:
            _require(source.get("content_sha256") is None, f"{path}.source.content_sha256 must be null when unavailable")
        _validate_current(restaurant.get("current"), f"{path}.current", root_period)

        diagnostics = restaurant.get("diagnostics", {})
        _require(_is_mapping(diagnostics), f"{path}.diagnostics must be an object")
        previous = diagnostics.get("last_known_good")
        if previous is not None:
            _require(_is_mapping(previous), f"{path}.diagnostics.last_known_good must be an object or null")
            _validate_period(previous.get("validity"), f"{path}.diagnostics.last_known_good.validity")
            _require(
                (previous["validity"]["iso_year"], previous["validity"]["iso_week"])
                != (root_period["iso_year"], root_period["iso_week"]),
                f"{path}.diagnostics.last_known_good must be a previous period",
            )
