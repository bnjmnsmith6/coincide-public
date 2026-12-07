import hashlib
import os
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import db as dbmod

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts import backup_db  # noqa: E402


def test_railway_files_are_consistent():
    config = json.loads((ROOT / "railway.json").read_text())
    start = config["deploy"]["startCommand"]
    assert config["deploy"]["healthcheckPath"] == "/api/health"
    for needle in ("app.main:app", "0.0.0.0", "$PORT", "--proxy-headers"):
        assert needle in start
    procfile = (ROOT / "Procfile").read_text()
    assert procfile.startswith("web: ") and "$PORT" in procfile and "--proxy-headers" in procfile


def test_volume_guard_off_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("COINCIDE_REQUIRE_VOLUME", raising=False)
    monkeypatch.setenv("COINCIDE_DB", str(tmp_path / "x.db"))
    dbmod.check_volume()  # no error


def test_volume_guard_fails_when_data_is_not_mounted(tmp_path, monkeypatch):
    vol = tmp_path / "data"
    vol.mkdir()
    monkeypatch.setenv("COINCIDE_REQUIRE_VOLUME", "1")
    monkeypatch.setenv("COINCIDE_VOLUME_PATH", str(vol))
    monkeypatch.setenv("COINCIDE_DB", str(vol / "coincide.db"))
    with pytest.raises(RuntimeError, match="not a mounted volume"):
        dbmod.check_volume()  # directory exists but is just a folder on the container disk


def test_volume_guard_fails_when_data_dir_missing(tmp_path, monkeypatch):
    vol = tmp_path / "nope"
    monkeypatch.setenv("COINCIDE_REQUIRE_VOLUME", "1")
    monkeypatch.setenv("COINCIDE_VOLUME_PATH", str(vol))
    monkeypatch.setenv("COINCIDE_DB", str(vol / "coincide.db"))
    with pytest.raises(RuntimeError, match="not a mounted volume"):
        dbmod.check_volume()


def test_volume_guard_fails_when_db_is_outside_the_volume(tmp_path, monkeypatch):
    vol = tmp_path / "data"
    vol.mkdir()
    monkeypatch.setenv("COINCIDE_REQUIRE_VOLUME", "1")
    monkeypatch.setenv("COINCIDE_VOLUME_PATH", str(vol))
    monkeypatch.setenv("COINCIDE_DB", str(tmp_path / "elsewhere.db"))
    with pytest.raises(RuntimeError, match="not under"):
        dbmod.check_volume()


def test_volume_guard_passes_on_a_real_mount(tmp_path, monkeypatch):
    vol = tmp_path / "data"
    vol.mkdir()
    monkeypatch.setenv("COINCIDE_REQUIRE_VOLUME", "1")
    monkeypatch.setenv("COINCIDE_VOLUME_PATH", str(vol))
    monkeypatch.setenv("COINCIDE_DB", str(vol / "coincide.db"))
    monkeypatch.setattr(dbmod.os.path, "ismount", lambda p: str(p) == str(vol))
    dbmod.check_volume()


def test_app_refuses_to_start_without_the_volume(tmp_path, monkeypatch):
    vol = tmp_path / "data"
    vol.mkdir()
    monkeypatch.setenv("COINCIDE_REQUIRE_VOLUME", "1")
    monkeypatch.setenv("COINCIDE_VOLUME_PATH", str(vol))
    monkeypatch.setenv("COINCIDE_DB", str(vol / "coincide.db"))
    from app.main import create_app

    with pytest.raises(RuntimeError, match="mounted volume"):
        create_app()
    assert not (vol / "coincide.db").exists(), "must not create a DB on the throwaway disk"


def _make_db(path: Path, rows: int = 3) -> None:
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.executemany("INSERT INTO t (v) VALUES (?)", [(f"row{i}",) for i in range(rows)])
    conn.commit()
    conn.close()


def test_backup_makes_dated_file_with_matching_sha256(tmp_path):
    src = tmp_path / "coincide.db"
    _make_db(src)
    when = datetime(2026, 12, 5, 15, 4, 5, tzinfo=timezone.utc)
    target, checksum = backup_db.backup(src, tmp_path / "out", now=when)
    assert target.name == "coincide-20261205T150405Z.db"
    line = checksum.read_text().strip()
    digest, name = line.split("  ")
    assert name == target.name
    assert digest == hashlib.sha256(target.read_bytes()).hexdigest()
    restored = sqlite3.connect(target)
    assert restored.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    assert restored.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_backup_includes_uncheckpointed_wal_data(tmp_path):
    src = tmp_path / "coincide.db"
    _make_db(src)
    live = sqlite3.connect(src)
    live.execute("PRAGMA wal_autocheckpoint = 0")
    live.execute("INSERT INTO t (v) VALUES ('still-in-wal')")
    live.commit()  # connection stays open, so the row is in the -wal file, not the main file
    target, _ = backup_db.backup(src, tmp_path / "out")
    values = [r[0] for r in sqlite3.connect(target).execute("SELECT v FROM t")]
    assert "still-in-wal" in values
    live.close()


def test_backup_refuses_to_overwrite_and_missing_db(tmp_path):
    src = tmp_path / "coincide.db"
    _make_db(src)
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    backup_db.backup(src, tmp_path / "out", now=when)
    with pytest.raises(FileExistsError):
        backup_db.backup(src, tmp_path / "out", now=when)
    with pytest.raises(FileNotFoundError):
        backup_db.backup(tmp_path / "missing.db", tmp_path / "out")


def test_backup_cli_runs_and_reports_failure_cleanly(tmp_path):
    src = tmp_path / "coincide.db"
    _make_db(src)
    ok = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "backup_db.py"), "--db", str(src), "--out", str(tmp_path / "o")],
        capture_output=True, text=True,
    )
    assert ok.returncode == 0, ok.stderr
    paths = ok.stdout.split()
    assert paths[0].endswith(".db") and paths[1].endswith(".db.sha256")
    bad = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "backup_db.py"), "--db", str(tmp_path / "nope.db"), "--out", str(tmp_path / "o")],
        capture_output=True, text=True,
    )
    assert bad.returncode == 1 and "backup failed" in bad.stderr


def test_startup_refuses_a_passcode_without_a_stable_secret(tmp_path, monkeypatch):
    vol = tmp_path / "data"
    vol.mkdir()
    monkeypatch.setenv("COINCIDE_REQUIRE_VOLUME", "1")
    monkeypatch.setenv("COINCIDE_VOLUME_PATH", str(vol))
    monkeypatch.setenv("COINCIDE_DB", str(vol / "coincide.db"))
    monkeypatch.setenv("COINCIDE_PASSCODE", "family-code")
    monkeypatch.delenv("COINCIDE_SECRET", raising=False)
    monkeypatch.setattr("app.db.os.path.ismount", lambda p: str(p) == str(vol))
    from app import security
    from app.main import create_app

    with pytest.raises(RuntimeError, match="COINCIDE_SECRET is missing"):
        security.check_secret()
    with pytest.raises(RuntimeError, match="COINCIDE_SECRET is missing"):
        create_app()
    # Dev without the volume flag still starts, and only warns.
    monkeypatch.delenv("COINCIDE_REQUIRE_VOLUME", raising=False)
    security.check_secret()


def test_backup_default_dir_is_on_the_volume_when_required(tmp_path, monkeypatch):
    monkeypatch.delenv("COINCIDE_REQUIRE_VOLUME", raising=False)
    assert backup_db.default_backup_dir("/data/coincide.db") == Path("backups")

    monkeypatch.setenv("COINCIDE_REQUIRE_VOLUME", "1")
    monkeypatch.setenv("COINCIDE_DB", "/data/coincide.db")
    assert backup_db.default_backup_dir() == Path("/data/backups")
    assert backup_db.default_backup_dir(tmp_path / "coincide.db") == tmp_path / "backups"

    # CLI follows the default when --out is omitted, and --out still wins.
    src = tmp_path / "coincide.db"
    _make_db(src)
    default_out = tmp_path / "backups"
    ok = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "backup_db.py"), "--db", str(src)],
        capture_output=True, text=True, cwd=tmp_path,
        env={**os.environ, "COINCIDE_REQUIRE_VOLUME": "1", "COINCIDE_DB": str(src)},
    )
    assert ok.returncode == 0, ok.stderr
    assert str(default_out) in ok.stdout
    assert any(default_out.glob("coincide-*.db"))

    other = tmp_path / "elsewhere"
    ok2 = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "backup_db.py"), "--db", str(src), "--out", str(other)],
        capture_output=True, text=True,
        env={**os.environ, "COINCIDE_REQUIRE_VOLUME": "1", "COINCIDE_DB": str(src)},
    )
    assert ok2.returncode == 0, ok2.stderr
    assert str(other) in ok2.stdout
