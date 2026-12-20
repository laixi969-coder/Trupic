"""Provider keys are sealed before they reach disk once TRUPIC_SECRET_KEY is set.

Local development may omit the key. Production requires a separate, strong key.
"""

import base64
from contextvars import ContextVar
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "sealed:"
# Fields of integrations.json that hold credentials.
FIELDS = ("key", "visionKey", "imageKey", "pinToken")
_pending: ContextVar[str | None] = ContextVar("sealing_pending", default=None)


def _derive(raw):
    text = (raw or "").strip()
    return hashlib.sha256(text.encode()).digest() if text else None


def require_protection():
    production = (os.getenv("TRUPIC_ENV") == "production" or
                  os.getenv("TRUPIC_MODEL_STAGE") == "production" or
                  os.getenv("TRUPIC_COOKIE_SECURE") == "1" or
                  os.getenv("TRUPIC_HOST", "127.0.0.1") not in {"127.0.0.1", "localhost", "::1"})
    if production and len(os.environ.get("TRUPIC_SECRET_KEY", "").strip().encode()) < 32:
        raise ValueError("生产环境必须独立配置至少 32 字节的 TRUPIC_SECRET_KEY。")
    return production


def _key():
    return _derive(os.environ.get("TRUPIC_SECRET_KEY", ""))


def _decrypt_keys():
    """Return primary key first, followed by optional previous key for zero-downtime rotation."""
    keys = []
    for name in ("TRUPIC_SECRET_KEY", "TRUPIC_SECRET_KEY_PREVIOUS"):
        if derived := _derive(os.environ.get(name, "")):
            if derived not in keys:
                keys.append(derived)
    return keys


def _fail(message):
    # sqlite3 replaces a function's exception with a generic error; keep the reason per thread/context.
    _pending.set(message)
    raise ValueError(message)


def wrap_error(exc):
    """Return the stored reason when a sealing function failed inside SQLite."""
    reason = _pending.get()
    _pending.set(None)
    if reason and "user-defined function raised exception" in str(exc):
        return ValueError(reason)
    return exc


def seal(value):
    """AES-GCM with a fresh nonce; safe to call on plaintext, sealed text or empties."""
    require_protection()
    if not value or value.startswith(PREFIX) or not (key := _key()):
        return value
    nonce = os.urandom(12)
    sealed = AESGCM(key).encrypt(nonce, value.encode(), None)
    return PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()


def unseal(value):
    if not value or not value.startswith(PREFIX):
        return value
    keys = _decrypt_keys()
    if not keys:
        return _fail("供应商密钥已加密保存，但服务未设置 TRUPIC_SECRET_KEY，无法读取。")
    try:
        blob = base64.urlsafe_b64decode(value[len(PREFIX):])
        if len(blob) < 28:
            raise ValueError("short ciphertext")
    except ValueError:
        return _fail("TRUPIC_SECRET_KEY 与加密这些供应商密钥时使用的值不同，无法读取。")
    nonce, ciphertext = blob[:12], blob[12:]
    for key in keys:
        try:
            return AESGCM(key).decrypt(nonce, ciphertext, None).decode()
        except (InvalidTag, ValueError):
            continue
    return _fail("TRUPIC_SECRET_KEY 与加密这些供应商密钥时使用的值不同，无法读取。")


def register(connection):
    connection.create_function("seal_key", 1, seal)
    connection.create_function("unseal_key", 1, unseal)


# Reads go through the view and see plaintext; every write seals key material.
PROVIDER_VIEW = """
CREATE VIEW IF NOT EXISTS model_provider AS SELECT p.rowid AS rowid,id,label,url,unseal_key(key) AS key,text,vision,
    unseal_key(connections) AS connections FROM model_provider_sealed p;
CREATE TRIGGER IF NOT EXISTS model_provider_insert INSTEAD OF INSERT ON model_provider BEGIN
    INSERT INTO model_provider_sealed(id,url,key,text,vision,label,connections) VALUES(NEW.id,
        COALESCE(NEW.url,''),seal_key(COALESCE(NEW.key,'')),COALESCE(NEW.text,''),COALESCE(NEW.vision,''),
        COALESCE(NEW.label,''),seal_key(COALESCE(NEW.connections,'{}')));
END;
CREATE TRIGGER IF NOT EXISTS model_provider_update INSTEAD OF UPDATE ON model_provider BEGIN
    UPDATE model_provider_sealed SET url=COALESCE(NEW.url,OLD.url),
        key=seal_key(COALESCE(NEW.key,OLD.key)),text=COALESCE(NEW.text,OLD.text),vision=COALESCE(NEW.vision,OLD.vision),
        label=COALESCE(NEW.label,OLD.label),connections=seal_key(COALESCE(NEW.connections,OLD.connections))
    WHERE id=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS model_provider_delete INSTEAD OF DELETE ON model_provider BEGIN
    DELETE FROM model_provider_sealed WHERE id=OLD.id;
END;
"""


def open_provider_table(c):
    """Move an existing plaintext table behind the sealing view exactly once."""
    kinds = {r["name"]: r["type"] for r in c.execute("SELECT name,type FROM sqlite_master")}
    if kinds.get("model_provider") == "table":
        c.execute("ALTER TABLE model_provider RENAME TO model_provider_sealed")
    c.executescript(PROVIDER_VIEW)



def protect_existing(data, *, rotate=False, verify_only=False):
    """Preflight every stored value before writing, then atomically replace each store."""
    import json
    import sqlite3
    import tempfile
    from contextlib import closing

    if not _key():
        raise ValueError("先配置 TRUPIC_SECRET_KEY 再迁移密钥。")

    if not (data / "studio.sqlite3").is_file():
        raise ValueError("请指定现有数据目录。")

    def protected(value):
        if not value:
            return value
        plain = unseal(value)
        if verify_only and not value.startswith(PREFIX) and require_protection():
            raise ValueError("备份中的凭据尚未加密。")
        if value.startswith(PREFIX) and not rotate:
            return value
        return seal(plain)

    path = data / "integrations.json"
    config = json.loads(path.read_text()) if path.exists() else {}
    updated = {k: protected(v) if k in FIELDS else v for k, v in config.items()}
    with closing(sqlite3.connect(data / "studio.sqlite3", timeout=15)) as c, c:
        c.execute("BEGIN IMMEDIATE")
        for table, field in (("model_provider_sealed", "key"), ("model_provider_sealed", "connections"),
                             ("staff_mfa", "secret")):
            if table == "staff_mfa" and not c.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                continue  # pre-MFA snapshots
            for rowid, value in c.execute(f"SELECT rowid,{field} FROM {table}").fetchall():
                wrapped = protected(value)
                if value != wrapped and not verify_only:
                    c.execute(f"UPDATE {table} SET {field}=? WHERE rowid=?", (wrapped, rowid))
        if config != updated and not verify_only:
            with tempfile.NamedTemporaryFile(mode="w", dir=data, delete=False) as f:
                json.dump(updated, f)
            os.replace(f.name, path)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="停写后轮换供应商连接与两步验证密钥，并只用新密钥复验。")
    parser.add_argument("data", type=Path)
    args = parser.parse_args()
    os.environ["TRUPIC_ENV"] = "production"
    require_protection()
    protect_existing(args.data, rotate=True)
    os.environ.pop("TRUPIC_SECRET_KEY_PREVIOUS", None)
    protect_existing(args.data, verify_only=True)
    print("轮换完成，新密钥回读通过。")
