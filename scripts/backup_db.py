#!/usr/bin/env python3
"""Online SQLite hot backup, verified restore drill, and retention pruning for TruPic.

Usage:
    python scripts/backup_db.py --verify
    python scripts/backup_db.py --data /srv/trupic/data --out /srv/trupic/backups --retention-days 30 --verify
    python scripts/backup_db.py --data /srv/trupic/data --prune-stale-days 30
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

KEY_TABLES = ("merchant", "work", "purchase", "ledger", "audit")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def hot_backup(db_path: Path, out_dir: Path) -> tuple[Path, str]:
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    tmp_path = out_dir / f".studio-{stamp}.sqlite3.tmp"
    final_path = out_dir / f"studio-{stamp}.sqlite3"
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(tmp_path, timeout=30)
    try:
        with dst:
            src.backup(dst, pages=200, sleep=0.02)
    finally:
        dst.close()
        src.close()
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(final_path)
    digest = sha256_file(final_path)
    sha_path = final_path.with_suffix(final_path.suffix + ".sha256")
    sha_path.write_text(f"{digest}  {final_path.name}\n", encoding="utf-8")
    os.chmod(sha_path, 0o600)
    return final_path, digest


def verify_restore(backup_path: Path, expected_sha256: str | None = None) -> dict:
    actual = sha256_file(backup_path)
    if expected_sha256 and actual != expected_sha256:
        raise RuntimeError(f"SHA-256 mismatch: expected {expected_sha256}, got {actual}")
    with tempfile.TemporaryDirectory(prefix="trupic-restore-drill-") as tmp:
        restored = Path(tmp) / "restored.sqlite3"
        shutil.copy2(backup_path, restored)
        conn = sqlite3.connect(f"file:{restored}?mode=ro", uri=True, timeout=15)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"PRAGMA integrity_check failed: {integrity}")
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            counts = {}
            for table in KEY_TABLES:
                if table in tables:
                    counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            conn.close()
    return {"integrity": integrity, "sha256": actual, "counts": counts}


def prune_old_backups(out_dir: Path, retention_days: int) -> list[str]:
    if retention_days <= 0 or not out_dir.is_dir():
        return []
    cutoff = dt.datetime.now(dt.UTC).timestamp() - retention_days * 86400
    removed = []
    for item in sorted(out_dir.glob("studio-*.sqlite3")):
        if item.stat().st_mtime < cutoff:
            item.unlink(missing_ok=True)
            item.with_suffix(item.suffix + ".sha256").unlink(missing_ok=True)
            removed.append(item.name)
    return removed


def prune_stale_records(db_path: Path, data_dir: Path, stale_days: int) -> dict:
    """Expire security records only. Never modify a merchant or their files."""
    if stale_days <= 0 or not db_path.is_file():
        return {"expiredSecurityRows": 0, "abandonedWorkspaces": 0}
    now_iso = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    now_ts = dt.datetime.now(dt.UTC).timestamp()
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    expired_sec = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "signin_attempt" in tables:
            expired_sec += conn.execute("DELETE FROM signin_attempt WHERE created<=?", (now_ts - max(1, stale_days) * 86400,)).rowcount
        if "rate_bucket" in tables:
            expired_sec += conn.execute("DELETE FROM rate_bucket WHERE created<=?", (now_ts - max(1, stale_days) * 86400,)).rowcount
        if "password_reset" in tables:
            expired_sec += conn.execute(
                "DELETE FROM password_reset WHERE expires<=? OR used_at IS NOT NULL", (now_iso,)
            ).rowcount
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
    # A workspace with no orders can still have messages, reminders and immutable grants.
    # Account deletion is never part of security-token expiry.
    return {"expiredSecurityRows": expired_sec, "abandonedWorkspaces": 0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TruPic SQLite online hot backup and restore drill.")
    parser.add_argument("--data", default=os.getenv("TRUPIC_DATA", ".trupic"), help="TruPic data directory")
    parser.add_argument("--out", default=None, help="Backup destination directory (default: <data>/backups)")
    parser.add_argument("--verify", action="store_true", help="Run a temporary restore drill with PRAGMA integrity_check")
    parser.add_argument("--retention-days", type=int, default=30, help="Delete backups older than N days (0 disables)")
    parser.add_argument("--prune-stale-days", type=int, default=0, help="Expire used reset codes and security counters older than N days; never remove workspaces")
    parser.add_argument("--expire-security-only", action="store_true")
    args = parser.parse_args(argv)

    data_dir = Path(args.data).resolve()
    db_path = data_dir / "studio.sqlite3"
    out_dir = Path(args.out).resolve() if args.out else data_dir / "backups"

    if args.expire_security_only:
        print(json.dumps(prune_stale_records(db_path, data_dir, 1)))
        return 0
    backup_path, digest = hot_backup(db_path, out_dir)
    result = {
        "ok": True,
        "backup": str(backup_path),
        "sizeBytes": backup_path.stat().st_size,
        "sha256": digest,
    }
    if args.verify:
        result["verified"] = verify_restore(backup_path, digest)
    if args.retention_days > 0:
        result["prunedBackups"] = prune_old_backups(out_dir, args.retention_days)
    if args.prune_stale_days > 0:
        result["prunedRecords"] = prune_stale_records(db_path, data_dir, args.prune_stale_days)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
