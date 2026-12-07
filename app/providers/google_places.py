"""Optional Google Places (New) text search.

Used only when GOOGLE_PLACES_API_KEY is set. Photo URLs are omitted because
the Places photo endpoint needs the API key, and that key must not reach
the browser.
"""

from __future__ import annotations

import os

import httpx

from app.providers.base import CardDraft, PlaceQuery, city_label

_QUERIES = (
    ("food", "restaurants in {city}"),
    ("activity", "things to do in {city}"),
    ("spot", "landmarks and viewpoints in {city}"),
    ("event", "live music and shows in {city}"),
)


class GooglePlacesProvider:
    name = "google_places"

    def fetch(self, query: PlaceQuery) -> list[CardDraft]:
        key = os.environ.get("GOOGLE_PLACES_API_KEY", "").strip()
        if not key or query.include_adult:
            return []
        city = city_label(query.destination)
        cards: list[CardDraft] = []
        try:
            with httpx.Client(timeout=12.0) as http:
                for category, template in _QUERIES:
                    cards.extend(self._search(http, key, category, template.format(city=city), query))
        except httpx.HTTPError:
            return cards
        return cards

    def _search(
        self,
        http: httpx.Client,
        key: str,
        category: str,
        text: str,
        query: PlaceQuery,
    ) -> list[CardDraft]:
        body: dict = {"textQuery": text, "maxResultCount": 5}
        if query.lat is not None and query.lon is not None:
            body["locationBias"] = {
                "circle": {
                    "center": {"latitude": query.lat, "longitude": query.lon},
                    "radius": 8000.0,
                }
            }
        response = http.post(
            "https://places.googleapis.com/v1/places:searchText",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": key,
                "X-Goog-FieldMask": (
                    "places.id,places.displayName,places.formattedAddress,"
                    "places.location,places.googleMapsUri,places.editorialSummary"
                ),
            },
            json=body,
        )
        if response.status_code != 200:
            return []
        payload = response.json()
        cards = []
        for place in payload.get("places") or []:
            title = ((place.get("displayName") or {}).get("text") or "").strip()
            place_id = place.get("id")
            if not title or not place_id:
                continue
            summary = ((place.get("editorialSummary") or {}).get("text") or "").strip()
            location = place.get("location") or {}
            lat = location.get("latitude")
            lon = location.get("longitude")
            cards.append(
                CardDraft(
                    title=title[:80],
                    category=category,
                    description=summary[:220] or f"A {category} pick in {text}.",
                    source="google_places",
                    external_key=f"google:{place_id}",
                    address=place.get("formattedAddress"),
                    map_url=place.get("googleMapsUri"),
                    lat=float(lat) if lat is not None else None,
                    lon=float(lon) if lon is not None else None,
                )
            )
        return cards
