"""Central restaurant registry loading and lifecycle operations."""

from __future__ import annotations

import json
import datetime as dt
from pathlib import Path
from typing import Any, Mapping


class RegistryError(ValueError):
    """Raised when the restaurant registry is invalid."""


REQUIRED_FIELDS = {"id", "name", "official_url", "enabled", "parser"}


def validate_registry(document: Mapping[str, Any]) -> None:
    if document.get("schema_version") != 1:
        raise RegistryError("registry schema_version must be 1")
    restaurants = document.get("restaurants")
    if not isinstance(restaurants, list):
        raise RegistryError("registry restaurants must be a list")
    ids: set[str] = set()
    for restaurant in restaurants:
        if not isinstance(restaurant, dict) or not REQUIRED_FIELDS.issubset(restaurant):
            raise RegistryError(f"restaurant must contain {sorted(REQUIRED_FIELDS)}")
        restaurant_id = restaurant["id"]
        if not isinstance(restaurant_id, str) or not restaurant_id:
            raise RegistryError("restaurant id must be a non-empty string")
        if restaurant_id in ids:
            raise RegistryError(f"duplicate restaurant id: {restaurant_id}")
        ids.add(restaurant_id)
        if not isinstance(restaurant["enabled"], bool):
            raise RegistryError(f"{restaurant_id}.enabled must be boolean")
        closures = restaurant.get("closure_periods", [])
        if not isinstance(closures, list):
            raise RegistryError(f"{restaurant_id}.closure_periods must be a list")
        for closure in closures:
            if not isinstance(closure, dict):
                raise RegistryError(f"{restaurant_id}.closure_periods entries must be objects")
            if not isinstance(closure.get("start_on"), str) or not isinstance(closure.get("end_on"), str):
                raise RegistryError(f"{restaurant_id}.closure_periods entries require start_on and end_on")
            if not isinstance(closure.get("reason"), str) or not closure["reason"]:
                raise RegistryError(f"{restaurant_id}.closure_periods entries require reason")
            try:
                start_on = dt.date.fromisoformat(closure["start_on"])
                end_on = dt.date.fromisoformat(closure["end_on"])
            except ValueError as exc:
                raise RegistryError(f"{restaurant_id}.closure_periods dates must be ISO dates") from exc
            if end_on < start_on:
                raise RegistryError(f"{restaurant_id}.closure_periods end_on precedes start_on")


def load_registry(path: Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    validate_registry(document)
    return document


def active_restaurants(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    validate_registry(document)
    return [restaurant for restaurant in document["restaurants"] if restaurant["enabled"]]


def add_restaurant(document: dict[str, Any], restaurant: Mapping[str, Any]) -> None:
    validate_registry(document)
    candidate = dict(restaurant)
    if not REQUIRED_FIELDS.issubset(candidate):
        raise RegistryError(f"restaurant must contain {sorted(REQUIRED_FIELDS)}")
    if any(item["id"] == candidate["id"] for item in document["restaurants"]):
        raise RegistryError(f"restaurant already exists: {candidate['id']}")
    document["restaurants"].append(candidate)
    validate_registry(document)


def set_enabled(document: dict[str, Any], restaurant_id: str, enabled: bool) -> None:
    validate_registry(document)
    for restaurant in document["restaurants"]:
        if restaurant["id"] == restaurant_id:
            restaurant["enabled"] = enabled
            return
    raise RegistryError(f"unknown restaurant: {restaurant_id}")


def remove_restaurant(document: dict[str, Any], restaurant_id: str) -> None:
    validate_registry(document)
    original_count = len(document["restaurants"])
    document["restaurants"] = [item for item in document["restaurants"] if item["id"] != restaurant_id]
    if len(document["restaurants"]) == original_count:
        raise RegistryError(f"unknown restaurant: {restaurant_id}")
