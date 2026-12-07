"""SQLite storage. One file, created on startup, no separate server."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY,
    share_token TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    destination TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    adult_mode INTEGER NOT NULL DEFAULT 0,
    adult_confirmed INTEGER NOT NULL DEFAULT 0,
    creator_member_id INTEGER,
    lat REAL,
    lon REAL,
    deck_status TEXT NOT NULL DEFAULT 'ready',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id),
    name TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL,
    is_creator INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id),
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    image_url TEXT,
    address TEXT,
    map_url TEXT,
    lat REAL,
    lon REAL,
    source TEXT NOT NULL,
    is_adult INTEGER NOT NULL DEFAULT 0,
    external_key TEXT NOT NULL,
    sort_index INTEGER NOT NULL DEFAULT 0,
    UNIQUE(trip_id, external_key)
);

CREATE TABLE IF NOT EXISTS swipes (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id),
    member_id INTEGER NOT NULL REFERENCES members(id),
    card_id INTEGER NOT NULL REFERENCES cards(id),
    vote TEXT NOT NULL CHECK(vote IN ('no', 'yes', 'love')),
    created_at TEXT NOT NULL,
    UNIQUE(member_id, card_id)
);

CREATE TABLE IF NOT EXISTS itinerary (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id),
    card_id INTEGER NOT NULL UNIQUE REFERENCES cards(id),
    day TEXT NOT NULL,
    position INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS geocodes (
    query TEXT PRIMARY KEY,
    lat REAL,
    lon REAL,
    label TEXT
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_path() -> Path:
    return Path(os.environ.get("COINCIDE_DB", "data/coincide.db"))


def volume_root() -> Path:
    return Path(os.environ.get("COINCIDE_VOLUME_PATH", "/data"))


def check_volume() -> None:
    """With COINCIDE_REQUIRE_VOLUME=1, refuse to start unless the DB lives on a mounted volume.

    Without this a missing Railway volume would silently write to the container's
    throwaway disk, and every redeploy would wipe all trips.
    """
    if os.environ.get("COINCIDE_REQUIRE_VOLUME") != "1":
        return
    root = volume_root()
    path = db_path().resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        raise RuntimeError(
            f"COINCIDE_REQUIRE_VOLUME=1 but COINCIDE_DB ({path}) is not under {root}. "
            "Set COINCIDE_DB to a path on the volume, e.g. /data/coincide.db."
        ) from None
    if not root.is_dir() or not os.path.ismount(root):
        raise RuntimeError(
            f"COINCIDE_REQUIRE_VOLUME=1 but {root} is not a mounted volume. "
            "Attach the volume at that path before starting."
        )


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(conn: sqlite3.Connection | None = None) -> None:
    own = conn is None
    conn = conn or connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        if own:
            conn.close()


def trip_by_share(conn: sqlite3.Connection, share_token: str) -> dict | None:
    row = conn.execute("SELECT * FROM trips WHERE share_token = ?", (share_token,)).fetchone()
    return dict(row) if row else None


def member_by_token(conn: sqlite3.Connection, token: str) -> dict | None:
    if not token:
        return None
    row = conn.execute("SELECT * FROM members WHERE token = ?", (token,)).fetchone()
    return dict(row) if row else None


def members_for_trip(conn: sqlite3.Connection, trip_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM members WHERE trip_id = ? ORDER BY id",
        (trip_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def insert_cards(conn: sqlite3.Connection, trip_id: int, cards: list[dict]) -> int:
    added = 0
    for card in cards:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO cards (
                trip_id, title, category, description, image_url, address, map_url,
                lat, lon, source, is_adult, external_key, sort_index
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trip_id,
                card["title"],
                card["category"],
                card["description"],
                card.get("image_url"),
                card.get("address"),
                card.get("map_url"),
                card.get("lat"),
                card.get("lon"),
                card["source"],
                1 if card.get("is_adult") or card["category"] == "after_dark" else 0,
                card["external_key"],
                card.get("sort_index", 0),
            ),
        )
        added += cur.rowcount
    conn.commit()
    return added


def list_cards(
    conn: sqlite3.Connection,
    trip_id: int,
    adult_mode: bool,
    member_id: int | None = None,
    unswiped_only: bool = False,
) -> list[dict]:
    sql = """
        SELECT * FROM cards
        WHERE trip_id = ?
          AND (? = 1 OR (is_adult = 0 AND category != 'after_dark'))
    """
    params: list = [trip_id, 1 if adult_mode else 0]
    if unswiped_only and member_id is not None:
        sql += " AND id NOT IN (SELECT card_id FROM swipes WHERE member_id = ?)"
        params.append(member_id)
    sql += " ORDER BY sort_index, id"
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def card_for_trip(conn: sqlite3.Connection, trip_id: int, card_id: int, adult_mode: bool) -> dict | None:
    row = conn.execute(
        """
        SELECT * FROM cards
        WHERE id = ? AND trip_id = ?
          AND (? = 1 OR (is_adult = 0 AND category != 'after_dark'))
        """,
        (card_id, trip_id, 1 if adult_mode else 0),
    ).fetchone()
    return dict(row) if row else None


def has_adult_cards(conn: sqlite3.Connection, trip_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM cards WHERE trip_id = ? AND (is_adult = 1 OR category = 'after_dark') LIMIT 1",
        (trip_id,),
    ).fetchone()
    return row is not None


def next_sort_index(conn: sqlite3.Connection, trip_id: int, adult: bool) -> int:
    if adult:
        row = conn.execute(
            "SELECT COALESCE(MAX(sort_index), 99999) AS m FROM cards WHERE trip_id = ? AND sort_index >= 100000",
            (trip_id,),
        ).fetchone()
        return max(int(row["m"]) + 1, 100000)
    row = conn.execute(
        "SELECT COALESCE(MAX(sort_index), -1) AS m FROM cards WHERE trip_id = ? AND sort_index < 100000",
        (trip_id,),
    ).fetchone()
    return int(row["m"]) + 1


def upsert_swipe(conn: sqlite3.Connection, trip_id: int, member_id: int, card_id: int, vote: str) -> None:
    conn.execute(
        """
        INSERT INTO swipes (trip_id, member_id, card_id, vote, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(member_id, card_id) DO UPDATE SET vote = excluded.vote, created_at = excluded.created_at
        """,
        (trip_id, member_id, card_id, vote, utcnow()),
    )
    conn.commit()


def list_swipes(conn: sqlite3.Connection, trip_id: int) -> list[tuple[int, int, str]]:
    rows = conn.execute(
        "SELECT member_id, card_id, vote FROM swipes WHERE trip_id = ?",
        (trip_id,),
    ).fetchall()
    return [(int(row["member_id"]), int(row["card_id"]), row["vote"]) for row in rows]


def list_itinerary(conn: sqlite3.Connection, trip_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM itinerary WHERE trip_id = ? ORDER BY day, position, id",
        (trip_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def place_itinerary(conn: sqlite3.Connection, trip_id: int, card_id: int, day: str) -> None:
    row = conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 AS p FROM itinerary WHERE trip_id = ? AND day = ?",
        (trip_id, day),
    ).fetchone()
    conn.execute(
        """
        INSERT INTO itinerary (trip_id, card_id, day, position)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(card_id) DO UPDATE SET
            trip_id = excluded.trip_id,
            day = excluded.day,
            position = excluded.position
        """,
        (trip_id, card_id, day, int(row["p"])),
    )
    conn.commit()


def clear_itinerary(conn: sqlite3.Connection, trip_id: int, card_id: int) -> None:
    conn.execute("DELETE FROM itinerary WHERE trip_id = ? AND card_id = ?", (trip_id, card_id))
    conn.commit()


def set_deck_status(conn: sqlite3.Connection, trip_id: int, status: str) -> None:
    conn.execute("UPDATE trips SET deck_status = ? WHERE id = ?", (status, trip_id))
    conn.commit()


def set_coords(conn: sqlite3.Connection, trip_id: int, lat: float, lon: float) -> None:
    conn.execute("UPDATE trips SET lat = ?, lon = ? WHERE id = ?", (lat, lon, trip_id))
    conn.commit()
