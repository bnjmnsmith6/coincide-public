# Coincide

This is a public snapshot of the private development repo, published from current main with no prior git history.

Coincide is a group trip planner: one person creates a trip, everyone swipes the same deck, and the app keeps the cards you all said yes to. Right means yes, left means no, up means love; love outranks yes, and a card is a match only when every person on the trip has voted yes or love.

It is a Python FastAPI and uvicorn app with a SQLite store and a web PWA (home-screen install, service worker). OpenStreetMap plus a seeded idea deck work without API keys; Google Places and Ticketmaster are optional. After dark is an 18+ deck the trip creator can turn on.

This snapshot is a working web app, not a generally shipped consumer product, and it does not include a native iOS build.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 . Create a trip, copy the share link, and open it in a second browser (or a private window) with a different name.

```bash
pytest
```

The app stores trips in SQLite (`data/coincide.db` by default). Override the path with `COINCIDE_DB`.

## How a deck is built

Place data goes through a small provider interface in `app/providers/base.py`. `PlaceProvider.fetch(query)` returns card drafts. The registry in `app/providers/__init__.py` decides which providers run.

Shipped without any API key:

- **OpenStreetMap** — Nominatim geocodes the city and searches nearby restaurants, museums, parks, viewpoints, and theatres. Overpass is queried too, for richer tags, and skipped when that public server times out. Results stay near the city. Set `COINCIDE_LIVE_PROVIDERS=0` to skip the network.
- **Seeded ideas** — a fallback deck written for the city name, so the trip still has cards if the map request is slow, rate-limited, or empty.

Optional, used only when the env var is set (see `.env.example`). Never commit real keys.

- `GOOGLE_PLACES_API_KEY` — Google Places text search for food, activities, spots, and events. Photos are not sent to the browser, because those URLs would expose the key.
- `TICKETMASTER_API_KEY` — Discovery API events between the trip dates. Age-restricted events are left out of the general deck.

Copy `.env.example` to `.env` if you want those. The process reads `.env` on startup without overriding variables you already exported.

## Adult mode

Off by default. The person who created the trip can turn on **After dark** after confirming everyone on the trip is 18 or older.

That adds one category, separate from the daytime deck:

- couples spas and massage
- hotels or rentals with a private hot tub, jacuzzi, or sauna
- adult boutiques and lingerie shops
- burlesque or adult comedy
- cocktail bars and speakeasies
- private cabins
- prompt cards: flirty dares meant for a private room

Cards in that category are omitted from the API unless the trip has the setting on. Other trips never see them. Adult cards do not use photographs. Public places for sex are filtered out, and so are venues outside the list above (strip clubs, escorts, brothels, swingers clubs).

## Tests

`tests/test_matching.py` covers the “everyone said yes” rule, love ranking above yes, and dropping a card onto a day.

`tests/test_adult_visibility.py` covers the 18+ confirmation, creator-only toggle, hiding the deck when the setting is off, and keeping it off other trips.

## What’s stubbed

- Names plus an unguessable link. There are no accounts or passwords.
- The matches page updates when you open or refresh it. There is no live socket.
- Without a Ticketmaster key, event cards are venues from OpenStreetMap plus idea cards, not a guaranteed live listing.
- The itinerary is a day and an order. It does not schedule times or travel.
- OpenStreetMap rarely includes a photo. Cards use an illustrated face. Coverage and the public Overpass servers vary; the seeded deck fills the gap.
- Idea cards link to a map search. They are prompts, not confirmed bookings.
