"""Bind merchant-owned footage to frame-exact OpenMontage cuts."""

import json
import math
import re
import shutil
import subprocess
import zipfile
from functools import lru_cache
from pathlib import Path

from flask import jsonify, request
from jsonschema import Draft202012Validator

from . import object_storage
from .film_timing import FPS, frame_count
from .store import DATA, db, ident, now


SCHEMAS = Path(__file__).resolve().parents[1] / "integrations/openmontage/schemas/artifacts"
MOV_INPUT = ["-protocol_whitelist", "file", "-f", "mov"]


def probe_upload(path, label):
    result = subprocess.run(
        ["ffprobe", "-v", "error", *MOV_INPUT, "-select_streams", "v:0", "-show_entries",
         "stream=width,height:format=duration", "-of", "json", str(path)],
        capture_output=True, check=True, timeout=10,
    )
    info = json.loads(result.stdout)
    stream = info["streams"][0]
    try:
        duration = float(info["format"]["duration"])
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError(f"无法读取{label}的时长。") from exc
    if not 1 <= duration <= 120 or not 0 < stream["width"] * stream["height"] <= 4096 * 2160:
        raise ValueError(f"{label}须为 1–120 秒，画面最大支持 4K。")
    return duration


def register(app, services):
    @app.post("/api/film-clips")
    def upload_film_clip():
        tenant = services["reqtenant"]()
        video = request.files.get("video")
        if not video or request.form.get("use") != "include-in-film":
            raise ValueError("请选择有权剪入成片的实拍视频。")
        clip_id = ident()
        folder = DATA / tenant / "film-clips" / clip_id
        folder.mkdir(parents=True)
        try:
            source = folder / "upload.mov"
            target = folder / "clip.mp4"
            video.save(source)
            probe_upload(source, "实拍视频")
            subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *MOV_INPUT, "-threads", "2",
                 "-i", str(source), "-map", "0:v:0", "-an", "-map_metadata", "-1", "-vf",
                 "fps=24,scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease:"
                 "force_divisible_by=2,setsar=1", "-frames:v", str(120 * FPS), "-c:v", "libx264",
                 "-threads", "2", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(target)],
                check=True, capture_output=True, timeout=120,
            )
            frames = int(subprocess.check_output(
                ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames",
                 "-of", "default=nw=1:nk=1", str(target)], timeout=10,
            ))
            if frames < FPS:
                raise ValueError("实拍画面不足一秒。")
            source.unlink()
            name = Path(video.filename or "商品实拍").name[:100]
            with db(True) as c:
                object_storage.enqueue(c, folder, [target.name])
                c.execute("INSERT INTO film_clip VALUES(?,?,?,?,?)", (clip_id, tenant, name, frames, now()))
        except Exception as exc:
            shutil.rmtree(folder, ignore_errors=True)
            if isinstance(exc, (subprocess.SubprocessError, IndexError, KeyError, OSError)):
                raise ValueError("无法读取实拍视频，请选择可播放的 MP4 或 MOV。") from exc
            raise
        return jsonify(id=clip_id, name=name, frames=frames, duration=frames / FPS)


def bind(c, tenant, requested, duration, owner):
    count = {9: 3, 15: 3, 30: 5, 45: 7}[duration]
    if not isinstance(requested, list) or len(requested) > count:
        raise ValueError("请按当前时长选择实拍镜头。")
    bindings = {}
    for item in requested:
        if not isinstance(item, dict):
            raise ValueError("实拍分镜格式无效。")
        shot, clip_id, start = item.get("shot"), item.get("id"), item.get("start", 0)
        if type(shot) is not int or not 1 <= shot <= count or shot in bindings:
            raise ValueError("同一镜头只能选一段实拍，请核对镜头编号。")
        if not isinstance(clip_id, str) or not re.fullmatch(r"[a-f0-9]{32}", clip_id):
            raise ValueError("请选择已上传的实拍素材。")
        row = owner(c, "film_clip", clip_id, tenant)
        if type(start) not in (float, int) or not 0 <= start < row["frames"] / FPS:
            raise ValueError(f"第 {shot} 镜的起点超出实拍时长。")
        first = math.floor(start * FPS)
        bindings[shot] = dict(shot=shot, id=clip_id, name=row["name"], startFrame=first, frames=row["frames"])
    return [bindings[n] for n in sorted(bindings)]


def assign(shots, bindings):
    for binding in bindings:
        shot = shots[binding["shot"] - 1]
        start = binding["startFrame"]
        length = min(frame_count(shot), binding["frames"] - start)
        shot["footage"] = dict(id=binding["id"], name=binding["name"], startFrame=start, frames=length)
        shot["camera"] = "实拍剪入"
        shot["purpose"] = f"从《{binding['name']}》的 {start / FPS:.2f} 秒起取 {length / FPS:.2f} 秒画面。"
        if length < frame_count(shot):
            shot["purpose"] += "余下时间接回本镜原有画面。"
    return shots


def prepare_sources(shots, root, tmp, dims):
    """Decode only selected source ranges, preserving the entire recorded field of view."""
    sources = {}
    width, height = dims
    for shot in shots:
        clip = shot.get("footage")
        if not clip:
            continue
        path = root / clip["id"] / "clip.mp4"
        if not path.is_file():
            object_storage.restore_ready_file(path)
        if not path.is_file():
            raise ValueError("本镜授权的实拍文件暂不可用，请恢复素材后重试。")
        folder = tmp / f"clip-{shot['start']}"
        folder.mkdir()
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-ss", f"{clip['startFrame'] / FPS:.9f}",
             "-i", str(path), "-map", "0:v:0", "-an", "-frames:v", str(clip["frames"]), "-vf",
             f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
             f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x171c19,setsar=1",
             "-q:v", "2", "-threads", "2", "-start_number", "0", str(folder / "%04d.jpg")],
            check=True, capture_output=True, timeout=90,
        )
        if len(list(folder.glob("*.jpg"))) != clip["frames"]:
            raise ValueError("实拍素材的可解码画面不足，无法按确认时长交付。")
        sources[clip["id"]] = path
    return sources


@lru_cache(maxsize=4)
def validator(name):
    path = SCHEMAS / (name + ".schema.json")
    if not path.is_file():
        raise ValueError("商品分镜组件尚未安装，请运行 npm run setup。")
    return Draft202012Validator(json.loads(path.read_text()))


def archive_plan(archive, shots, sources, runtime, captions=()):
    scenes, assets, cuts, overlays = [], [], [], []

    def include_overlay(scene_id, path, start, end):
        asset_id = Path(path).stem
        assets.append(dict(id=asset_id, scene_id=scene_id, type="image", path=path, source_tool="trupic"))
        overlays.append(dict(asset_id=asset_id, start_seconds=start, end_seconds=end, position=dict(x=0, y=0)))

    for index, shot in enumerate(shots, 1):
        scene_id = f"shot-{index}"
        first, end = shot["start"], shot["end"]
        intent = shot.get("purpose") or shot["camera"]
        clip = shot.get("footage")
        role = "introduce_subject" if index == 1 else "call_to_action" if index == len(shots) else "evidence"
        scenes.append(dict(id=scene_id, type="broll" if clip else "animation", description=shot["line"] or intent,
                           shot_intent=f"用商家实拍展示「{shot['line']}」。" if clip and shot["line"] else intent,
                           movement=shot["camera"], narrative_role=role, start_seconds=first, end_seconds=end))
        include_overlay(scene_id, f"title-{index}.png", first, end)
        if clip:
            asset_id = f"{scene_id}-footage"
            path = f"sources/{clip['id']}.mp4"
            assets.append(dict(id=asset_id, scene_id=scene_id, type="video", path=path, source_tool="merchant-upload",
                               generation_summary=clip["name"]))
            cuts.append(dict(id=asset_id, source=asset_id, in_seconds=clip["startFrame"] / FPS,
                             out_seconds=(clip["startFrame"] + clip["frames"]) / FPS, reason=intent))
            first += clip["frames"] / FPS
        if first < end:
            asset_id = f"{scene_id}-picture"
            assets.append(dict(id=asset_id, scene_id=scene_id, type="video", path="picture.mp4", source_tool="trupic"))
            cuts.append(dict(id=asset_id, source=asset_id, in_seconds=first, out_seconds=end, reason=intent))
    for cue, _ in captions:
        include_overlay(scenes[cue["shotIndex"]]["id"], cue["layer"], cue["startFrame"] / FPS, cue["endFrame"] / FPS)
    assets.append(dict(id="mix", scene_id=scenes[0]["id"], type="audio", path="soundtrack.wav", source_tool="trupic"))
    documents = {
        "scene_plan": dict(version="1.0", scenes=scenes),
        "asset_manifest": dict(version="1.0", assets=assets),
        "edit_decisions": dict(version="1.0", cuts=cuts, overlays=overlays, render_runtime=runtime, renderer_family="product-reveal",
                               audio=dict(music=dict(asset_id="mix", volume=1, fade_in_seconds=0, fade_out_seconds=0, ducking=False)),
                               subtitles=dict(enabled=False, source="captions.srt"), metadata=dict(fps=FPS)),
    }
    if sources:
        from integrations.openmontage.lib.source_media_review import review_source_media
        paths = {str(path): f"sources/{clip_id}.mp4" for clip_id, path in sources.items()}
        report = review_source_media(list(sources.values()), {}, tool_registry={})
        for entry in report["files"]:
            entry["path"] = paths[entry["path"]]
        documents["source_media_review"] = report
    for name, document in documents.items():
        validator(name).validate(document)
        archive.writestr(name + ".json", json.dumps(document, ensure_ascii=False, indent=2))
    for clip_id, path in sources.items():
        archive.write(path, f"sources/{clip_id}.mp4", compress_type=zipfile.ZIP_STORED)
