"""Trip-creation passcode: signed cookie, constant-time compare, wrong-try rate limit.

The passcode itself is never logged, never put in a URL, and never stored in the cookie.
Joining a trip from a share link does not use any of this.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
import threading
import time

from fastapi import HTTPException, Request

log = logging.getLogger("coincide.security")

COOKIE_NAME = "coincide_pass"
COOKIE_TTL = 60 * 60 * 24 * 30  # 30 days
MAX_WRONG = 5
MAX_WRONG_GLOBAL = 20
WINDOW_SECONDS = 60

_lock = threading.Lock()
_wrong: dict[str, list[float]] = {}
_wrong_global: list[float] = []
_ephemeral_secret = secrets.token_bytes(32)


def passcode() -> str:
    return os.environ.get("COINCIDE_PASSCODE", "")


def required() -> bool:
    return bool(passcode())


def warn_if_open() -> None:
    """Called at startup. Logs a warning only; never the code."""
    if not required():
        log.warning("COINCIDE_PASSCODE is not set: anyone can create trips. Fine for dev, not for a public deploy.")
    elif not os.environ.get("COINCIDE_SECRET"):
        log.warning("COINCIDE_SECRET is not set: using a random per-process secret, so unlock cookies reset on restart.")


def check_secret() -> None:
    """On a volume-backed deploy, a passcode without a stable secret would log everyone out on each restart."""
    if os.environ.get("COINCIDE_REQUIRE_VOLUME") != "1":
        return
    if required() and not os.environ.get("COINCIDE_SECRET"):
        raise RuntimeError(
            "COINCIDE_REQUIRE_VOLUME=1 and COINCIDE_PASSCODE is set, but COINCIDE_SECRET is missing. "
            "Set a long random COINCIDE_SECRET so unlock cookies survive redeploys."
        )


def _key() -> bytes:
    secret = os.environ.get("COINCIDE_SECRET", "").encode() or _ephemeral_secret
    # Binding the key to the passcode means changing the passcode invalidates old cookies.
    bound = hashlib.sha256(passcode().encode()).digest()
    return hmac.new(secret, b"coincide-cookie-v1|" + bound, hashlib.sha256).digest()


def _sign(payload: str) -> str:
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def make_cookie(now: float | None = None) -> str:
    expires = int((now if now is not None else time.time()) + COOKIE_TTL)
    payload = f"{expires}.{secrets.token_urlsafe(8)}"
    return f"{payload}.{_sign(payload)}"


def cookie_valid(value: str | None, now: float | None = None) -> bool:
    if not required():
        return True
    if not value:
        return False
    try:
        expires, nonce, sig = value.split(".")
        expires_at = int(expires)
    except ValueError:
        return False
    if not hmac.compare_digest(_sign(f"{expires}.{nonce}"), sig):
        return False
    return expires_at > (now if now is not None else time.time())


def code_matches(candidate: str) -> bool:
    # Hash both sides so the compare is constant-time regardless of length.
    a = hashlib.sha256(candidate.encode()).digest()
    b = hashlib.sha256(passcode().encode()).digest()
    return hmac.compare_digest(a, b)


def client_ip(request: Request) -> str:
    """The right-most hop of X-Forwarded-For, which is the address the proxy observed.

    Uvicorn is started with --forwarded-allow-ips='*' so X-Forwarded-Proto is honoured
    and the unlock cookie can be marked Secure. That also makes request.client.host
    the *left-most* X-Forwarded-For value, which a client can fake. Railway's edge
    appends the connecting address, so the right-most hop is the one we trust.
    A global wrong-try cap is a backstop if that header is ever missing or wrong.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    if hops:
        return hops[-1]
    return request.client.host if request.client else "unknown"


def _prune(hits: list[float], now: float) -> list[float]:
    return [t for t in hits if now - t < WINDOW_SECONDS]


def _recent(ip: str, now: float) -> list[float]:
    hits = _prune(_wrong.get(ip, []), now)
    if hits:
        _wrong[ip] = hits
    else:
        _wrong.pop(ip, None)
    return hits


def _recent_global(now: float) -> list[float]:
    global _wrong_global
    _wrong_global = _prune(_wrong_global, now)
    return _wrong_global


def blocked(ip: str, now: float | None = None) -> bool:
    now = now if now is not None else time.monotonic()
    with _lock:
        if len(_recent_global(now)) >= MAX_WRONG_GLOBAL:
            return True
        return len(_recent(ip, now)) >= MAX_WRONG


def record_wrong(ip: str, now: float | None = None) -> None:
    now = now if now is not None else time.monotonic()
    with _lock:
        hits = _recent(ip, now)
        hits.append(now)
        _wrong[ip] = hits
        global_hits = _recent_global(now)
        global_hits.append(now)
        if len(_wrong) > 10_000:  # bound memory under a spray
            for key in list(_wrong)[:5_000]:
                _wrong.pop(key, None)


def reset_limits() -> None:
    global _wrong_global
    with _lock:
        _wrong.clear()
        _wrong_global = []


def cookie_secure(request: Request) -> bool:
    if os.environ.get("COINCIDE_COOKIE_SECURE") == "1":
        return True
    return request.url.scheme == "https"


def require_unlocked(request: Request) -> None:
    """FastAPI dependency for trip creation."""
    if required() and not cookie_valid(request.cookies.get(COOKIE_NAME)):
        raise HTTPException(status_code=401, detail="passcode_required")


def new_share_token() -> str:
    return secrets.token_urlsafe(16)  # 128 bits


def new_member_token() -> str:
    return secrets.token_urlsafe(18)  # 144 bits
