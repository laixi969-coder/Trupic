"""Persistent rate limiting, brute-force protection, security headers, password resets, and TOTP MFA."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import struct
import time
from urllib.parse import quote

from flask import abort

from . import sealing
from .store import now

OWNED_TABLES = frozenset({
    "agent_task",
    "agent_memory",
    "merchant_blind_review",
    "product_bundle",
    "asset",
    "brand_font",
    "business_todo",
    "content_plan",
    "conversation",
    "creative_run",
    "film_clip",
    "job",
    "knowledge_order",
    "offline_material",
    "purchase",
    "video_reference",
    "work",
})

SIGNIN_WINDOW_SECONDS = 600


def initialize(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS signin_attempt(
        id INTEGER PRIMARY KEY,
        source TEXT NOT NULL,
        scope TEXT NOT NULL,
        target TEXT NOT NULL,
        created REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS signin_attempt_key ON signin_attempt(source, scope, target, created);
    CREATE INDEX IF NOT EXISTS signin_attempt_target ON signin_attempt(scope, target, created);
    CREATE TABLE IF NOT EXISTS rate_bucket(
        id INTEGER PRIMARY KEY,
        bucket TEXT NOT NULL,
        created REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS rate_bucket_lookup ON rate_bucket(bucket, created);
    CREATE TABLE IF NOT EXISTS password_reset(
        token_hash TEXT PRIMARY KEY,
        tenant TEXT NOT NULL,
        expires TEXT NOT NULL,
        used_at TEXT,
        issued_by TEXT NOT NULL,
        created TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS password_reset_tenant ON password_reset(tenant, created);
    CREATE TABLE IF NOT EXISTS staff_mfa(
        actor TEXT PRIMARY KEY,
        secret TEXT NOT NULL,
        recovery_hashes TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 0,
        updated TEXT NOT NULL
    );
    """)


def signin_limit():
    raw = os.getenv("TRUPIC_SIGNIN_FAILURES")
    return int(raw) if raw is not None and raw != "" else 20


def check_signin(c, source, scope, target, *, limit=None, now_ts=None):
    cap = signin_limit() if limit is None else int(limit)
    if cap <= 0:
        return
    current = time.time() if now_ts is None else float(now_ts)
    cutoff = current - SIGNIN_WINDOW_SECONDS
    c.execute("DELETE FROM signin_attempt WHERE created<=?", (cutoff,))
    local_count = c.execute(
        "SELECT COUNT(*) FROM signin_attempt WHERE source=? AND scope=? AND target=? AND created>?",
        (source, scope, target, cutoff),
    ).fetchone()[0]
    if local_count >= cap:
        abort(429, description="尝试次数过多，请十分钟后再试。")
    # Distributed brute-force guard across IPs for the same account while staying lenient enough
    # not to lock out legitimate users from a few mistyped attempts.
    if target or scope == "staff":
        global_cap = max(cap * 3, 60)
        distributed = c.execute(
            "SELECT COUNT(*) FROM signin_attempt WHERE scope=? AND target=? AND created>?",
            (scope, target, cutoff),
        ).fetchone()[0]
        if distributed >= global_cap:
            abort(429, description="该账号短时间内登录失败次数过多，请十分钟后再试。")


def fail_signin(c, source, scope, target, *, limit=None, now_ts=None):
    cap = signin_limit() if limit is None else int(limit)
    if cap > 0:
        current = time.time() if now_ts is None else float(now_ts)
        c.execute(
            "INSERT INTO signin_attempt(source,scope,target,created) VALUES(?,?,?,?)",
            (source, scope, target, current),
        )


def clear_signin(c, source, scope, target):
    c.execute(
        "DELETE FROM signin_attempt WHERE source=? AND scope=? AND target=?",
        (source, scope, target),
    )


def is_loopback(source: str) -> bool:
    return not source or source.startswith("127.") or source == "::1"


def hit_rate_limit(c, bucket: str, limit: int, window_seconds: int, *, message="操作过于频繁，请稍后再试。"):
    """Persistent sliding-window rate limiter backed by SQLite."""
    if limit <= 0:
        return
    now_ts = time.time()
    cutoff = now_ts - window_seconds
    c.execute("DELETE FROM rate_bucket WHERE bucket=? AND created<=?", (bucket, cutoff))
    used = c.execute(
        "SELECT COUNT(*) FROM rate_bucket WHERE bucket=? AND created>?",
        (bucket, cutoff),
    ).fetchone()[0]
    if used >= limit:
        abort(429, description=message)
    c.execute("INSERT INTO rate_bucket(bucket,created) VALUES(?,?)", (bucket, now_ts))


def hash_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def issue_reset_token(c, tenant: str, issued_by: str, *, ttl_minutes: int = 30) -> tuple[str, str]:
    """Create a single-use, expiring password reset token and invalidate older unused ones."""
    token = secrets.token_urlsafe(24)
    expires = (dt.datetime.now(dt.UTC) + dt.timedelta(minutes=ttl_minutes)).isoformat(timespec="seconds")
    c.execute("DELETE FROM password_reset WHERE tenant=? AND used_at IS NULL", (tenant,))
    c.execute(
        "INSERT INTO password_reset(token_hash,tenant,expires,used_at,issued_by,created) VALUES(?,?,?,NULL,?,?)",
        (hash_token(token), tenant, expires, issued_by, now()),
    )
    return token, expires


def consume_reset_token(c, token: str) -> str:
    """Validate and atomically mark a reset token as consumed; returns tenant id."""
    if not isinstance(token, str) or not 16 <= len(token.strip()) <= 200:
        raise ValueError("重置链接或重置码无效。")
    digest = hash_token(token.strip())
    row = c.execute("SELECT * FROM password_reset WHERE token_hash=?", (digest,)).fetchone()
    if not row or row["used_at"] is not None:
        raise ValueError("重置码无效或已被使用，请重新申请。")
    if row["expires"] <= now():
        raise ValueError("重置码已过期，请重新申请。")
    updated = c.execute(
        "UPDATE password_reset SET used_at=? WHERE token_hash=? AND used_at IS NULL",
        (now(), digest),
    ).rowcount
    if not updated:
        raise ValueError("重置码已被使用，请重新申请。")
    return row["tenant"]


# --- RFC 6238 TOTP MFA (standard library only) ---

def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_code(secret_b32: str, *, for_time: float | None = None, step: int = 30, digits: int = 6) -> str:
    padded = secret_b32.strip().upper()
    padded += "=" * ((8 - len(padded) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    counter = int((time.time() if for_time is None else for_time) // step)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return f"{code:0{digits}d}"


def verify_totp(secret_b32: str, code: str, *, window: int = 1, for_time: float | None = None) -> bool:
    if not isinstance(code, str):
        return False
    cleaned = code.strip().replace(" ", "")
    if not (len(cleaned) == 6 and cleaned.isdigit()):
        return False
    base_time = time.time() if for_time is None else for_time
    for offset in range(-window, window + 1):
        expected = totp_code(secret_b32, for_time=base_time + offset * 30)
        if hmac.compare_digest(cleaned, expected):
            return True
    return False


def generate_recovery_codes(count: int = 8) -> list[str]:
    return [f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}" for _ in range(count)]


def mfa_uri(actor_label: str, secret_b32: str, issuer: str = "Trupic") -> str:
    return (
        f"otpauth://totp/{quote(issuer)}:{quote(actor_label)}"
        f"?secret={secret_b32}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
    )


def mfa_status(c, actor: str) -> dict:
    row = c.execute("SELECT enabled, recovery_hashes, updated FROM staff_mfa WHERE actor=?", (actor,)).fetchone()
    if not row:
        return {"enabled": False, "recoveryRemaining": 0, "updated": None}
    hashes = json.loads(row["recovery_hashes"] or "[]")
    return {"enabled": bool(row["enabled"]), "recoveryRemaining": len(hashes), "updated": row["updated"]}


def setup_mfa(c, actor: str, label: str) -> dict:
    secret_b32 = generate_totp_secret()
    codes = generate_recovery_codes(8)
    hashes = [hash_token(code.replace("-", "").upper()) for code in codes]
    c.execute(
        """INSERT INTO staff_mfa(actor,secret,recovery_hashes,enabled,updated) VALUES(?,?,?,0,?)
           ON CONFLICT(actor) DO UPDATE SET secret=excluded.secret,recovery_hashes=excluded.recovery_hashes,
           enabled=0,updated=excluded.updated""",
        (actor, sealing.seal(secret_b32), json.dumps(hashes), now()),
    )
    return {"secret": secret_b32, "otpauthUrl": mfa_uri(label, secret_b32), "recoveryCodes": codes}


def enable_mfa(c, actor: str, code: str) -> bool:
    row = c.execute("SELECT secret FROM staff_mfa WHERE actor=?", (actor,)).fetchone()
    if not row:
        raise ValueError("请先初始化两步验证密钥。")
    secret_b32 = sealing.unseal(row["secret"])
    if not verify_totp(secret_b32, code):
        raise ValueError("动态验证码不正确，请核对验证器时间后重试。")
    c.execute("UPDATE staff_mfa SET enabled=1,updated=? WHERE actor=?", (now(), actor))
    return True


def verify_mfa_challenge(c, actor: str, *, code: str = "", recovery_code: str = "") -> bool:
    """Verify TOTP or consume a single-use recovery code. Returns True if MFA not enabled or verified."""
    row = c.execute("SELECT secret, recovery_hashes, enabled FROM staff_mfa WHERE actor=?", (actor,)).fetchone()
    if not row or not row["enabled"]:
        return True
    secret_b32 = sealing.unseal(row["secret"])
    if code and verify_totp(secret_b32, code):
        return True
    if recovery_code:
        normalized = recovery_code.strip().replace("-", "").replace(" ", "").upper()
        digest = hash_token(normalized)
        hashes = json.loads(row["recovery_hashes"] or "[]")
        if digest in hashes:
            hashes.remove(digest)
            c.execute(
                "UPDATE staff_mfa SET recovery_hashes=?,updated=? WHERE actor=?",
                (json.dumps(hashes), now(), actor),
            )
            return True
    return False


def disable_mfa(c, actor: str, *, code: str = "", recovery_code: str = "") -> None:
    row = c.execute("SELECT enabled FROM staff_mfa WHERE actor=?", (actor,)).fetchone()
    if not row or not row["enabled"]:
        return
    if not verify_mfa_challenge(c, actor, code=code, recovery_code=recovery_code):
        raise ValueError("请提供有效的 6 位动态验证码或一次性恢复码以关闭两步验证。")
    c.execute("DELETE FROM staff_mfa WHERE actor=?", (actor,))
