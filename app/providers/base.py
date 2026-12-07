"""Pluggable place providers.

A provider turns a destination and a date range into card drafts.
The app always merges a seeded deck so a trip works with zero API keys.
Live providers (OpenStreetMap, and optionally Google Places and Ticketmaster)
are skipped when they are disabled or unconfigured.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol


CATEGORIES = ("activity", "food", "spot", "event", "after_dark")


@dataclass
class PlaceQuery:
    destination: str
    start_date: date
    end_date: date
    lat: float | None = None
    lon: float | None = None
    include_adult: bool = False
    public_only: bool = False


@dataclass
class CardDraft:
    title: str
    category: str
    description: str
    source: str
    external_key: str
    is_adult: bool = False
    image_url: str | None = None
    address: str | None = None
    map_url: str | None = None
    lat: float | None = None
    lon: float | None = None
    subtype: str | None = None

    def __post_init__(self) -> None:
        if self.category not in CATEGORIES:
            raise ValueError(f"Unknown category {self.category}")
        if self.category == "after_dark":
            self.is_adult = True
        if self.is_adult:
            # Adult cards stay illustration-only. Never pass a photo through.
            self.image_url = None


class PlaceProvider(Protocol):
    name: str

    def fetch(self, query: PlaceQuery) -> list[CardDraft]:
        """Return zero or more cards. Raise only on programmer error.

        Network providers should catch their own failures and return [].
        """


def city_label(destination: str) -> str:
    return destination.split(",")[0].strip() or destination.strip()


def dedupe(drafts: list[CardDraft]) -> list[CardDraft]:
    seen_keys: set[str] = set()
    seen_titles: set[tuple[str, str]] = set()
    kept: list[CardDraft] = []
    for draft in drafts:
        key = draft.external_key
        title_key = (draft.category, " ".join(draft.title.casefold().split()))
        if key in seen_keys or title_key in seen_titles:
            continue
        seen_keys.add(key)
        seen_titles.add(title_key)
        kept.append(draft)
    return kept
