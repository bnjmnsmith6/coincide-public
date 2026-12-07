"""Offline deck so the app works before any map request returns.

Idea cards are labeled as ideas in the UI (source ``seed`` or ``prompt``).
They are not presented as verified business listings.
"""

from __future__ import annotations

from urllib.parse import quote

from app.adult import ADULT_BLURBS
from app.providers.base import CardDraft, PlaceQuery, city_label


def _search(query: str) -> str:
    return "https://www.openstreetmap.org/search?query=" + quote(query)


_PUBLIC: list[tuple[str, str, str]] = [
    (
        "activity",
        "A morning walk through the oldest streets of {city}",
        "Start on foot before the day fills up. Pick a neighborhood and get lost on purpose.",
    ),
    (
        "activity",
        "Rent bikes for an hour in {city}",
        "A short loop, not a sport. Stop whenever something looks good.",
    ),
    (
        "activity",
        "One museum you actually want in {city}",
        "Agree on a single gallery or museum and leave before anyone gets tired.",
    ),
    (
        "activity",
        "Take a class in {city}",
        "Cook, climb, dance, or make something. Book the shortest session on offer.",
    ),
    (
        "food",
        "Long lunch with a view in {city}",
        "Reserve one unhurried meal. The view matters as much as the menu.",
    ),
    (
        "food",
        "Bakery breakfast in {city}",
        "Coffee and something warm, eaten near the window.",
    ),
    (
        "food",
        "Graze a market hall in {city}",
        "Share small plates from a few counters instead of one big entree.",
    ),
    (
        "food",
        "The dinner you book ahead in {city}",
        "One sit-down night. Pick it together before you arrive.",
    ),
    (
        "spot",
        "The main square or the riverfront in {city}",
        "Ten minutes of looking around beats a checklist of monuments.",
    ),
    (
        "spot",
        "A bookshop or record shop in {city}",
        "A small indoor stop when you want out of the weather.",
    ),
    (
        "spot",
        "A viewpoint above {city}",
        "Go up for the sunset, then walk back down the long way.",
    ),
    (
        "spot",
        "A quiet courtyard in {city}",
        "Find one calm block and sit there with nowhere else to be.",
    ),
    (
        "event",
        "See what's playing in {city} on these dates",
        "Idea — check live listings for music, film, or a talk. This card is a reminder, not a ticket.",
    ),
    (
        "event",
        "A neighborhood market in {city}",
        "If a market falls on one of your days, make that the plan for the morning.",
    ),
    (
        "event",
        "Comedy or theatre night in {city}",
        "Look up a small show. Leave the arena concerts for another trip.",
    ),
    (
        "event",
        "A local game or stadium tour in {city}",
        "Catch a match if one is on, or walk the grounds if the team is away.",
    ),
]

_ADULT_PLACES: list[tuple[str, str, str, str]] = [
    (
        "spa",
        "Book a couples massage in {city}",
        "Search for a spa that offers a couples room. Confirm when you book.",
        "couples spa massage {city}",
    ),
    (
        "hot_tub",
        "A suite with a private hot tub in {city}",
        "Look for a hotel room or rental where the tub is inside, not shared.",
        "hotel suite private hot tub {city}",
    ),
    (
        "boutique",
        "Browse a lingerie shop in {city}",
        "An adult boutique for something to wear later, back at the room.",
        "lingerie shop {city}",
    ),
    (
        "show",
        "Burlesque or adult comedy in {city}",
        "A dressed-up show, then the rest of the night in private.",
        "burlesque comedy show {city}",
    ),
    (
        "cocktail",
        "A speakeasy night in {city}",
        "One good cocktail bar. Dress up a little.",
        "speakeasy cocktail bar {city}",
    ),
    (
        "cabin",
        "A private cabin near {city}",
        "A rental with a door that locks and no shared hallway if you can find one.",
        "private cabin rental {city}",
    ),
]

_PROMPTS: list[tuple[str, str]] = [
    (
        "Note hunt",
        "Hide three notes in your room. Each one names a private dare you are both willing to try. Read them together with the door shut.",
    ),
    (
        "Two songs",
        "One song to dress up for each other. One song to slow the night down. The playlist stays in the room.",
    ),
    (
        "Overlap list",
        "Each of you writes three things you would enjoy tonight. Trade papers. You only do the ones that show up on both lists.",
    ),
    (
        "Breakfast on the line",
        "Play any private game you both like. The loser plans breakfast in bed.",
    ),
    (
        "One candle",
        "Light a candle and take turns asking one braver question. Blow it out when you want the room quieter.",
    ),
    (
        "Room service, badly",
        "Order one rich thing to share and eat it somewhere that is not the table. Nowhere with an audience.",
    ),
]


class SeedProvider:
    name = "seed"

    def fetch(self, query: PlaceQuery) -> list[CardDraft]:
        if query.include_adult:
            return self.adult_cards(query.destination)
        return self.public_cards(query.destination)

    def public_cards(self, destination: str) -> list[CardDraft]:
        return self._public(city_label(destination))

    def adult_cards(self, destination: str) -> list[CardDraft]:
        return self._adult(city_label(destination))

    def _public(self, city: str) -> list[CardDraft]:
        cards = []
        for category, title, description in _PUBLIC:
            slug = _slug(title)
            cards.append(
                CardDraft(
                    title=title.format(city=city),
                    category=category,
                    description=description.format(city=city),
                    source="seed",
                    external_key=f"seed:{category}:{slug}",
                    map_url=_search(f"{title.format(city=city)}"),
                    address=city,
                )
            )
        return cards

    def _adult(self, city: str) -> list[CardDraft]:
        cards = []
        for subtype, title, description, search in _ADULT_PLACES:
            cards.append(
                CardDraft(
                    title=title.format(city=city),
                    category="after_dark",
                    description=description.format(city=city),
                    source="seed",
                    external_key=f"seed:after_dark:{subtype}",
                    subtype=subtype,
                    address=city,
                    map_url=_search(search.format(city=city)),
                )
            )
        for title, description in _PROMPTS:
            cards.append(
                CardDraft(
                    title=title,
                    category="after_dark",
                    description=description + " " + ADULT_BLURBS["prompt"],
                    source="prompt",
                    external_key=f"seed:prompt:{_slug(title)}",
                    subtype="prompt",
                    address="Just the two of you",
                    map_url=None,
                )
            )
        return cards


def _slug(text: str) -> str:
    keep = []
    for char in text.lower():
        if char.isalnum():
            keep.append(char)
        elif keep and keep[-1] != "-":
            keep.append("-")
    return "".join(keep).strip("-")[:48]
