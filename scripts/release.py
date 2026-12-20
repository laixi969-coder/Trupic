"""Stage one immutable release, or activate a staged version (including a rollback)."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.error import URLError
from urllib.request import urlopen

REPO = Path(__file__).resolve().parents[1]


def clean_revision():
    if subprocess.check_output(["git", "status", "--porcelain", "--ignore-submodules=none",
                                "--", ".", ":(exclude).workbuddy"], cwd=REPO):
        raise SystemExit("请从干净的提交构建，包含子模块。")
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()


def artifact_digest(root):
    digest = hashlib.sha256()
    for file in sorted(root.rglob("*")):
        if file.is_symlink():
            raise ValueError("发布包不应包含软链接")
        if file.is_file():
            digest.update(file.relative_to(root).as_posix().encode() + b"\0")
            with file.open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.hexdigest()


def checked_stage(surface, target):
    revision = clean_revision()
    site = target.parents[1]
    proof = site / ".verified"
    proof.mkdir(exist_ok=True)
    subprocess.run([".venv/bin/python", "scripts/verify_release.py"], cwd=REPO, check=True)
    if clean_revision() != revision:
        raise SystemExit("验收期间代码发生变化，请重新构建。")
    stage(surface, target.name, target)
    if clean_revision() != revision:
        raise SystemExit("构建期间代码发生变化，禁止启用。")
    (proof / target.name).write_text(json.dumps({"revision":revision, "digest":artifact_digest(target)}))


def checked_activate(surface, site, target):
    proof = site / ".verified" / target.name
    if (not proof.is_file() or not target.is_dir() or target.is_symlink() or
            json.loads(proof.read_text())["digest"] != artifact_digest(target)):
        raise SystemExit("版本未通过验收或产物已改变，禁止启用。")
    if surface == "core":
        subprocess.run([".venv/bin/python", "-m", "scripts.store_snapshot", "backup",
                        os.environ["TRUPIC_DATA"], os.environ["TRUPIC_BACKUP_ROOT"]], cwd=REPO, check=True)
    activate(surface, site / "current", target)


def stage(surface, version, target):
    if target.exists():
        raise SystemExit(f"版本已存在：{target}")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        output = Path(tmp) / "artifact"
        if surface == "core":
            output.mkdir()
            plugin = Path("integrations/openmontage")
            revision = subprocess.check_output(["git","rev-parse","HEAD:"+str(plugin)],cwd=REPO,text=True).strip()
            for repo, dest, ref, paths in (
                (REPO, output, "HEAD", ["server", "scripts", "public", ".agents", "requirements.txt",
                                       "package.json", "package-lock.json"]),
                (REPO / plugin, output / plugin, revision, []),
            ):
                dest.mkdir(exist_ok=True, parents=True)
                archive = Path(tmp) / "core.tar"
                subprocess.run(["git", "archive", "--output", str(archive), ref, *paths], cwd=repo, check=True)
                subprocess.run(["tar", "-xf", str(archive), "-C", str(dest)], check=True)
            (output / "VERSION").write_text(version)
        elif surface == "reports":
            package = output / "server"
            package.mkdir(parents=True)
            for name in ("__init__", "reports", "analytics", "operating_metrics", "response_headers"):
                shutil.copy2(REPO / "server" / (name + ".py"), package)
            (output / "VERSION").write_text(version)
        else:
            subprocess.run(["npm", "run", "build:" + surface, "--", "--outDir", str(output),
                            "--base", f"/releases/{version}/"], cwd=REPO, check=True)
            if f"/releases/{version}/" not in (output / "index.html").read_text():
                raise RuntimeError("构建产物缺少本版本的静态资源入口")
        output.rename(target)


def switch(link, target):
    # rename on one filesystem makes an index and all of its version references go live together.
    pending = link.with_name(".switch")
    pending.unlink(missing_ok=True)
    pending.symlink_to(target)
    pending.replace(link)


def restart_reports(version):
    restart_checked("reports", version, os.getenv("TRUPIC_REPORT_PORT", 7344), "/health")


def restart_core(version):
    restart_checked("core", version, os.getenv("PORT", 7342), "/api/health")


def restart_checked(service, version, port, path):
    subprocess.run(["systemctl", "restart", f"trupic-{service}.service"], check=True)
    for _ in range(30):
        try:
            with urlopen(f"http://127.0.0.1:{int(port)}{path}", timeout=1) as response:
                if json.load(response).get("version") == version:
                    return
        except (URLError, OSError, ValueError):
            pass
        time.sleep(0.3)
    raise RuntimeError(f"{service} 版本 {version} 未通过数据库就绪检查")


def activate(surface, link, target):
    if not target.is_dir():
        raise SystemExit(f"请先构建版本：{target.name}")
    previous = link.readlink() if link.is_symlink() else None
    switch(link, target.relative_to(link.parent))
    if surface in ("reports", "core"):
        restart = restart_reports if surface == "reports" else restart_core
        try:
            restart(target.name)
        except (OSError, subprocess.CalledProcessError, RuntimeError):
            if previous:
                switch(link, previous)
                restart(previous.name)
            else:
                link.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stage", "activate"))
    parser.add_argument("surface", choices=("merchant", "admin", "reports", "core"))
    parser.add_argument("version")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}", args.version):
        parser.error("版本号须为 1–80 个字母、数字、点、下划线或连字符")
    if not os.getenv("TRUPIC_RELEASE_ROOT"):
        parser.error("请设置 TRUPIC_RELEASE_ROOT")
    site = Path(os.environ["TRUPIC_RELEASE_ROOT"]).resolve() / args.surface
    target = site / "releases" / args.version
    target.parent.mkdir(parents=True, exist_ok=True)
    with (site / ".release.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == "stage":
            checked_stage(args.surface, target)
        else:
            checked_activate(args.surface, site, target)
    print(f"{args.surface} {args.action} {args.version}")


if __name__ == "__main__":
    main()
