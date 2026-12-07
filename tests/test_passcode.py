import base64
import logging
import sqlite3

from app import security
from tests.conftest import make_trip

CODE = "correct horse battery"
TRIP = {
    "name": "Anniversary",
    "destination": "Lisbon",
    "start_date": "2026-07-03",
    "end_date": "2026-07-05",
    "display_name": "Alex",
}


def unlock(client, code=CODE):
    return client.post("/api/unlock", json={"passcode": code})


def test_dev_without_passcode_allows_creation_and_warns(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("COINCIDE_DB", str(tmp_path / "dev.db"))
    monkeypatch.setenv("COINCIDE_LIVE_PROVIDERS", "0")
    monkeypatch.delenv("COINCIDE_PASSCODE", raising=False)
    from fastapi.testclient import TestClient

    from app.main import create_app

    with caplog.at_level(logging.WARNING, logger="coincide.security"):
        app = create_app()
    assert any("COINCIDE_PASSCODE is not set" in r.getMessage() for r in caplog.records)
    with TestClient(app) as client:
        assert client.get("/api/session").json() == {"passcode_required": False, "unlocked": True}
        assert client.post("/api/trips", json=TRIP).status_code == 200


def test_session_reports_state(locked_app):
    client = locked_app()
    assert client.get("/api/session").json() == {"passcode_required": True, "unlocked": False}
    assert unlock(client).status_code == 200
    assert client.get("/api/session").json() == {"passcode_required": True, "unlocked": True}


def test_create_without_code_is_rejected(locked_app):
    client = locked_app()
    response = client.post("/api/trips", json=TRIP)
    assert response.status_code == 401
    assert response.json()["detail"] == "passcode_required"


def test_wrong_code_is_rejected_and_does_not_unlock(locked_app):
    client = locked_app()
    response = unlock(client, "nope")
    assert response.status_code == 401
    assert "set-cookie" not in response.headers
    assert client.post("/api/trips", json=TRIP).status_code == 401


def test_right_code_sets_cookie_and_allows_creation(locked_app):
    client = locked_app()
    response = unlock(client)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    assert CODE not in response.headers["set-cookie"]
    assert client.post("/api/trips", json=TRIP).status_code == 200


def test_secure_flag_follows_scheme_behind_a_proxy(locked_app):
    plain = locked_app(base_url="http://testserver")
    cookie = unlock(plain).headers["set-cookie"].lower()
    assert "secure" not in cookie  # plain http in local dev
    assert "httponly" in cookie


def test_unlock_rejects_garbage_bodies_without_crashing(locked_app):
    client = locked_app()
    assert client.post("/api/unlock", content=b"not json").status_code == 401
    assert client.post("/api/unlock", json={"passcode": 12345}).status_code == 401
    assert client.post("/api/unlock", json=["x"]).status_code == 401
    assert client.post("/api/unlock", json={"passcode": "x" * 5000}).status_code == 401


def test_code_cannot_be_sent_in_a_url(locked_app):
    client = locked_app()
    assert client.get(f"/api/unlock?passcode={CODE}").status_code == 405


def test_rate_limit_five_wrong_per_minute_then_429(locked_app):
    client = locked_app()
    for _ in range(security.MAX_WRONG):
        assert unlock(client, "bad").status_code == 401
    blocked = unlock(client, "bad")
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"]
    # Even the right code waits out the window, so a guesser can't just keep trying.
    assert unlock(client, CODE).status_code == 429


def test_rate_limit_window_expires():
    ip = "203.0.113.9"
    security.reset_limits()
    for i in range(security.MAX_WRONG):
        security.record_wrong(ip, now=100.0 + i)
    assert security.blocked(ip, now=110.0)
    assert not security.blocked(ip, now=100.0 + security.WINDOW_SECONDS + 10)


def test_rate_limit_is_per_ip():
    security.reset_limits()
    for _ in range(security.MAX_WRONG):
        security.record_wrong("198.51.100.1")
    assert security.blocked("198.51.100.1")
    assert not security.blocked("198.51.100.2")


def test_tampered_expired_and_foreign_cookies_fail(locked_app, monkeypatch):
    client = locked_app()
    good = unlock(client).cookies.get(security.COOKIE_NAME)
    assert security.cookie_valid(good)
    expires, nonce, sig = good.split(".")
    assert not security.cookie_valid(f"{int(expires) + 999999}.{nonce}.{sig}")
    assert not security.cookie_valid(f"{expires}.{nonce}.{'0' * len(sig)}")
    assert not security.cookie_valid("garbage")
    assert not security.cookie_valid(None)
    assert not security.cookie_valid(good, now=int(expires) + 1)
    # Changing the secret or the passcode invalidates old cookies.
    monkeypatch.setenv("COINCIDE_SECRET", "a-different-secret")
    assert not security.cookie_valid(good)
    monkeypatch.setenv("COINCIDE_SECRET", "test-secret-value")
    assert security.cookie_valid(good)
    monkeypatch.setenv("COINCIDE_PASSCODE", "new passcode")
    assert not security.cookie_valid(good)


def test_forged_cookie_cannot_create_trips(locked_app):
    client = locked_app()
    client.cookies.set(security.COOKIE_NAME, "9999999999.abc.deadbeef")
    assert client.post("/api/trips", json=TRIP).status_code == 401


def test_passcode_never_appears_in_logs(locked_app, caplog):
    client = locked_app()
    with caplog.at_level(logging.DEBUG):
        unlock(client, "wrong-guess-xyz")
        unlock(client, CODE)
        client.post("/api/trips", json=TRIP)
        for _ in range(security.MAX_WRONG + 1):
            unlock(client, "wrong-guess-xyz")
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert CODE not in text
    assert "wrong-guess-xyz" not in text
    assert "wrong passcode attempt" in text  # we do log that it happened, just not what was typed


def test_startup_warning_never_contains_the_code(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("COINCIDE_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("COINCIDE_LIVE_PROVIDERS", "0")
    monkeypatch.setenv("COINCIDE_PASSCODE", CODE)
    monkeypatch.delenv("COINCIDE_SECRET", raising=False)
    from app.main import create_app

    with caplog.at_level(logging.DEBUG):
        create_app()
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "COINCIDE_SECRET is not set" in text
    assert CODE not in text


def test_share_links_stay_open_when_locked(locked_app):
    owner = locked_app()
    unlock(owner)
    share, _, _ = make_trip(owner)
    guest = locked_app()  # fresh browser: no cookie
    assert guest.get("/api/session").json()["unlocked"] is False
    assert guest.get(f"/t/{share}").status_code == 200
    assert guest.get(f"/api/trips/{share}").json()["joined"] is False
    joined = guest.post(f"/api/trips/{share}/join", json={"display_name": "Sam"})
    assert joined.status_code == 200
    token = joined.json()["member_token"]
    cards = guest.get(f"/api/trips/{share}/cards", headers={"X-Member-Token": token})
    assert cards.status_code == 200 and cards.json()["cards"]
    card_id = cards.json()["cards"][0]["id"]
    swipe = guest.post(
        f"/api/trips/{share}/swipes",
        json={"card_id": card_id, "vote": "yes"},
        headers={"X-Member-Token": token},
    )
    assert swipe.status_code == 200


def _bits(token: str) -> int:
    padded = token + "=" * (-len(token) % 4)
    return len(base64.urlsafe_b64decode(padded)) * 8


def test_new_tokens_are_at_least_128_bit(client):
    share, member, _ = make_trip(client)
    assert _bits(share) >= 128
    assert _bits(member) >= 128
    joined = client.post(f"/api/trips/{share}/join", json={"display_name": "Sam"}).json()
    assert _bits(joined["member_token"]) >= 128
    assert len({make_trip(client)[0] for _ in range(5)}) == 5


def test_existing_short_tokens_keep_working(client, tmp_path):
    from app.db import db_path

    share, member, trip = make_trip(client)
    legacy = "oldShort8Ab"  # what the first build issued: ~64 bits
    conn = sqlite3.connect(db_path())
    conn.execute("UPDATE trips SET share_token = ? WHERE share_token = ?", (legacy, share))
    conn.commit()
    conn.close()
    response = client.get(f"/api/trips/{legacy}", headers={"X-Member-Token": member})
    assert response.status_code == 200
    assert response.json()["joined"] is True
    assert client.post(f"/api/trips/{legacy}/join", json={"display_name": "Sam"}).status_code == 200


def test_comparisons_use_hmac_compare_digest(locked_app, monkeypatch):
    calls = []
    real = security.hmac.compare_digest

    def spy(a, b):
        calls.append(1)
        return real(a, b)

    monkeypatch.setattr(security.hmac, "compare_digest", spy)
    client = locked_app()
    unlock(client, "nope")
    assert calls, "passcode check must go through hmac.compare_digest"
    good = unlock(client).cookies.get(security.COOKIE_NAME)
    calls.clear()
    assert security.cookie_valid(good)
    assert calls, "cookie signature check must use it too"


def test_client_ip_uses_the_right_most_forwarded_hop(locked_app):
    client = locked_app()
    # A client can prepend a fake address; Railway appends the one it saw.
    client.post("/api/unlock", json={"passcode": "nope"}, headers={"X-Forwarded-For": "198.51.100.1, 203.0.113.50"})
    assert not security.blocked("198.51.100.1")
    assert security._wrong.get("203.0.113.50")  # counted against the right-most hop


def test_global_rate_limit_blocks_rotating_forwarded_for(locked_app):
    client = locked_app()
    for i in range(security.MAX_WRONG_GLOBAL):
        ip = f"198.51.100.{i}"
        response = client.post("/api/unlock", json={"passcode": "nope"}, headers={"X-Forwarded-For": f"8.8.8.8, {ip}"})
        assert response.status_code == 401, f"try {i} from {ip}: {response.status_code}"
    # A brand-new spoofed left-most IP, and a new right-most hop, still hit the global cap.
    blocked = client.post(
        "/api/unlock",
        json={"passcode": "nope"},
        headers={"X-Forwarded-For": "203.0.113.1, 192.0.2.99"},
    )
    assert blocked.status_code == 429
    # The right code waits out the window too, same as the per-IP cap.
    assert client.post("/api/unlock", json={"passcode": CODE}, headers={"X-Forwarded-For": "192.0.2.100"}).status_code == 429


def test_global_cap_is_independent_of_per_ip_helper():
    security.reset_limits()
    for i in range(security.MAX_WRONG_GLOBAL):
        security.record_wrong(f"203.0.113.{i}", now=100.0)
    assert security.blocked("198.51.100.9", now=110.0)
    assert not security.blocked("198.51.100.9", now=100.0 + security.WINDOW_SECONDS + 10)
