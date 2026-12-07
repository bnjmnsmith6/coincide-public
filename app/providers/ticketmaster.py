"""Optional Ticketmaster Discovery events.

Used only when TICKETMASTER_API_KEY is set. Age-restricted events are
skipped so they do not land in the general deck.
"""

from __future__ import annotations

import os
from datetime import date, datetime, time, timezone

import httpx

from app.providers.base import CardDraft, PlaceQuery, city_label


class TicketmasterProvider:
    name = "ticketmaster"

    def fetch(self, query: PlaceQuery) -> list[CardDraft]:
        key = os.environ.get("TICKETMASTER_API_KEY", "").strip()
        if not key or query.include_adult:
            return []
        params = {
            "apikey": key,
            "city": city_label(query.destination),
            "startDateTime": _stamp(query.start_date, start=True),
            "endDateTime": _stamp(query.end_date, start=False),
            "size": 12,
            "sort": "date,asc",
            "classificationName": "music,arts,theatre,film,sports",
        }
        try:
            response = httpx.get(
                "https://app.ticketmaster.com/discovery/v2/events.json",
                params=params,
                timeout=12.0,
            )
        except httpx.HTTPError:
            return []
        if response.status_code != 200:
            return []
        events = ((response.json().get("_embedded") or {}).get("events")) or []
        cards = []
        for event in events:
            if (event.get("ageRestrictions") or {}).get("legalAgeEnforced"):
                continue
            title = (event.get("name") or "").strip()
            event_id = event.get("id")
            if not title or not event_id:
                continue
            venue = ((event.get("_embedded") or {}).get("venues") or [{}])[0]
            address = _venue_address(venue)
            images = event.get("images") or []
            image = next((img.get("url") for img in images if str(img.get("url", "")).startswith("https://")), None)
            info = (event.get("info") or event.get("pleaseNote") or "").strip()
            when = ((event.get("dates") or {}).get("start") or {}).get("localDate")
            description = info[:220] if info else f"A listed event{f' on {when}' if when else ''}."
            lat = _float(((venue.get("location") or {}).get("latitude")))
            lon = _float(((venue.get("location") or {}).get("longitude")))
            cards.append(
                CardDraft(
                    title=title[:80],
                    category="event",
                    description=description,
                    source="ticketmaster",
                    external_key=f"ticketmaster:{event_id}",
                    image_url=image,
                    address=address,
                    map_url=event.get("url"),
                    lat=lat,
                    lon=lon,
                )
            )
        return cards


def _stamp(day: date, start: bool) -> str:
    clock = time.min if start else time(23, 59, 59)
    return datetime.combine(day, clock, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _venue_address(venue: dict) -> str | None:
    addr = venue.get("address") or {}
    line = addr.get("line1")
    city = (venue.get("city") or {}).get("name")
    parts = [part for part in (venue.get("name"), line, city) if part]
    return ", ".join(parts) or None


def _float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
