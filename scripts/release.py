"""Stage one immutable release, or activate a staged version (including a rollback)."""

import argparse
import fcntl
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


def stage(surface, version, target):
    if target.exists():
        raise SystemExit(f"版本已存在：{target}")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        output = Path(tmp) / "artifact"
        if surface == "reports":
            package = output / "server"
            package.mkdir(parents=True)
            for name in ("__init__", "reports", "analytics", "operating_metrics"):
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
    subprocess.run(["systemctl", "restart", "trupic-reports.service"], check=True)
    port = int(os.getenv("TRUPIC_REPORT_PORT", 7344))
    for _ in range(30):
        try:
            with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                if json.load(response).get("version") == version:
                    return
        except (URLError, OSError, ValueError):
            pass
        time.sleep(0.3)
    raise RuntimeError(f"报表版本 {version} 未通过数据库就绪检查")


def activate(surface, link, target):
    if not target.is_dir():
        raise SystemExit(f"请先构建版本：{target.name}")
    previous = link.readlink() if link.is_symlink() else None
    switch(link, target.relative_to(link.parent))
    if surface == "reports":
        try:
            restart_reports(target.name)
        except (OSError, subprocess.CalledProcessError, RuntimeError):
            if previous:
                switch(link, previous)
                restart_reports(previous.name)
            else:
                link.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stage", "activate"))
    parser.add_argument("surface", choices=("merchant", "admin", "reports"))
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
            stage(args.surface, args.version, target)
        else:
            activate(args.surface, site / "current", target)
    print(f"{args.surface} {args.action} {args.version}")


if __name__ == "__main__":
    main()
