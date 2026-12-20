"""Store-level backup and restore. Use a private encrypted backup volume, separate from production."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from cryptography.fernet import Fernet

from scripts.backup_db import hot_backup, sha256_file, KEY_TABLES
from server import sealing

DB = "studio.sqlite3"
SKIP = {"backups", "bin", "models", "tts_cache", "connection-probes", DB, DB+"-wal", DB+"-shm", DB+"-journal"}
PRIVATE = {"session.key", "admin.key", "billing.key", "integrations.json", "admin.email"}


def cipher():
    primary = os.getenv("TRUPIC_SECRET_KEY", "").strip()
    key = os.getenv("TRUPIC_BACKUP_KEY", "").strip()
    if not key or len(primary.encode()) < 32 or primary == key:
        raise ValueError("整店备份需要分别配置主密钥和独立的 Fernet 备份密钥。")
    return Fernet(key.encode())


def inspect_store(data):
    with closing(sqlite3.connect((data / DB).as_uri()+"?mode=ro", uri=True)) as c:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("数据库完整性检查失败")
        counts = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in KEY_TABLES}
        for tenant, asset in c.execute("SELECT tenant,id FROM asset"):
            if not (data / tenant / "assets" / asset / "original.png").is_file():
                raise RuntimeError("素材原图不完整，先从对象存储恢复再备份")
        for tenant, font, digest in c.execute("SELECT tenant,id,digest FROM brand_font"):
            file = data / tenant / "fonts" / font
            if not file.is_file() or sha256_file(file) != digest:
                raise RuntimeError("品牌字体不完整")
        for tenant, work, n, kind in c.execute(
                "SELECT w.tenant,w.id,v.n,w.kind FROM work w JOIN version v ON v.work=w.id"):
            filename = {"copy":"copy.txt", "poster":"poster.png", "video":"video.mp4"}[kind]
            if not (data / tenant / "works" / work / str(n) / filename).is_file():
                raise RuntimeError("缺少作品文件，不能标记为可恢复")
        if c.execute("SELECT 1 FROM bailian_billing_connection LIMIT 1").fetchone() and not (data/"billing.key").is_file():
            raise RuntimeError("缺少账单密钥")
    sealing.protect_existing(data, verify_only=True)
    return counts


def restore(archive, destination):
    if destination.exists():
        raise ValueError("恢复目标必须是新的空路径")
    box = cipher()
    manifest = json.loads(box.decrypt((archive / "manifest.enc").read_bytes()))
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "restore"
        stage.mkdir(mode=0o700)
        for name, digest in manifest["files"].items():
            source = archive / "files" / name
            target = stage / name
            if not target.resolve().is_relative_to(stage.resolve()) or source.is_symlink():
                raise ValueError("无效备份路径")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if sha256_file(target) != digest:
                raise RuntimeError("备份文件校验失败")
        for name, data in manifest["private"].items():
            if name not in PRIVATE:
                raise ValueError("无效配置项")
            (stage / name).write_text(data)
            (stage / name).chmod(0o600)
        counts = inspect_store(stage)
        if counts != manifest["counts"]:
            raise RuntimeError("恢复后业务表行数不一致")
        stage.rename(destination)
    return counts


def backup(data, out):
    box = cipher()
    if out.resolve().is_relative_to(data.resolve()):
        raise ValueError("备份目录应独立于应用数据目录")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as folder:
        tmp = Path(folder)
        stage = tmp / "snapshot"
        files = stage / "files"
        files.mkdir(mode=0o700, parents=True)
        stage.chmod(0o700)
        snapshot_started = dt.datetime.now(dt.UTC).isoformat()
        db, _ = hot_backup(data / DB, tmp)
        db.rename(files / DB)
        private = {}
        for source in data.rglob("*"):
            rel = source.relative_to(data)
            if rel.parts[0] in SKIP or source.name.endswith(".lock") or source.is_dir():
                continue
            if source.is_symlink() or not source.is_file():
                raise ValueError("备份数据目录包含特殊文件，请先检查")
            if rel.as_posix() in PRIVATE:
                private[source.name] = source.read_text()
                continue
            dest = files / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
        with closing(sqlite3.connect(files / DB)) as c:
            counts = {t:c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in KEY_TABLES}
        hashes = {p.relative_to(files).as_posix():sha256_file(p) for p in files.rglob("*") if p.is_file()}
        manifest = dict(files=hashes, counts=counts, private=private, snapshot_started=snapshot_started)
        (stage / "manifest.enc").write_bytes(box.encrypt(json.dumps(manifest).encode()))
        start = time.monotonic()
        restore(stage, tmp / "drill")
        elapsed = time.monotonic()-start
        (stage / "drill.json").write_text(json.dumps(dict(snapshotStarted=snapshot_started, restoreSeconds=elapsed)))
        destination = out / dt.datetime.now(dt.UTC).strftime("store-%Y%m%dT%H%M%S%fZ")
        stage.rename(destination)
    # Expire only snapshots produced by this installation after a successful restore drill.
    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    for old in out.glob("store-????????T????????????Z"):
        if old.is_symlink() or not (old / "manifest.enc").is_file():
            continue
        try:
            stamp = dt.datetime.strptime(old.name, "store-%Y%m%dT%H%M%S%fZ").replace(tzinfo=dt.UTC)
        except ValueError:
            continue
        if stamp < cutoff:
            # Other installations may share the volume. Never expire an unrecognized backup.
            from cryptography.fernet import InvalidToken
            try:
                box.decrypt((old / "manifest.enc").read_bytes())
            except InvalidToken:
                continue
            shutil.rmtree(old)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup","restore"])
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "backup":
        print("整店备份及隔离恢复验证成功", backup(args.source.resolve(),args.destination.resolve()))
    else:
        print("恢复完成",restore(args.source.resolve(),args.destination.resolve()))
