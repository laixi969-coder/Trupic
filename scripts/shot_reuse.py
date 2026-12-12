"""Read-only UP-05 readiness check. Never returns a merchant's text, filenames or media."""

import argparse
import hashlib
import json
import re
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path

INTENT = re.compile(
    r"(?:换|替换|改|重做|重拍|剪入).{0,8}第?[二2](?:个)?镜|第?[二2](?:个)?镜.{0,8}(?:换|改|重做|重拍|剪入)"
)


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect_package(folder, workspace, work, version):
    """A shot number alone is ambiguous across versions. Pin its boundaries and source bytes."""
    with zipfile.ZipFile(folder / "edit.zip") as archive:
        timeline = json.loads(archive.read("timeline.json"))
        shots = timeline["shots"]
        if len(shots) < 3 or timeline["fps"] != 24:
            raise ValueError("不支持的时间线")
        end = 0
        manifest = []
        for number, shot in enumerate(shots, 1):
            first, stop = shot["startFrame"], shot["endFrameExclusive"]
            if shot["shot"] != number or first != end or stop <= first:
                raise ValueError("镜头顺序或边界有误")
            end = stop
            item = {
                "key": f"{work}:v{version}:shot-{number}:{first}-{stop}",
                "frames": stop - first,
            }
            if clip := shot.get("footage"):
                cid = clip["id"]
                if not re.fullmatch("[a-f0-9]{32}", cid):
                    raise ValueError("素材编号有误")
                with (
                    archive.open(f"sources/{cid}.mp4") as saved,
                    (workspace / "film-clips" / cid / "clip.mp4").open("rb") as source,
                ):
                    checksum = digest(saved)
                    if checksum != digest(source):
                        raise ValueError("素材版本不符")
                item.update(
                    source=checksum, start=clip["startFrame"], used=clip["frames"]
                )
            manifest.append(item)
        locks = {}
        for name in (
            "picture.mp4",
            "soundtrack.wav",
            "captions.srt",
            *(s["titleLayer"] for s in shots),
        ):
            with archive.open(name) as stream:
                locks[name] = digest(stream)
        if not (folder / "video.mp4").is_file():
            raise ValueError("缺失历史成片")
        return {"shots": manifest, "locks": locks, "totalFrames": end}


def audit(root):
    counts = Counter()
    with closing(
        sqlite3.connect(
            (root / "studio.sqlite3").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as c:
        c.create_function(
            "intent", 1, lambda text: int(bool(INTENT.search(str(text or ""))))
        )
        turns, hits, users = c.execute("""
            SELECT count(*),coalesce(sum(hit),0),count(distinct case when hit then tenant end)
            FROM (SELECT v.tenant,intent(json_extract(m.content,'$.text')) hit
            FROM agent_message m JOIN conversation v ON v.id=m.conversation WHERE m.role='user')""").fetchone()
        for (
            tenant,
            work,
            n,
        ) in c.execute("""SELECT w.tenant,w.id,v.n FROM work w JOIN version v ON w.id=v.work
                WHERE w.kind='video' AND NOT EXISTS(SELECT 1 FROM work_trash h WHERE h.work=w.id)"""):
            counts["versions"] += 1
            workspace = root / tenant
            try:
                result = inspect_package(
                    workspace / "works" / work / str(n), workspace, work, n
                )
            except (KeyError, OSError, ValueError, TypeError, zipfile.BadZipFile):
                counts["unverified"] += 1
                continue
            counts["readable"] += 1
            counts["boundSources"] += sum("source" in s for s in result["shots"])
            counts["totalFrames"] += result["totalFrames"]
            counts["secondShotFrames"] += result["shots"][1]["frames"]
    return {
        "userTurns": turns,
        "possibleRequests": hits,
        "matchingWorkspaces": users,
        "packages": dict(counts),
        "incrementalCost": None,
        "note": "仅为对话关键词线索。镜头帧数不能折算为节省的费用，继续使用原修改流程。",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    print(json.dumps(audit(parser.parse_args().data), ensure_ascii=False, indent=2))
