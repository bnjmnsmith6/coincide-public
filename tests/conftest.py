import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("COINCIDE_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("COINCIDE_LIVE_PROVIDERS", "0")
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.delenv("TICKETMASTER_API_KEY", raising=False)
    for name in ("COINCIDE_PASSCODE", "COINCIDE_SECRET", "COINCIDE_REQUIRE_VOLUME", "COINCIDE_COOKIE_SECURE"):
        monkeypatch.delenv(name, raising=False)
    from app import security

    security.reset_limits()
    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def make_trip(client, **overrides):
    payload = {
        "name": "Anniversary",
        "destination": "Lisbon",
        "start_date": "2026-07-03",
        "end_date": "2026-07-05",
        "display_name": "Alex",
    }
    payload.update(overrides)
    response = client.post("/api/trips", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    return body["trip"]["share_token"], body["member_token"], body["trip"]


@pytest.fixture
def locked_app(tmp_path, monkeypatch):
    """Build an app with a passcode set. Returns a factory so tests pick base_url (http vs https)."""
    monkeypatch.setenv("COINCIDE_DB", str(tmp_path / "locked.db"))
    monkeypatch.setenv("COINCIDE_LIVE_PROVIDERS", "0")
    monkeypatch.setenv("COINCIDE_PASSCODE", "correct horse battery")
    monkeypatch.setenv("COINCIDE_SECRET", "test-secret-value")
    from app import security
    from app.main import create_app

    security.reset_limits()
    app = create_app()
    clients = []

    def factory(base_url="https://testserver"):
        test_client = TestClient(app, base_url=base_url)
        test_client.__enter__()
        clients.append(test_client)
        return test_client

    yield factory
    for test_client in clients:
        test_client.__exit__(None, None, None)
