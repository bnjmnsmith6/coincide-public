"""HTTP API for trips, decks, swipes, and matches."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse

from app.db import connect
from app.schemas import ItineraryIn, JoinIn, SettingsIn, SwipeIn, TripCreate
from app import security, services

router = APIRouter(prefix="/api")


def get_conn():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def _token(x_member_token: str | None = Header(default=None)) -> str | None:
    return x_member_token


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/session")
def session(request: Request):
    """Does this deploy want a passcode, and has this browser entered it?"""
    unlocked = security.cookie_valid(request.cookies.get(security.COOKIE_NAME))
    return JSONResponse(
        {"passcode_required": security.required(), "unlocked": unlocked},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/unlock")
async def unlock(request: Request):
    """Check the passcode and set a signed cookie. The code is read from the body only."""
    headers = {"Cache-Control": "no-store"}
    if not security.required():
        return JSONResponse({"unlocked": True}, headers=headers)
    ip = security.client_ip(request)
    if security.blocked(ip):
        return JSONResponse(
            {"detail": "Too many wrong tries. Wait a minute and try again."},
            status_code=429,
            headers={**headers, "Retry-After": str(security.WINDOW_SECONDS)},
        )
    try:
        body = await request.json()
        candidate = body.get("passcode", "") if isinstance(body, dict) else ""
    except ValueError:
        candidate = ""
    if not isinstance(candidate, str) or len(candidate) > 200 or not security.code_matches(candidate):
        security.record_wrong(ip)
        logging.getLogger("coincide.security").info("wrong passcode attempt from %s", ip)
        return JSONResponse({"detail": "That code isn't right."}, status_code=401, headers=headers)
    response = JSONResponse({"unlocked": True}, headers=headers)
    response.set_cookie(
        security.COOKIE_NAME,
        security.make_cookie(),
        max_age=security.COOKIE_TTL,
        httponly=True,
        secure=security.cookie_secure(request),
        samesite="lax",
        path="/",
    )
    return response


@router.post("/trips", dependencies=[Depends(security.require_unlocked)])
def create_trip(payload: TripCreate, conn=Depends(get_conn)):
    return services.create_trip(conn, payload)


@router.get("/trips/{share_token}")
def get_trip(share_token: str, conn=Depends(get_conn), member_token: str | None = Depends(_token)):
    return services.trip_view(conn, share_token, member_token)


@router.post("/trips/{share_token}/join")
def join_trip(share_token: str, payload: JoinIn, conn=Depends(get_conn)):
    return services.join_trip(conn, share_token, payload.display_name)


@router.patch("/trips/{share_token}/settings")
def update_settings(
    share_token: str,
    payload: SettingsIn,
    conn=Depends(get_conn),
    member_token: str | None = Depends(_token),
):
    return services.update_settings(conn, share_token, member_token or "", payload.adult_mode, payload.confirm_18)


@router.get("/trips/{share_token}/cards")
def cards(share_token: str, conn=Depends(get_conn), member_token: str | None = Depends(_token)):
    return services.deck_for_member(conn, share_token, member_token or "")


@router.post("/trips/{share_token}/swipes")
def swipe(
    share_token: str,
    payload: SwipeIn,
    conn=Depends(get_conn),
    member_token: str | None = Depends(_token),
):
    return services.record_swipe(conn, share_token, member_token or "", payload.card_id, payload.vote)


@router.get("/trips/{share_token}/matches")
def matches(share_token: str, conn=Depends(get_conn), member_token: str | None = Depends(_token)):
    return services.matches_for_member(conn, share_token, member_token or "")


@router.put("/trips/{share_token}/itinerary")
def itinerary(
    share_token: str,
    payload: ItineraryIn,
    conn=Depends(get_conn),
    member_token: str | None = Depends(_token),
):
    return services.schedule_card(conn, share_token, member_token or "", payload.card_id, payload.day)
