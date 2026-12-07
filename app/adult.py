"""Adult mode is opt-in, 18+, and limited to legal private plans.

After dark cards are a separate category. They are returned only for trips
whose creator turned the setting on. Allowed places:

- couples spas and massage
- hotels or rentals with a private hot tub, jacuzzi, or sauna
- adult boutiques and lingerie shops
- burlesque or adult comedy shows
- cocktail and speakeasy bars
- private cabin rentals
- playful prompt cards for a private room

Public places for sex are excluded. So are venues outside that list
(strip clubs, escorts, brothels, swingers clubs).
"""

from __future__ import annotations

from typing import Mapping

# Graphic names we will not put on a card, even if a map lists them.
_EXPLICIT_TERMS = (
    "porn",
    "xxx",
    "gangbang",
    "gang bang",
    "glory hole",
    "gloryhole",
    "blowjob",
    "blow job",
    "handjob",
    "bukkake",
    "cumshot",
    "dildo",
)

# Illegal or out-of-scope: sex in public, and venues the product does not offer.
_BLOCKED_VENUE_TERMS = (
    "nude beach",
    "nudist beach",
    "dogging",
    "public sex",
    "cruising area",
    "swinger",
    "strip club",
    "stripclub",
    "gentlemen's club",
    "gentlemens club",
    "peep show",
    "escort",
    "brothel",
    "sex club",
    "glory hole",
    "gloryhole",
)

ADULT_SUBTYPES = frozenset({"spa", "hot_tub", "boutique", "show", "cocktail", "cabin", "prompt"})

ADULT_BLURBS = {
    "spa": "Couples spa or massage. Call ahead and ask for a couples room.",
    "hot_tub": "A hotel or rental with a private hot tub or sauna in the suite.",
    "boutique": "An adult boutique for lingerie and playful gifts.",
    "show": "Burlesque or adult comedy. A night out, then home.",
    "cocktail": "A cocktail bar or speakeasy for a dressed-up drink.",
    "cabin": "A private cabin or rental. The plan stays indoors.",
    "prompt": "A private dare for the two of you. Nowhere with an audience.",
}


def is_adult_card(card: Mapping) -> bool:
    return bool(card.get("is_adult")) or card.get("category") == "after_dark"


def visible_to_trip(card: Mapping, adult_mode: bool) -> bool:
    if is_adult_card(card):
        return bool(adult_mode)
    return True


def filter_cards(cards: list[Mapping], adult_mode: bool) -> list[Mapping]:
    return [card for card in cards if visible_to_trip(card, adult_mode)]


def screen_adult_place(name: str) -> bool:
    """True when a place name is allowed on an After dark card."""
    blob = " ".join((name or "").lower().split())
    if not blob:
        return False
    for term in _EXPLICIT_TERMS + _BLOCKED_VENUE_TERMS:
        if term in blob:
            return False
    return True


def classify_adult_tags(tags: Mapping) -> str | None:
    """Map OSM tags onto an allowed After dark subtype, or drop the place."""
    name = str(tags.get("name") or "")
    if not screen_adult_place(name):
        return None
    lowered = name.lower()
    shop = tags.get("shop") or ""
    amenity = tags.get("amenity") or ""
    tourism = tags.get("tourism") or ""
    leisure = tags.get("leisure") or ""

    if shop in {"lingerie", "erotic", "adult"}:
        return "boutique"
    if leisure == "spa" or amenity in {"spa", "public_bath"} or shop == "massage":
        return "spa"
    hot_tub = tags.get("hot_tub") == "yes" or tags.get("sauna") == "yes"
    if hot_tub or any(word in lowered for word in ("jacuzzi", "hot tub", "hottub", "hot-tub")):
        return "hot_tub"
    if any(word in lowered for word in ("burlesque", "cabaret", "comedy")):
        return "show"
    if "cabin" in lowered or tourism == "chalet":
        return "cabin"
    if amenity in {"bar", "pub"} and (
        tags.get("cocktail") == "yes" or "cocktail" in lowered or "speakeasy" in lowered
    ):
        return "cocktail"
    return None
