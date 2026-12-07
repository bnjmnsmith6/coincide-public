import json
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_manifest_served_with_correct_content_type(client):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/manifest+json")
    manifest = response.json()
    assert manifest["name"] == "Coincide"
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["background_color"].startswith("#") and manifest["theme_color"].startswith("#")


def test_manifest_colors_match_the_app_palette():
    css = (STATIC / "styles.css").read_text()
    manifest = json.loads((STATIC / "manifest.webmanifest").read_text())
    assert "--paper: " + manifest["background_color"] in css


def test_manifest_icons_exist_with_declared_sizes_and_a_maskable_one(client):
    manifest = client.get("/manifest.webmanifest").json()
    purposes = set()
    sizes = set()
    for icon in manifest["icons"]:
        fetched = client.get(icon["src"])
        assert fetched.status_code == 200, icon["src"]
        assert fetched.headers["content-type"] == "image/png"
        width, height = png_size(STATIC / icon["src"].removeprefix("/static/"))
        assert f"{width}x{height}" == icon["sizes"]
        purposes.add(icon["purpose"])
        sizes.add(width)
    assert {"any", "maskable"} <= purposes
    assert {192, 512} <= sizes


def test_apple_touch_icon_is_180_and_opaque(client):
    response = client.get("/apple-touch-icon.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert png_size(STATIC / "icons" / "apple-touch-icon.png") == (180, 180)
    data = (STATIC / "icons" / "apple-touch-icon.png").read_bytes()
    assert data[25] in (2,)  # PNG color type 2 = RGB, no alpha channel (iOS fills transparency with black)


def test_index_has_ios_and_pwa_tags(client):
    html = client.get("/").text
    for needle in (
        'rel="manifest" href="/manifest.webmanifest"',
        'rel="apple-touch-icon" href="/apple-touch-icon.png"',
        'name="apple-mobile-web-app-capable" content="yes"',
        'name="apple-mobile-web-app-status-bar-style"',
        "viewport-fit=cover",
        'name="theme-color"',
    ):
        assert needle in html, needle
    assert "env(safe-area-inset-top)" in (STATIC / "styles.css").read_text()
    assert "env(safe-area-inset-bottom)" in (STATIC / "styles.css").read_text()


def test_service_worker_served_from_root_with_scope(client):
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.headers["service-worker-allowed"] == "/"
    assert "no-cache" in response.headers["cache-control"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_service_worker_never_caches_api_or_share_pages():
    """Runs the real sw.js in a fake worker scope (tests/sw_harness.js)."""
    out = subprocess.run(
        ["node", str(ROOT / "tests" / "sw_harness.js")], capture_output=True, text=True, timeout=30, check=True
    )
    r = json.loads(out.stdout.strip().splitlines()[-1])
    assert r["api_get_online"] and r["api_matches_online"] and r["api_get_offline"], "SW must not touch /api/"
    assert r["post_ignored"] and r["cross_origin_ignored"]
    assert r["no_api_in_cache"] and r["no_api_bodies"]
    assert r["no_share_token_in_cache"], "trip URLs carry the share token; never store them"
    assert r["install_never_fetched_api"]
    assert r["offline_navigation_gets_shell"]
    assert r["offline_static_from_cache"]
    assert r["offline_uncached_static_errors"]
    assert all(not k.startswith("/api/") for k in r["cached_keys"])


def test_install_hint_is_dismissible_and_ios_only():
    js = (STATIC / "app.js").read_text()
    assert "installHintDismissed" in js and "navigator.standalone" in js and "isIosSafari" in js
