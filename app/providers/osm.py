"""OpenStreetMap places via Nominatim (geocoding) and Overpass (POIs).

No API key. Be polite: one geocode per destination, cached, with a named
User-Agent. Failures return an empty list so the seeded deck still works.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from typing import Callable

import httpx

from app.adult import ADULT_BLURBS, classify_adult_tags, screen_adult_place
from app.providers.base import CardDraft, PlaceQuery, city_label

USER_AGENT = "Coincide/0.1 (group trip planner MVP; educational)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
# overpass-api.de often times out from this environment. Try a mirror that
# answers, then the others, and keep going when one returns an error page.
# Ordered by what answers reliably here. The official instance often hangs.
# maps.mail.ru has been the mirror that actually returns JSON here.
# Keep the queries small (`out center N`) so a busy mirror can finish.
OVERPASS_ENDPOINTS = (
    ("https://maps.mail.ru/osm/tools/overpass/api/interpreter", 12.0),
    ("https://overpass.kumi.systems/api/interpreter", 12.0),
    ("https://overpass-api.de/api/interpreter", 10.0),
)

_CHAIN_NAMES = {
    "starbucks",
    "mcdonald's",
    "mcdonalds",
    "subway",
    "dunkin",
    "dunkin'",
    "burger king",
    "taco bell",
    "wendy’s",
    "wendys",
    "kfc",
}

_PUBLIC_SELECTORS = (
    'nwr["amenity"="restaurant"](around:2000,{lat},{lon})',
    'nwr["amenity"="cafe"](around:2000,{lat},{lon})',
    'nwr["tourism"="museum"](around:6000,{lat},{lon})',
    'nwr["tourism"="attraction"](around:6000,{lat},{lon})',
    'nwr["leisure"="park"](around:4500,{lat},{lon})',
    'nwr["tourism"="viewpoint"](around:8000,{lat},{lon})',
    'nwr["tourism"="gallery"](around:6000,{lat},{lon})',
    'nwr["amenity"="theatre"](around:8000,{lat},{lon})',
    'nwr["amenity"="arts_centre"](around:8000,{lat},{lon})',
    'nwr["amenity"="marketplace"](around:8000,{lat},{lon})',
)

_ADULT_SELECTORS = (
    'nwr["leisure"="spa"](around:8000,{lat},{lon})',
    'nwr["amenity"="spa"](around:8000,{lat},{lon})',
    'nwr["shop"="massage"](around:10000,{lat},{lon})',
    'nwr["shop"="lingerie"](around:12000,{lat},{lon})',
    'nwr["shop"="erotic"](around:12000,{lat},{lon})',
    'nwr["shop"="adult"](around:12000,{lat},{lon})',
    'nwr["tourism"="hotel"]["hot_tub"="yes"](around:12000,{lat},{lon})',
    'nwr["tourism"="hotel"]["sauna"="yes"](around:12000,{lat},{lon})',
    'nwr["tourism"~"hotel|guest_house|apartment"]["name"~"jacuzzi|hot tub|hot-tub",i](around:12000,{lat},{lon})',
    'nwr["amenity"="bar"]["cocktail"="yes"](around:8000,{lat},{lon})',
    'nwr["amenity"="bar"]["name"~"cocktail|speakeasy",i](around:8000,{lat},{lon})',
    'nwr["amenity"="theatre"]["name"~"burlesque|cabaret|comedy",i](around:12000,{lat},{lon})',
    'nwr["tourism"="chalet"](around:15000,{lat},{lon})',
    'nwr["tourism"~"guest_house|hotel|apartment|chalet"]["name"~"cabin",i](around:15000,{lat},{lon})',
)

_CAPS = {"food": 6, "activity": 6, "spot": 6, "event": 6, "after_dark": 10}


class OsmProvider:
    name = "osm"

    def __init__(self, client: httpx.Client | None = None, sleeper: Callable[[float], None] = time.sleep):
        self._client = client
        self._sleeper = sleeper

    def fetch(self, query: PlaceQuery) -> list[CardDraft]:
        lat, lon = query.lat, query.lon
        if lat is None or lon is None:
            found = geocode(query.destination, client=self._client, sleeper=self._sleeper)
            if not found:
                return []
            lat, lon = found
            query.lat, query.lon = lat, lon
        cards: list[CardDraft] = []
        if not query.include_adult:
            cards.extend(self._public(lat, lon, query.destination))
        else:
            cards.extend(self._adult(lat, lon, query.destination))
        return cards

    def _public(self, lat: float, lon: float, destination: str) -> list[CardDraft]:
        elements = self._collect([_food_query(lat, lon), _places_query(lat, lon)])
        cards = _cap(_elements_to_public(elements, destination))
        cards.extend(_nominatim_fill(destination, cards, lat, lon))
        return _cap(cards)

    def _adult(self, lat: float, lon: float, destination: str) -> list[CardDraft]:
        elements = self._collect([_adult_query(lat, lon)])
        cards = _cap(_elements_to_adult(elements, destination), cap=8)
        cards.extend(_nominatim_adult(destination, cards, lat, lon))
        return _cap(cards, cap=8)

    def _collect(self, queries: list[str]) -> list[dict]:
        """Run the queries on the first mirror that returns JSON.

        A later query failing still keeps elements from the queries that worked.
        """
        client = self._client or httpx.Client(headers={"User-Agent": USER_AGENT})
        close = self._client is None
        try:
            for endpoint, budget in OVERPASS_ENDPOINTS:
                batch: list[dict] = []
                worked = False
                for query in queries:
                    elements = _post_overpass(client, endpoint, query, budget)
                    if elements is None:
                        break
                    worked = True
                    batch.extend(elements)
                if worked:
                    return batch
            return []
        finally:
            if close:
                client.close()


_rate_lock = threading.Lock()
_next_nominatim = 0.0

_NOMINATIM_PUBLIC = (
    ("food", "restaurant in {city}", 4),
    ("food", "cafe in {city}", 2),
    ("activity", "museum in {city}", 4),
    ("activity", "park in {city}", 2),
    ("spot", "viewpoint in {city}", 2),
    ("spot", "gallery in {city}", 2),
    ("event", "theatre in {city}", 3),
    ("event", "marketplace in {city}", 2),
)

_NOMINATIM_ADULT = (
    ("spa", "spa in {city}"),
    ("spa", "massage in {city}"),
    ("boutique", "lingerie shop in {city}"),
    ("cocktail", "cocktail bar in {city}"),
    ("show", "comedy club in {city}"),
    ("hot_tub", "hotel jacuzzi in {city}"),
    ("cabin", "cabin rental near {city}"),
)

_PLACE_TYPES = {
    "restaurant",
    "cafe",
    "fast_food",
    "museum",
    "park",
    "viewpoint",
    "gallery",
    "theatre",
    "marketplace",
    "arts_centre",
    "attraction",
    "spa",
    "bar",
    "pub",
    "hotel",
    "guest_house",
    "chalet",
    "clothes",
    "massage",
    "nightclub",
    "cinema",
}


def _throttle_nominatim() -> None:
    global _next_nominatim
    with _rate_lock:
        now = time.time()
        if now < _next_nominatim:
            time.sleep(_next_nominatim - now)
        _next_nominatim = time.time() + 1.05


def geocode(
    destination: str,
    conn: sqlite3.Connection | None = None,
    client: httpx.Client | None = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> tuple[float, float] | None:
    key = " ".join(destination.strip().casefold().split())
    if not key:
        return None
    if conn is not None:
        row = conn.execute("SELECT lat, lon FROM geocodes WHERE query = ?", (key,)).fetchone()
        if row and row["lat"] is not None:
            return float(row["lat"]), float(row["lon"])
    own = client is None
    http = client or httpx.Client(timeout=12.0, headers={"User-Agent": USER_AGENT})
    try:
        point = _nominatim(http, destination, sleeper)
    finally:
        if own:
            http.close()
    if point and conn is not None:
        conn.execute(
            "INSERT OR REPLACE INTO geocodes (query, lat, lon, label) VALUES (?, ?, ?, ?)",
            (key, point[0], point[1], destination.strip()),
        )
        conn.commit()
    return point


def _nominatim(http: httpx.Client, destination: str, sleeper: Callable[[float], None]) -> tuple[float, float] | None:
    _throttle_nominatim()
    params = {"q": destination, "format": "jsonv2", "limit": 1}
    for attempt in range(2):
        try:
            response = http.get(NOMINATIM, params=params)
        except httpx.HTTPError:
            return None
        if response.status_code == 429 or response.status_code >= 500:
            sleeper(1.1)
            continue
        if response.status_code != 200:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        if not payload:
            return None
        try:
            return float(payload[0]["lat"]), float(payload[0]["lon"])
        except (KeyError, TypeError, ValueError):
            return None
        finally:
            if attempt == 0:
                pass
    return None


def _bounded(selectors: tuple[str, ...], lat: float, lon: float, limit: int) -> str:
    point = {"lat": f"{lat:.5f}", "lon": f"{lon:.5f}"}
    body = ";\n".join(selector.format(**point) for selector in selectors)
    return f"[out:json][timeout:18];\n(\n{body};\n);\nout center {limit};"


def _food_query(lat: float, lon: float) -> str:
    selectors = tuple(item for item in _PUBLIC_SELECTORS if "amenity" in item and ("restaurant" in item or "cafe" in item))
    return _bounded(selectors, lat, lon, 12)


def _places_query(lat: float, lon: float) -> str:
    selectors = tuple(item for item in _PUBLIC_SELECTORS if item not in _food_selectors())
    return _bounded(selectors, lat, lon, 24)


def _food_selectors() -> tuple[str, ...]:
    return tuple(item for item in _PUBLIC_SELECTORS if "restaurant" in item or 'amenity"="cafe"' in item)


def _adult_query(lat: float, lon: float) -> str:
    return _bounded(_ADULT_SELECTORS, lat, lon, 20)


def _post_overpass(client: httpx.Client, endpoint: str, query: str, budget: float) -> list[dict] | None:
    try:
        response = client.post(endpoint, data={"data": query}, timeout=httpx.Timeout(budget, connect=6.0))
    except httpx.HTTPError:
        return None
    if response.status_code == 429 or response.status_code >= 500:
        return None
    body = response.text.lstrip()
    if not body.startswith("{") and not body.startswith("["):
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    elements = payload.get("elements")
    if elements is None:
        return None
    return list(elements)


def _elements_to_public(elements: list[dict], destination: str) -> list[CardDraft]:
    city = city_label(destination)
    cards = []
    for element in elements:
        tags = element.get("tags") or {}
        category = _public_category(tags)
        if not category:
            continue
        draft = _base_draft(element, tags, category, city, is_adult=False)
        if draft:
            cards.append(draft)
    return cards


def _elements_to_adult(elements: list[dict], destination: str) -> list[CardDraft]:
    city = city_label(destination)
    cards = []
    for element in elements:
        tags = element.get("tags") or {}
        subtype = classify_adult_tags(tags)
        if subtype is None:
            continue
        draft = _base_draft(element, tags, "after_dark", city, is_adult=True, subtype=subtype)
        if draft:
            draft.description = ADULT_BLURBS[subtype]
            cards.append(draft)
    return cards


def _public_category(tags: dict) -> str | None:
    amenity = tags.get("amenity")
    tourism = tags.get("tourism")
    leisure = tags.get("leisure")
    if amenity in {"restaurant", "cafe", "fast_food", "ice_cream"}:
        return "food"
    if amenity in {"theatre", "arts_centre", "cinema", "marketplace"}:
        return "event"
    if tourism in {"viewpoint", "gallery"} or leisure == "garden":
        return "spot"
    if tourism in {"museum", "attraction", "theme_park", "zoo"}:
        return "activity"
    if leisure in {"park", "sports_centre"}:
        return "activity"
    return None


def _base_draft(
    element: dict,
    tags: dict,
    category: str,
    city: str,
    is_adult: bool,
    subtype: str | None = None,
) -> CardDraft | None:
    name = (tags.get("name") or "").strip()
    if not name or len(name) > 80:
        return None
    point = _point(element)
    if point is None:
        return None
    lat, lon = point
    cuisine = tags.get("cuisine")
    if category == "food" and cuisine:
        pretty = cuisine.replace(";", ", ").replace("_", " ")
        description = f"{pretty[:1].upper()}{pretty[1:]} in {city}."
    elif tags.get("tourism") == "museum":
        description = f"A museum stop in {city}."
    elif tags.get("tourism") == "viewpoint":
        description = f"A viewpoint in {city}."
    elif tags.get("leisure") == "park":
        description = f"A park to walk in {city}."
    elif category == "event":
        description = f"A venue for a show or a wander in {city}."
    elif category == "food":
        description = f"Something to eat in {city}."
    elif category == "spot":
        description = f"A spot worth a stop in {city}."
    else:
        description = f"Something to do in {city}."
    image = None if is_adult else _safe_image(tags.get("image") or tags.get("website:image"))
    osm_type = element.get("type") or "node"
    osm_id = element.get("id")
    return CardDraft(
        title=name,
        category=category,
        description=description,
        source="osm",
        external_key=f"osm:{osm_type}:{osm_id}",
        is_adult=is_adult,
        image_url=image,
        address=_address(tags, city),
        map_url=f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=17/{lat:.5f}/{lon:.5f}",
        lat=lat,
        lon=lon,
        subtype=subtype,
    )


def _point(element: dict) -> tuple[float, float] | None:
    if "lat" in element and "lon" in element:
        try:
            return float(element["lat"]), float(element["lon"])
        except (TypeError, ValueError):
            return None
    center = element.get("center") or {}
    if "lat" in center and "lon" in center:
        try:
            return float(center["lat"]), float(center["lon"])
        except (TypeError, ValueError):
            return None
    return None


def _address(tags: dict, city: str) -> str:
    number = tags.get("addr:housenumber")
    street = tags.get("addr:street")
    parts = []
    if number and street:
        parts.append(f"{number} {street}")
    elif street:
        parts.append(street)
    locality = tags.get("addr:city") or city
    if locality:
        parts.append(locality)
    return ", ".join(parts)


def _safe_image(value: str | None) -> str | None:
    if not value or not isinstance(value, str):
        return None
    if value.startswith("https://") and " " not in value and len(value) < 400:
        return value
    return None


def _cap(cards: list[CardDraft], cap: int | None = None) -> list[CardDraft]:
    counts: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    kept = []
    ordered = sorted(cards, key=lambda card: card.title.casefold() in _CHAIN_NAMES)
    for card in ordered:
        title_key = (card.category, card.title.casefold())
        if title_key in seen:
            continue
        seen.add(title_key)
        limit = cap if cap is not None else _CAPS.get(card.category, 6)
        used = counts.get(card.category, 0)
        if used >= limit:
            continue
        counts[card.category] = used + 1
        kept.append(card)
    return kept


def _nominatim_fill(destination: str, existing: list[CardDraft], lat: float, lon: float) -> list[CardDraft]:
    counts: dict[str, int] = {}
    for card in existing:
        counts[card.category] = counts.get(card.category, 0) + 1
    found: list[CardDraft] = []
    seen = {(card.category, card.title.casefold()) for card in existing}
    with httpx.Client(timeout=12.0, headers={"User-Agent": USER_AGENT}) as http:
        for category, template, target in _NOMINATIM_PUBLIC:
            have = counts.get(category, 0)
            if have >= target:
                continue
            for item in _nominatim_search(http, template.format(city=city_label(destination)), lat, lon):
                draft = _draft_from_nominatim(item, category, destination, is_adult=False)
                if draft is None:
                    continue
                key = (draft.category, draft.title.casefold())
                if key in seen:
                    continue
                seen.add(key)
                found.append(draft)
                counts[category] = counts.get(category, 0) + 1
                if counts[category] >= _CAPS.get(category, 6):
                    break
    return found


def _nominatim_adult(destination: str, existing: list[CardDraft], lat: float, lon: float) -> list[CardDraft]:
    if len(existing) >= 8:
        return []
    found: list[CardDraft] = []
    seen = {card.title.casefold() for card in existing}
    city = city_label(destination)
    with httpx.Client(timeout=12.0, headers={"User-Agent": USER_AGENT}) as http:
        for subtype, template in _NOMINATIM_ADULT:
            if len(existing) + len(found) >= 8:
                break
            for item in _nominatim_search(http, template.format(city=city), lat, lon):
                name = (item.get("name") or "").strip()
                if not screen_adult_place(name):
                    continue
                if name.casefold() in seen:
                    continue
                draft = _draft_from_nominatim(item, "after_dark", destination, is_adult=True, subtype=subtype)
                if draft is None:
                    continue
                draft.description = ADULT_BLURBS[subtype]
                seen.add(name.casefold())
                found.append(draft)
                break
    return found


def _nominatim_search(http: httpx.Client, query: str, lat: float, lon: float) -> list[dict]:
    _throttle_nominatim()
    params = {
        "q": query,
        "format": "jsonv2",
        "limit": 6,
        "viewbox": f"{lon - 0.28},{lat + 0.22},{lon + 0.28},{lat - 0.22}",
        "bounded": 1,
    }
    try:
        response = http.get(NOMINATIM, params=params)
    except httpx.HTTPError:
        return []
    if response.status_code != 200:
        return []
    try:
        payload = response.json()
    except ValueError:
        return []
    if not isinstance(payload, list):
        return []
    nearby = []
    for item in payload:
        try:
            ilat = float(item["lat"])
            ilon = float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if abs(ilat - lat) > 0.45 or abs(ilon - lon) > 0.55:
            continue
        nearby.append(item)
    return nearby


def _draft_from_nominatim(
    item: dict,
    category: str,
    destination: str,
    is_adult: bool,
    subtype: str | None = None,
) -> CardDraft | None:
    name = (item.get("name") or "").strip()
    kind = item.get("type") or ""
    if not name or len(name) > 80 or kind not in _PLACE_TYPES:
        return None
    try:
        lat = float(item["lat"])
        lon = float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    city = city_label(destination)
    display = item.get("display_name") or city
    address = ", ".join(part.strip() for part in display.split(",")[:3])[:140]
    osm_type = item.get("osm_type") or "node"
    osm_id = item.get("osm_id") or name.casefold()
    blurb = {
        "food": f"Something to eat in {city}.",
        "activity": f"Something to do in {city}.",
        "spot": f"A spot worth a stop in {city}.",
        "event": f"A venue for a show or a wander in {city}.",
        "after_dark": ADULT_BLURBS.get(subtype or "spa", ADULT_BLURBS["spa"]),
    }[category]
    if kind == "museum":
        blurb = f"A museum stop in {city}."
    elif kind == "park":
        blurb = f"A park to walk in {city}."
    elif kind == "viewpoint":
        blurb = f"A viewpoint in {city}."
    elif kind == "restaurant":
        blurb = f"A restaurant in {city}."
    return CardDraft(
        title=name,
        category=category,
        description=blurb,
        source="osm",
        external_key=f"osm:{osm_type}:{osm_id}",
        is_adult=is_adult,
        address=address,
        map_url=f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=17/{lat:.5f}/{lon:.5f}",
        lat=lat,
        lon=lon,
        subtype=subtype,
    )
