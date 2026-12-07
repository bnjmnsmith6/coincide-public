"""Provider registry. Optional backends stay dark until their env var is set."""

from __future__ import annotations

import os

from app.providers.base import CardDraft, PlaceQuery, dedupe
from app.providers.google_places import GooglePlacesProvider
from app.providers.osm import OsmProvider
from app.providers.ticketmaster import TicketmasterProvider


def live_providers_enabled() -> bool:
    return os.environ.get("COINCIDE_LIVE_PROVIDERS", "1") != "0"


def remote_providers(include_adult: bool = False) -> list:
    """Adult enrichment uses OpenStreetMap only.

    Google and Ticketmaster are general catalogs. Keeping them off the
    After dark deck avoids pulling venues outside the allowed list.
    """
    providers = []
    if not include_adult:
        if os.environ.get("GOOGLE_PLACES_API_KEY", "").strip():
            providers.append(GooglePlacesProvider())
        if os.environ.get("TICKETMASTER_API_KEY", "").strip():
            providers.append(TicketmasterProvider())
    if live_providers_enabled():
        providers.append(OsmProvider())
    return providers


def remote_provider_names(include_adult: bool = False) -> list[str]:
    return [provider.name for provider in remote_providers(include_adult)]


def fetch_remote(query: PlaceQuery) -> list[CardDraft]:
    cards: list[CardDraft] = []
    for provider in remote_providers(include_adult=query.include_adult):
        try:
            cards.extend(provider.fetch(query))
        except Exception as exc:  # noqa: BLE001 — a provider must not sink the deck
            print(f"provider {getattr(provider, 'name', '?')} failed: {type(exc).__name__}")
    return dedupe(cards)
