"""Trip lifecycle: deck building, swipes, matches, adult mode."""

from __future__ import annotations

import threading
from datetime import date, timedelta

from fastapi import HTTPException

from app.db import (
    card_for_trip,
    clear_itinerary,
    connect,
    has_adult_cards,
    init_db,
    insert_cards,
    list_cards,
    list_itinerary,
    list_swipes,
    member_by_token,
    members_for_trip,
    next_sort_index,
    place_itinerary,
    set_coords,
    set_deck_status,
    trip_by_share,
    upsert_swipe,
    utcnow,
)
from app import security
from app.matching import build_matches
from app.providers.base import CardDraft, PlaceQuery, dedupe
from app.providers.osm import geocode
from app.providers.seed import SeedProvider
from app.providers import fetch_remote, live_providers_enabled, remote_providers

_SEED = SeedProvider()
_enrich_lock = threading.Lock()
_enrich_inflight = 0

CATEGORY_LABELS = {
    "activity": "Activity",
    "food": "Food",
    "spot": "Spot",
    "event": "Event",
    "after_dark": "After dark",
}


def create_trip(conn, payload) -> dict:
    share = security.new_share_token()
    member_token = security.new_member_token()
    now = utcnow()
    cur = conn.execute(
        """
        INSERT INTO trips (
            share_token, name, destination, start_date, end_date,
            adult_mode, adult_confirmed, deck_status, created_at
        ) VALUES (?, ?, ?, ?, ?, 0, 0, 'ready', ?)
        """,
        (
            share,
            payload.name,
            payload.destination,
            payload.start_date.isoformat(),
            payload.end_date.isoformat(),
            now,
        ),
    )
    trip_id = int(cur.lastrowid)
    member_cur = conn.execute(
        """
        INSERT INTO members (trip_id, name, token, is_creator, created_at)
        VALUES (?, ?, ?, 1, ?)
        """,
        (trip_id, payload.display_name, member_token, now),
    )
    member_id = int(member_cur.lastrowid)
    conn.execute("UPDATE trips SET creator_member_id = ? WHERE id = ?", (member_id, trip_id))
    conn.commit()
    _store_cards(conn, trip_id, _SEED.public_cards(payload.destination), adult=False)
    _schedule(trip_id, include_adult=False)
    trip = trip_by_share(conn, share)
    member = member_by_token(conn, member_token)
    return {"trip": trip_payload(conn, trip, member), "member_token": member_token}


def join_trip(conn, share_token: str, display_name: str) -> dict:
    trip = _require_trip(conn, share_token)
    token = security.new_member_token()
    conn.execute(
        """
        INSERT INTO members (trip_id, name, token, is_creator, created_at)
        VALUES (?, ?, ?, 0, ?)
        """,
        (trip["id"], display_name, token, utcnow()),
    )
    conn.commit()
    member = member_by_token(conn, token)
    return {"trip": trip_payload(conn, trip, member), "member_token": token}


def update_settings(conn, share_token: str, member_token: str, adult_mode: bool, confirm_18: bool) -> dict:
    trip, member = require_member(conn, share_token, member_token)
    if not member["is_creator"]:
        raise HTTPException(status_code=403, detail="Only the person who created the trip can change this")
    if adult_mode and not confirm_18:
        raise HTTPException(
            status_code=400,
            detail="Confirm that everyone on this trip is 18 or older before turning on After dark",
        )
    conn.execute(
        "UPDATE trips SET adult_mode = ?, adult_confirmed = ? WHERE id = ?",
        (1 if adult_mode else 0, 1 if adult_mode else int(trip["adult_confirmed"]), trip["id"]),
    )
    conn.commit()
    if adult_mode and not has_adult_cards(conn, trip["id"]):
        _store_cards(conn, trip["id"], _SEED.adult_cards(trip["destination"]), adult=True)
        _schedule(trip["id"], include_adult=True)
    trip = trip_by_share(conn, share_token)
    return trip_payload(conn, trip, member)


def deck_for_member(conn, share_token: str, member_token: str) -> dict:
    trip, member = require_member(conn, share_token, member_token)
    cards = list_cards(
        conn,
        trip["id"],
        adult_mode=bool(trip["adult_mode"]),
        member_id=member["id"],
        unswiped_only=True,
    )
    return {
        "deck_status": trip["deck_status"],
        "cards": [card_json(card) for card in cards],
    }


def record_swipe(conn, share_token: str, member_token: str, card_id: int, vote: str) -> dict:
    trip, member = require_member(conn, share_token, member_token)
    card = card_for_trip(conn, trip["id"], card_id, bool(trip["adult_mode"]))
    if not card:
        raise HTTPException(status_code=404, detail="That card is not in this deck")
    upsert_swipe(conn, trip["id"], member["id"], card_id, vote)
    return {"ok": True, "card_id": card_id, "vote": vote}


def matches_for_member(conn, share_token: str, member_token: str) -> dict:
    trip, member = require_member(conn, share_token, member_token)
    cards = list_cards(conn, trip["id"], adult_mode=bool(trip["adult_mode"]))
    swipes = list_swipes(conn, trip["id"])
    member_ids = [item["id"] for item in members_for_trip(conn, trip["id"])]
    ranked = build_matches(member_ids, cards, swipes)
    slots = {row["card_id"]: row for row in list_itinerary(conn, trip["id"])}
    matches = []
    for item in ranked:
        slot = slots.get(item["id"])
        matches.append(
            {
                "card": card_json(item),
                "loves": item["loves"],
                "yeses": item["yeses"],
                "rank": item["rank"],
                "day": slot["day"] if slot else None,
                "position": slot["position"] if slot else None,
            }
        )
    return {
        "members": [
            {"name": person["name"], "is_you": person["id"] == member["id"]}
            for person in members_for_trip(conn, trip["id"])
        ],
        "days": _days(trip["start_date"], trip["end_date"]),
        "matches": matches,
    }


def schedule_card(conn, share_token: str, member_token: str, card_id: int, day: date | None) -> dict:
    trip, member = require_member(conn, share_token, member_token)
    card = card_for_trip(conn, trip["id"], card_id, bool(trip["adult_mode"]))
    if not card:
        raise HTTPException(status_code=404, detail="That card is not in this deck")
    if day is None:
        clear_itinerary(conn, trip["id"], card_id)
        return {"ok": True, "card_id": card_id, "day": None}
    start = date.fromisoformat(trip["start_date"])
    end = date.fromisoformat(trip["end_date"])
    if day < start or day > end:
        raise HTTPException(status_code=400, detail="Pick a day inside the trip")
    member_ids = [item["id"] for item in members_for_trip(conn, trip["id"])]
    ranked = build_matches(member_ids, [card], list_swipes(conn, trip["id"]))
    if not ranked:
        raise HTTPException(status_code=400, detail="Schedule cards the whole group said yes to")
    place_itinerary(conn, trip["id"], card_id, day.isoformat())
    return {"ok": True, "card_id": card_id, "day": day.isoformat()}


def trip_view(conn, share_token: str, member_token: str | None) -> dict:
    trip = _require_trip(conn, share_token)
    member = member_by_token(conn, member_token or "")
    if member and member["trip_id"] != trip["id"]:
        member = None
    return trip_payload(conn, trip, member)


def require_member(conn, share_token: str, member_token: str | None):
    trip = _require_trip(conn, share_token)
    if not member_token:
        raise HTTPException(status_code=401, detail="Add your name to join this trip")
    member = member_by_token(conn, member_token)
    if not member or member["trip_id"] != trip["id"]:
        raise HTTPException(status_code=403, detail="That name is for a different trip")
    return trip, member


def trip_payload(conn, trip: dict, member: dict | None) -> dict:
    people = members_for_trip(conn, trip["id"])
    payload = {
        "share_token": trip["share_token"],
        "name": trip["name"],
        "destination": trip["destination"],
        "start_date": trip["start_date"],
        "end_date": trip["end_date"],
        "member_count": len(people),
        "deck_status": trip["deck_status"],
        "joined": member is not None,
    }
    if member is None:
        return payload
    payload.update(
        {
            "your_name": member["name"],
            "is_creator": bool(member["is_creator"]),
            "adult_mode": bool(trip["adult_mode"]),
            "members": [{"name": person["name"], "is_you": person["id"] == member["id"]} for person in people],
        }
    )
    return payload


def card_json(card: dict) -> dict:
    adult = bool(card.get("is_adult")) or card.get("category") == "after_dark"
    return {
        "id": card["id"],
        "title": card["title"],
        "category": card["category"],
        "category_label": CATEGORY_LABELS.get(card["category"], card["category"]),
        "description": card["description"],
        "image_url": None if adult else card.get("image_url"),
        "address": card.get("address"),
        "map_url": card.get("map_url"),
        "lat": card.get("lat"),
        "lon": card.get("lon"),
        "source": card.get("source"),
        "adult": adult,
    }


def _require_trip(conn, share_token: str) -> dict:
    trip = trip_by_share(conn, share_token)
    if not trip:
        raise HTTPException(status_code=404, detail="No trip at that link")
    return trip


def _store_cards(conn, trip_id: int, drafts: list[CardDraft], adult: bool, prefer_front: bool = False) -> None:
    drafts = dedupe(drafts)
    ordered = _order(drafts, adult=adult)
    if not ordered:
        return
    if prefer_front:
        floor = 100000 if adult else 0
        ceiling = 1000000 if adult else 100000
        conn.execute(
            """
            UPDATE cards SET sort_index = sort_index + ?
            WHERE trip_id = ? AND sort_index >= ? AND sort_index < ?
            """,
            (len(ordered), trip_id, floor, ceiling),
        )
        start = floor
    else:
        start = next_sort_index(conn, trip_id, adult=adult)
    rows = []
    for offset, draft in enumerate(ordered):
        rows.append(
            {
                "title": draft.title,
                "category": draft.category,
                "description": draft.description,
                "image_url": None if draft.is_adult else draft.image_url,
                "address": draft.address,
                "map_url": draft.map_url,
                "lat": draft.lat,
                "lon": draft.lon,
                "source": draft.source,
                "is_adult": draft.is_adult,
                "external_key": draft.external_key,
                "sort_index": start + offset,
            }
        )
    insert_cards(conn, trip_id, rows)


def _order(drafts: list[CardDraft], adult: bool) -> list[CardDraft]:
    if adult:
        prompts = [draft for draft in drafts if draft.source == "prompt"]
        places = [draft for draft in drafts if draft.source != "prompt"]
        return places + prompts
    buckets = {"activity": [], "food": [], "spot": [], "event": []}
    rest = []
    for draft in drafts:
        buckets.get(draft.category, rest).append(draft) if draft.category in buckets else rest.append(draft)
    ordered = []
    while any(buckets[key] for key in buckets):
        for key in ("activity", "food", "spot", "event"):
            if buckets[key]:
                ordered.append(buckets[key].pop(0))
    return ordered + rest


def _days(start_iso: str, end_iso: str) -> list[str]:
    start = date.fromisoformat(start_iso)
    end = date.fromisoformat(end_iso)
    days = []
    cursor = start
    while cursor <= end:
        days.append(cursor.isoformat())
        cursor += timedelta(days=1)
    return days


def _schedule(trip_id: int, include_adult: bool) -> None:
    global _enrich_inflight
    providers = remote_providers(include_adult=include_adult)
    if not providers:
        return
    with _enrich_lock:
        _enrich_inflight += 1
    conn = connect()
    try:
        set_deck_status(conn, trip_id, "enriching")
    finally:
        conn.close()

    def run() -> None:
        global _enrich_inflight
        conn = connect()
        try:
            init_db(conn)
            trip = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
            if not trip:
                return
            trip = dict(trip)
            lat, lon = trip["lat"], trip["lon"]
            if (lat is None or lon is None) and live_providers_enabled():
                found = geocode(trip["destination"], conn=conn)
                if found:
                    lat, lon = found
                    set_coords(conn, trip_id, lat, lon)
            query = PlaceQuery(
                destination=trip["destination"],
                start_date=date.fromisoformat(trip["start_date"]),
                end_date=date.fromisoformat(trip["end_date"]),
                lat=lat,
                lon=lon,
                include_adult=include_adult,
            )
            drafts = fetch_remote(query)
            if drafts:
                _store_cards(conn, trip_id, drafts, adult=include_adult, prefer_front=True)
        except Exception as exc:  # noqa: BLE001
            print(f"deck enrichment failed: {type(exc).__name__}: {exc}")
        finally:
            with _enrich_lock:
                _enrich_inflight -= 1
                still = _enrich_inflight
            if still <= 0:
                try:
                    set_deck_status(conn, trip_id, "ready")
                except Exception:
                    pass
            conn.close()

    threading.Thread(target=run, name=f"deck-{trip_id}", daemon=True).start()
