#!/usr/bin/env python3
"""Back up the Coincide SQLite DB safely (sqlite3 backup API, not a file copy).

    python scripts/backup_db.py                       # uses $COINCIDE_DB; writes to ./backups,
                                                    # or <db-dir>/backups when COINCIDE_REQUIRE_VOLUME=1
    python scripts/backup_db.py --db /data/coincide.db --out /data/backups

Writes coincide-YYYYMMDDTHHMMSSZ.db plus coincide-YYYYMMDDTHHMMSSZ.db.sha256,
checks the copy with PRAGMA integrity_check, and prints both paths.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


def default_backup_dir(db: str | Path | None = None) -> Path:
    """Where to write backups when --out is omitted.

    On a volume-backed deploy the default is next to the database (e.g. /data/backups),
    not ./backups on the container's throwaway disk.
    """
    db_path = Path(db if db is not None else os.environ.get("COINCIDE_DB", "data/coincide.db"))
    if os.environ.get("COINCIDE_REQUIRE_VOLUME") == "1":
        return db_path.parent / "backups"
    return Path("backups")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup(db: Path, out_dir: Path, now: datetime | None = None) -> tuple[Path, Path]:
    if not db.is_file():
        raise FileNotFoundError(f"No database at {db}")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    target = out_dir / f"coincide-{stamp}.db"
    if target.exists():
        raise FileExistsError(f"{target} already exists; refusing to overwrite")
    source = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)  # consistent snapshot even while the app is writing
    finally:
        dest.close()
        source.close()
    check = sqlite3.connect(target)
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if result != "ok":
        target.unlink()
        raise RuntimeError(f"Backup failed integrity_check: {result}")
    checksum = target.with_name(target.name + ".sha256")
    checksum.write_text(f"{sha256_file(target)}  {target.name}\n")
    return target, checksum


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default=os.environ.get("COINCIDE_DB", "data/coincide.db"))
    parser.add_argument("--out", default=None, help="Directory for the snapshot (default: ./backups, or <db-dir>/backups when COINCIDE_REQUIRE_VOLUME=1)")
    args = parser.parse_args()
    out = Path(args.out) if args.out is not None else default_backup_dir(args.db)
    try:
        target, checksum = backup(Path(args.db), out)
    except (OSError, RuntimeError, sqlite3.Error) as error:
        print(f"backup failed: {error}", file=sys.stderr)
        return 1
    print(target)
    print(checksum)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
