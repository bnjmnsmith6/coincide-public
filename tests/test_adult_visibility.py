"""After dark stays off until a creator confirms 18+, and stays inside that trip."""

from app.adult import classify_adult_tags, filter_cards, screen_adult_place, visible_to_trip
from app.providers.base import CardDraft
from tests.conftest import make_trip


def test_public_sex_and_out_of_scope_names_are_dropped():
    assert screen_adult_place("Couples Spa on 5th")
    assert screen_adult_place("Lover's Lane Lingerie")
    assert screen_adult_place("Hot Tub Hideaway")
    assert screen_adult_place("The Velvet Speakeasy")
    assert screen_adult_place("Midnight Cabaret")
    assert not screen_adult_place("Nude Beach Cruising Area")
    assert not screen_adult_place("Dogging Layby")
    assert not screen_adult_place("XXX Porn Palace")
    assert not screen_adult_place("Downtown Strip Club")
    assert not screen_adult_place("Escort Lounge")
    assert not screen_adult_place("")


def test_osm_tags_only_map_to_allowed_subtypes():
    assert classify_adult_tags({"name": "Still Waters Spa", "leisure": "spa"}) == "spa"
    assert classify_adult_tags({"name": "Suite 4", "tourism": "hotel", "hot_tub": "yes"}) == "hot_tub"
    assert classify_adult_tags({"name": "Silk Drawer", "shop": "lingerie"}) == "boutique"
    assert classify_adult_tags({"name": "Red Curtain Cabaret", "amenity": "theatre"}) == "show"
    assert classify_adult_tags({"name": "Lock & Key Speakeasy", "amenity": "bar"}) == "cocktail"
    assert classify_adult_tags({"name": "Pine Cabin", "tourism": "guest_house"}) == "cabin"
    assert classify_adult_tags({"name": "City Museum", "tourism": "museum"}) is None
    assert classify_adult_tags({"name": "Nude Beach Bar", "amenity": "bar", "cocktail": "yes"}) is None
    assert classify_adult_tags({"name": "Ordinary Pub", "amenity": "pub"}) is None


def test_hidden_when_adult_mode_is_off():
    cards = [
        {"id": 1, "title": "Museum", "category": "activity", "is_adult": 0},
        {"id": 2, "title": "Spa", "category": "after_dark", "is_adult": 1},
        {"id": 3, "title": "Misflagged", "category": "food", "is_adult": 1},
    ]
    visible = filter_cards(cards, adult_mode=False)
    assert [card["title"] for card in visible] == ["Museum"]
    assert visible_to_trip(cards[1], True)
    assert visible_to_trip(cards[2], False) is False


def test_adult_drafts_never_keep_a_photo():
    draft = CardDraft(
        title="Spa",
        category="after_dark",
        description="Couples room.",
        source="osm",
        external_key="osm:node:1",
        image_url="https://example.com/photo.jpg",
    )
    assert draft.is_adult is True
    assert draft.image_url is None


def test_adult_deck_follows_the_trip_setting(client):
    share, alex, _trip = make_trip(client)
    sam = client.post(f"/api/trips/{share}/join", json={"display_name": "Sam"}).json()["member_token"]

    def titles(token):
        response = client.get(f"/api/trips/{share}/cards", headers={"X-Member-Token": token})
        assert response.status_code == 200, response.text
        return response.json()["cards"]

    before = titles(alex)
    assert before
    assert all(card["category"] != "after_dark" and card["adult"] is False for card in before)

    public = client.get(f"/api/trips/{share}")
    assert public.status_code == 200
    assert "adult_mode" not in public.json()

    denied = client.patch(
        f"/api/trips/{share}/settings",
        headers={"X-Member-Token": alex},
        json={"adult_mode": True, "confirm_18": False},
    )
    assert denied.status_code == 400

    stranger = client.patch(
        f"/api/trips/{share}/settings",
        headers={"X-Member-Token": sam},
        json={"adult_mode": True, "confirm_18": True},
    )
    assert stranger.status_code == 403

    enabled = client.patch(
        f"/api/trips/{share}/settings",
        headers={"X-Member-Token": alex},
        json={"adult_mode": True, "confirm_18": True},
    )
    assert enabled.status_code == 200
    assert enabled.json()["adult_mode"] is True

    adult_cards = [card for card in titles(sam) if card["category"] == "after_dark"]
    assert adult_cards
    assert all(card["adult"] is True and card["image_url"] is None for card in adult_cards)
    prompts = [card for card in adult_cards if card["source"] == "prompt"]
    assert prompts
    assert all(card["map_url"] is None for card in prompts)
    assert any(card["map_url"] for card in adult_cards if card["source"] == "seed")

    other_share, other_token, _other = make_trip(client, name="Work trip", display_name="Jordan")
    other_cards = client.get(
        f"/api/trips/{other_share}/cards",
        headers={"X-Member-Token": other_token},
    ).json()["cards"]
    assert all(card["category"] != "after_dark" for card in other_cards)

    leaked = client.get(
        f"/api/trips/{share}/cards",
        headers={"X-Member-Token": other_token},
    )
    assert leaked.status_code == 403

    adult_id = adult_cards[0]["id"]
    client.patch(
        f"/api/trips/{share}/settings",
        headers={"X-Member-Token": alex},
        json={"adult_mode": False},
    )
    hidden = titles(alex)
    assert all(card["category"] != "after_dark" for card in hidden)
    missing = client.post(
        f"/api/trips/{share}/swipes",
        headers={"X-Member-Token": alex},
        json={"card_id": adult_id, "vote": "love"},
    )
    assert missing.status_code == 404

    # Turning it back on shows the same cards again, still only to members.
    client.patch(
        f"/api/trips/{share}/settings",
        headers={"X-Member-Token": alex},
        json={"adult_mode": True, "confirm_18": True},
    )
    restored = [card["id"] for card in titles(alex) if card["adult"]]
    assert adult_id in restored


def test_osm_places_keep_a_real_address_and_drop_blocked_names():
    from app.providers.osm import _elements_to_adult, _elements_to_public

    public = _elements_to_public(
        [
            {
                "type": "node",
                "id": 1,
                "lat": 30.27,
                "lon": -97.74,
                "tags": {
                    "name": "Galaxy Cafe",
                    "amenity": "restaurant",
                    "cuisine": "american",
                    "addr:housenumber": "1000",
                    "addr:street": "West Lynn St",
                    "addr:city": "Austin",
                },
            }
        ],
        "Austin, Texas",
    )
    assert public[0].title == "Galaxy Cafe"
    assert public[0].category == "food"
    assert public[0].address.startswith("1000 West Lynn St")
    assert "openstreetmap.org" in public[0].map_url

    adult = _elements_to_adult(
        [
            {
                "type": "node",
                "id": 2,
                "lat": 1,
                "lon": 2,
                "tags": {"name": "Nude Beach Bar", "amenity": "bar", "cocktail": "yes"},
            },
            {
                "type": "node",
                "id": 3,
                "lat": 30.2,
                "lon": -97.7,
                "tags": {"name": "Still Waters", "leisure": "spa"},
            },
        ],
        "Austin",
    )
    assert [card.title for card in adult] == ["Still Waters"]
    assert adult[0].image_url is None
    assert adult[0].category == "after_dark"


def test_optional_providers_stay_off_without_keys(monkeypatch):
    monkeypatch.setenv("COINCIDE_LIVE_PROVIDERS", "0")
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.delenv("TICKETMASTER_API_KEY", raising=False)
    from app.providers import remote_provider_names

    assert remote_provider_names() == []
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "test-key")
    assert remote_provider_names() == ["google_places"]
    assert remote_provider_names(include_adult=True) == []
