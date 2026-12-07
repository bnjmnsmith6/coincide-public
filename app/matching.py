"""Decide what the group agrees on.

A card is a match only when every current member has voted yes or love.
Anyone who has not swiped, or who swiped no, keeps it off the list.
Love outranks yes: more love votes sort first, then more yes votes, then title.
"""

from __future__ import annotations

from typing import Iterable, Mapping

POSITIVE = frozenset({"yes", "love"})


def is_match(member_ids: Iterable[int], votes_by_member: Mapping[int, str]) -> bool:
    members = list(member_ids)
    if not members:
        return False
    for member_id in members:
        if votes_by_member.get(member_id) not in POSITIVE:
            return False
    return True


def rank_tuple(loves: int, yeses: int, title: str) -> tuple:
    return (-loves, -yeses, title.casefold())


def build_matches(
    member_ids: list[int],
    cards: list[dict],
    swipes: list[tuple[int, int, str]],
) -> list[dict]:
    """Return matched cards, best first.

    ``swipes`` are ``(member_id, card_id, vote)``.
    Each result includes the card fields plus ``loves``, ``yeses``, and ``rank``.
    """
    by_card: dict[int, dict[int, str]] = {}
    for member_id, card_id, vote in swipes:
        by_card.setdefault(card_id, {})[member_id] = vote

    matched: list[dict] = []
    for card in cards:
        votes = by_card.get(int(card["id"]), {})
        if not is_match(member_ids, votes):
            continue
        loves = sum(1 for vote in votes.values() if vote == "love")
        yeses = sum(1 for vote in votes.values() if vote == "yes")
        matched.append({**card, "loves": loves, "yeses": yeses})

    matched.sort(key=lambda item: rank_tuple(item["loves"], item["yeses"], item["title"]))
    for index, item in enumerate(matched, start=1):
        item["rank"] = index
    return matched
