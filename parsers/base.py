"""Common parser interface shared by all restaurant adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class SourceDocument:
    url: str
    raw_bytes: bytes
    retrieved_at: str
    content_type: str
    http_status: int
    download_complete: bool = True


@dataclass(frozen=True)
class ParserContext:
    current_period: Mapping[str, Any]
    restaurant_id: str
    official_url: str


class MenuParser(ABC):
    """Parser contract: source bytes in, version 2 restaurant data out."""

    parser_version = "base-v1"

    @abstractmethod
    def parse(self, source: SourceDocument, context: ParserContext) -> dict[str, Any]:
        """Parse one source into a version 2 restaurant record."""

