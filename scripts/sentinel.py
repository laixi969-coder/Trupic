#!/usr/bin/env python3
"""Out-of-process, read-only health sentinel for Trupic single-host SQLite deployments.

Design principles:
- Zero LLM calls, zero third-party dependencies (Python stdlib only).
- Opens studio.sqlite3 strictly read-only (`mode=ro`) and never writes to TRUPIC_DATA.
- Refuses `--out` inside `--data-dir` to keep operational reports isolated from runtime data.
- Groups failures into deterministic issue signatures and detects stalled queues, orphaned
  credit reservations, provider failures, COS mirror backlogs, and daily cost spikes.

Usage:
    python3 scripts/sentinel.py --data-dir .trupic --out /tmp/trupic-sentinel --once --json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

_UUID_RE = re.compile(r"\b[0-9a-f]{8,32}\b", re.I)
_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_WS_RE = re.compile(r"\s+")


def normalize_error(msg: str | None) -> str:
    text = (msg or "unknown").strip()
    text = _UUID_RE.sub("<id>", text)
    text = _NUM_RE.sub("<n>", text)
    text = _WS_RE.sub(" ", text)[:160]
    return text or "unknown"


def signature(kind: str, key: str) -> str:
    return hashlib.sha256(f"{kind}:{key}".encode("utf-8")).hexdigest()[:12]


def parse_iso(ts: str | None) -> dt.datetime | None:
    if not ts:
        return None
    raw = ts.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.UTC)
        return parsed
    except ValueError:
        return None


def data_fingerprint(data_dir: Path) -> str:
    parts = []
    for name in ("studio.sqlite3", "studio.sqlite3-wal", "studio.sqlite3-shm"):
        p = data_dir / name
        if p.exists():
            st = p.stat()
            parts.append(f"{name}:{st.st_size}:{st.st_mtime_ns}")
        else:
            parts.append(f"{name}:missing")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


def _is_inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def scan(
    data_dir: Path,
    *,
    queue_wait_s: int = 300,
    cost_limit: int | None = None,
    now_utc: dt.datetime | None = None,
) -> dict:
    db_path = data_dir / "studio.sqlite3"
    now_dt = now_utc or dt.datetime.now(dt.UTC)
    if not db_path.is_file():
        return {
            "ok": False,
            "error": f"database not found: {db_path}",
            "scannedAt": now_dt.isoformat(timespec="seconds"),
            "issues": [],
            "counts": {},
        }

    uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    issues: list[dict] = []

    try:
        # 1. Failed jobs grouped by normalized error signature
        if _table_exists(conn, "job"):
            groups: dict[str, dict] = {}
            for row in conn.execute(
                "SELECT id, tenant, state, stage, error, created FROM job WHERE state='failed' ORDER BY rowid DESC LIMIT 200"
            ):
                norm = normalize_error(row["error"])
                sig = signature("job_failure", norm)
                grp = groups.setdefault(
                    sig,
                    {
                        "id": sig,
                        "kind": "job_failure",
                        "severity": "error",
                        "signature": norm,
                        "count": 0,
                        "latestJob": row["id"],
                        "latestCreated": row["created"],
                        "sampleError": (row["error"] or "")[:200],
                    },
                )
                grp["count"] += 1
            issues.extend(groups.values())

            # 2. Stalled queued/running jobs exceeding queue_wait_s
            stalled = []
            for row in conn.execute(
                "SELECT id, tenant, state, stage, created FROM job WHERE state IN ('queued','running') ORDER BY rowid ASC"
            ):
                created = parse_iso(row["created"])
                if not created:
                    continue
                age_s = int((now_dt - created).total_seconds())
                if age_s >= queue_wait_s:
                    stalled.append(
                        {
                            "job": row["id"],
                            "state": row["state"],
                            "stage": row["stage"] or "",
                            "ageSeconds": age_s,
                            "created": row["created"],
                        }
                    )
            if stalled:
                issues.append(
                    {
                        "id": signature("queue_wait", str(queue_wait_s)),
                        "kind": "queue_wait",
                        "severity": "warning",
                        "count": len(stalled),
                        "thresholdSeconds": queue_wait_s,
                        "jobs": stalled[:20],
                    }
                )

        # 3. Orphaned credit reservations (credit_hold on completed/failed/missing jobs)
        if _table_exists(conn, "credit_hold") and _table_exists(conn, "job"):
            orphans = [
                dict(r)
                for r in conn.execute(
                    """SELECT h.job, h.lot, h.amount, COALESCE(j.state, 'missing') AS job_state
                       FROM credit_hold h LEFT JOIN job j ON j.id = h.job
                       WHERE j.id IS NULL OR j.state IN ('complete', 'failed')"""
                )
            ]
            if orphans:
                issues.append(
                    {
                        "id": signature("orphaned_credit_hold", "all"),
                        "kind": "orphaned_credit_hold",
                        "severity": "critical",
                        "count": len(orphans),
                        "totalHeld": sum(int(o["amount"]) for o in orphans),
                        "items": orphans[:20],
                    }
                )

        # 4. Model call failures (recent 200)
        if _table_exists(conn, "model_call"):
            cols = {r[1] for r in conn.execute("PRAGMA table_info(model_call)")}
            err_col = "error" if "error" in cols else "'' AS error"
            mc_groups: dict[str, dict] = {}
            for row in conn.execute(
                f"SELECT day, kind, platform, model, {err_col} FROM model_call WHERE ok=0 ORDER BY id DESC LIMIT 200"
            ):
                norm = normalize_error(row["error"])
                key = f"{row['platform']}|{row['model']}|{row['kind']}|{norm}"
                sig = signature("model_call_failure", key)
                grp = mc_groups.setdefault(
                    sig,
                    {
                        "id": sig,
                        "kind": "model_call_failure",
                        "severity": "warning",
                        "platform": row["platform"],
                        "model": row["model"],
                        "callKind": row["kind"],
                        "signature": norm,
                        "count": 0,
                        "latestDay": row["day"],
                    },
                )
                grp["count"] += 1
            issues.extend(mc_groups.values())

        # 5. COS object mirror backlog / repeated failures
        if _table_exists(conn, "cos_object"):
            cos_bad = [
                dict(r)
                for r in conn.execute(
                    "SELECT bucket, region, key, action, attempts, error FROM cos_object WHERE attempts >= 3 OR (error IS NOT NULL AND error != '') LIMIT 50"
                )
            ]
            if cos_bad:
                issues.append(
                    {
                        "id": signature("cos_mirror_failure", "backlog"),
                        "kind": "cos_mirror_failure",
                        "severity": "warning",
                        "count": len(cos_bad),
                        "items": cos_bad[:10],
                    }
                )

        # 6. Daily cost threshold check
        today = now_dt.date().isoformat()
        if cost_limit is not None and _table_exists(conn, "provider_bill"):
            row = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM provider_bill WHERE day=?",
                (today,),
            ).fetchone()
            total = int(row["total"]) if row else 0
            if total >= cost_limit:
                issues.append(
                    {
                        "id": signature("daily_cost_high", today),
                        "kind": "daily_cost_high",
                        "severity": "warning",
                        "day": today,
                        "amount": total,
                        "threshold": cost_limit,
                    }
                )

        counts = {}
        for item in issues:
            counts[item["kind"]] = counts.get(item["kind"], 0) + 1

        return {
            "ok": len(issues) == 0,
            "scannedAt": now_dt.isoformat(timespec="seconds"),
            "dataDir": str(data_dir.resolve()),
            "fingerprint": data_fingerprint(data_dir),
            "issueCount": len(issues),
            "counts": counts,
            "issues": issues,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only health sentinel for Trupic SQLite data directory."
    )
    parser.add_argument(
        "--data-dir",
        default=os.getenv("TRUPIC_DATA", ".trupic"),
        help="Path to TRUPIC_DATA directory (default: TRUPIC_DATA or .trupic)",
    )
    parser.add_argument(
        "--out",
        default="",
        help="Output directory for issues.json and state.json (must be outside --data-dir)",
    )
    parser.add_argument("--once", action="store_true", help="Run a single scan and exit")
    parser.add_argument("--force", action="store_true", help="Scan even if DB fingerprint unchanged")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON output")
    parser.add_argument(
        "--queue-wait",
        type=int,
        default=300,
        help="Seconds before a queued/running job is flagged (default: 300)",
    )
    parser.add_argument(
        "--cost",
        type=int,
        default=None,
        help="Optional daily provider_bill amount threshold",
    )
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir).resolve()
    out_dir = Path(args.out).resolve() if args.out else None

    if out_dir is not None and _is_inside(out_dir, data_dir):
        msg = f"Refusing --out inside --data-dir ({out_dir} is inside {data_dir})"
        if args.as_json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        else:
            print(msg, file=sys.stderr)
        return 2

    fp = data_fingerprint(data_dir)
    state_file = (out_dir / "state.json") if out_dir else None
    if not args.force and state_file and state_file.is_file():
        try:
            prev = json.loads(state_file.read_text(encoding="utf-8"))
        except ValueError:
            prev = {}
        if prev.get("fingerprint") == fp and not prev.get("hasActiveQueue"):
            report = {
                "ok": True,
                "changed": False,
                "fingerprint": fp,
                "issueCount": 0,
                "issues": [],
            }
            if args.as_json:
                print(json.dumps(report, ensure_ascii=False))
            else:
                print("Trupic Sentinel: no changes since last scan.")
            return 0

    report = scan(data_dir, queue_wait_s=args.queue_wait, cost_limit=args.cost)
    report["changed"] = True

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "issues.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        has_active_queue = any(i["kind"] == "queue_wait" for i in report.get("issues", []))
        (out_dir / "state.json").write_text(
            json.dumps(
                {
                    "fingerprint": report.get("fingerprint", fp),
                    "scannedAt": report.get("scannedAt"),
                    "hasActiveQueue": has_active_queue,
                    "issueCount": report.get("issueCount", 0),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        if report["ok"]:
            print(f"Trupic Sentinel: OK ({report['scannedAt']})")
        else:
            print(
                f"Trupic Sentinel: {report['issueCount']} issue(s) found ({report['scannedAt']})"
            )
            for issue in report["issues"]:
                print(f"  - [{issue['severity']}] {issue['kind']} x{issue.get('count', 1)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
