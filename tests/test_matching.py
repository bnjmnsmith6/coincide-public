"""Match rule: everyone yes or love, and love outranks yes."""

from app.matching import build_matches, is_match
from tests.conftest import make_trip


def test_missing_vote_is_not_a_match():
    assert is_match([1, 2], {1: "yes"}) is False
    assert is_match([1, 2], {1: "yes", 2: "no"}) is False
    assert is_match([], {1: "love"}) is False


def test_yes_and_love_both_count():
    assert is_match([1, 2], {1: "yes", 2: "love"}) is True
    assert is_match([7], {7: "yes"}) is True


def test_love_outranks_yes_then_title():
    cards = [
        {"id": 1, "title": "Zoo"},
        {"id": 2, "title": "Arch"},
        {"id": 3, "title": "Market"},
    ]
    swipes = [
        (1, 1, "yes"),
        (2, 1, "yes"),
        (1, 2, "love"),
        (2, 2, "yes"),
        (1, 3, "love"),
        (2, 3, "love"),
    ]
    ranked = build_matches([1, 2], cards, swipes)
    assert [item["title"] for item in ranked] == ["Market", "Arch", "Zoo"]
    assert ranked[0]["loves"] == 2
    assert ranked[1]["loves"] == 1
    assert [item["rank"] for item in ranked] == [1, 2, 3]


def test_group_sees_only_mutual_yes(client):
    share, alex, _trip = make_trip(client)
    joined = client.post(f"/api/trips/{share}/join", json={"display_name": "Sam"})
    assert joined.status_code == 200
    sam = joined.json()["member_token"]

    deck = client.get(f"/api/trips/{share}/cards", headers={"X-Member-Token": alex})
    cards = deck.json()["cards"]
    assert len(cards) >= 4
    loved, liked, split, solo = cards[0], cards[1], cards[2], cards[3]

    def vote(token, card, choice):
        response = client.post(
            f"/api/trips/{share}/swipes",
            headers={"X-Member-Token": token},
            json={"card_id": card["id"], "vote": choice},
        )
        assert response.status_code == 200, response.text

    vote(alex, loved, "love")
    vote(sam, loved, "love")
    vote(alex, liked, "yes")
    vote(sam, liked, "yes")
    vote(alex, split, "yes")
    vote(sam, split, "no")
    vote(alex, solo, "yes")

    body = client.get(f"/api/trips/{share}/matches", headers={"X-Member-Token": sam}).json()
    titles = [item["card"]["title"] for item in body["matches"]]
    assert titles[0] == loved["title"]
    assert titles[1] == liked["title"]
    assert split["title"] not in titles
    assert solo["title"] not in titles
    assert body["matches"][0]["loves"] == 2
    assert body["matches"][0]["rank"] == 1

    placed = client.put(
        f"/api/trips/{share}/itinerary",
        headers={"X-Member-Token": alex},
        json={"card_id": loved["id"], "day": "2026-07-04"},
    )
    assert placed.status_code == 200
    again = client.get(f"/api/trips/{share}/matches", headers={"X-Member-Token": alex}).json()
    loved_row = next(item for item in again["matches"] if item["card"]["id"] == loved["id"])
    assert loved_row["day"] == "2026-07-04"

    outside = client.put(
        f"/api/trips/{share}/itinerary",
        headers={"X-Member-Token": alex},
        json={"card_id": loved["id"], "day": "2026-08-01"},
    )
    assert outside.status_code == 400
    not_a_match = client.put(
        f"/api/trips/{share}/itinerary",
        headers={"X-Member-Token": alex},
        json={"card_id": split["id"], "day": "2026-07-03"},
    )
    assert not_a_match.status_code == 400
