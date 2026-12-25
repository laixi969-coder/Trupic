"""Render the approved illustration strokes, captions and score to one 24 fps timeline."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import ImageDraw

from . import knowledge_visuals as kv
from .film_edit import AUDIO_BITRATE, BT709_TAGS, BT709_VF
from .sketch import Sketch
from .typography import Typesetter


def _board(content, shot, index, count, size, types, terms):
    w, h = size
    paper, accent, sage, clay = kv.palette(content)
    page = Sketch(size, paper, types)
    page.layer("heading")
    page.text(
        content["title"] if index else "",
        (0.07 * w, 0.028 * h, 0.66 * w, 0.089 * h),
        min(w, h) * 0.037,
        accent,
    )
    page.text(
        f"{index + 1} / {count}",
        (0.71 * w, 0.028 * h, 0.93 * w, 0.089 * h),
        min(w, h) * 0.032,
        accent,
        align="right",
    )
    page.rect(0.07 * w, 0.10 * h, 0.86 * w, 2, accent)
    wide = w > h
    art_box = (
        (0.07 * w, 0.17 * h, 0.42 * w, 0.56 * h)
        if wide
        else (0.09 * w, 0.17 * h, 0.82 * w, 0.39 * h)
    )
    tx, ty, tw, th = (
        (0.53 * w, 0.17 * h, 0.41 * w, 0.54 * h)
        if wide
        else (0.075 * w, 0.605 * h, 0.85 * w, 0.22 * h)
    )
    page.rounded_rect(*art_box, (sage, clay, "#f5e6c4", "#d6e5dc")[index % 4], radius=22, shadow=True)
    page.layer("caption")
    page.text(
        shot["line"],
        (tx, ty, tx + tw, ty + th),
        min(w, h) * (0.088 if index == 0 else 0.071),
        role="serif" if index == 0 else "body",
        highlight="#f7df7c" if index > 0 else None,
    )
    if terms:
        page.text(terms, (0.07 * w, 0.825 * h, 0.94 * w, 0.89 * h), min(w, h) * 0.03)
    kv._footer(page, content, "", 0.90 * h, w, h)
    background = page.image.copy()
    svg = page.svg_bytes()
    page.layer("illustration")
    first = len(page.elements)
    x, y, aw, ah = art_box
    if index == 0:
        page.art("reader", (x, y + ah * 0.07, aw * 0.60, ah * 0.86))
        page.art(
            kv._subject(shot["line"], content["title"], "notes"),
            (x + aw * 0.52, y + ah * 0.22, aw * 0.46, ah * 0.64),
        )
    else:
        name = kv._subject(
            shot["line"], content["title"], ("lens", "notes", "tag")[(index - 1) % 3]
        )
        page.art(name, (x + aw * 0.06, y + ah * 0.03, aw * 0.88, ah * 0.94))
    paths = []
    for el in page.elements[first:]:
        paths.append(
            {
                "points": [
                    [round(el["x"] + a, 2), round(el["y"] + b, 2)]
                    for a, b in el["points"]
                ],
                "strokeColor": el["strokeColor"],
                "strokeWidth": el["strokeWidth"],
                "backgroundColor": el["backgroundColor"],
            }
        )
    return page, background, svg, paths


def _stroke_frame(base, paths, progress):
    image = base.copy()
    draw = ImageDraw.Draw(image)
    for path, amount in zip(
        paths, (progress * len(paths) - i for i in range(len(paths)))
    ):
        if amount <= 0:
            break
        points = [tuple(p) for p in path["points"]]
        if amount >= 1:
            if path["backgroundColor"] != "transparent":
                draw.polygon(points, fill=path["backgroundColor"])
        else:
            last = amount * (len(points) - 1)
            n = int(last)
            p, q = points[n], points[n + 1]
            points = [
                *points[: n + 1],
                tuple(a + (b - a) * (last - n) for a, b in zip(p, q)),
            ]
        draw.line(
            points,
            fill=path["strokeColor"],
            width=round(path["strokeWidth"]),
            joint="curve",
        )
    return image


def _save_project(folder, tmp, timeline, srt):
    size = {"x": timeline["width"], "y": timeline["height"]}
    package = {
        "name": "trupic-knowledge-animation",
        "private": True,
        "scripts": {"dev": "vite", "build": "vite build"},
        "dependencies": {
            f"@motion-canvas/{name}": "3.17.2"
            for name in ("core", "2d", "ui", "vite-plugin")
        },
        "devDependencies": {"vite": "^5.4.0"},
    }
    with ZipFile(folder / "edit.zip", "w", ZIP_DEFLATED) as z:
        for file in tmp.iterdir():
            if file.suffix == ".svg":
                z.write(file, "src/boards/" + file.name)
        z.write(tmp / "score.wav", "src/score.wav")
        z.write(
            Path(__file__).parent / "illustrations/knowledge-scene.ts", "src/scene.ts"
        )
        z.writestr("src/timeline.json", json.dumps(timeline, ensure_ascii=False))
        z.writestr("captions.srt", srt)
        z.writestr("package.json", json.dumps(package, indent=2))
        z.writestr(
            "vite.config.ts",
            "import motionCanvas from '@motion-canvas/vite-plugin';\nexport default {plugins: [motionCanvas()]};\n",
        )
        z.writestr(
            "src/project.ts",
            "import {makeProject} from '@motion-canvas/core';\nimport scene from './scene?scene';\n"
            "import audio from './score.wav?url';\nexport default makeProject({scenes:[scene], audio});\n",
        )
        z.writestr(
            "src/project.meta",
            json.dumps(
                {
                    "version": 1,
                    "shared": {"size": size},
                    "preview": {"fps": 24},
                    "rendering": {"fps": 24},
                }
            ),
        )
        z.writestr(
            "使用说明.txt",
            "解压后在本目录运行 npm install 和 npm run dev 打开 Motion Canvas。每镜文字在 src/boards 的 SVG 中，绘制顺序、线条和时长在 src/timeline.json。",
        )


def render(folder, plan, copy, custom_font=None):
    from .media import soundtrack

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("科普动画导出需要 FFmpeg。")
    out = plan["output"]
    size = w, h = out["width"], out["height"]
    content = plan["knowledgeVisual"]
    shots = copy["storyboard"]
    types = Typesetter(custom_font)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "copy.txt").write_text(
        "\n\n".join(copy[k] for k in ("title", "body", "cta") if copy.get(k)),
        encoding="utf-8",
    )
    frames, timeline, cues = [], [], []
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        tmp = Path(temp)
        soundtrack(
            tmp / "score.wav",
            duration=out["duration"],
            cuts=[s["start"] for s in shots],
        )
        cmd = [
            ffmpeg,
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-r",
            "24",
            "-i",
            "pipe:0",
            "-i",
            str(tmp / "score.wav"),
            "-vf",
            BT709_VF,
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            *BT709_TAGS,
            "-c:a",
            "aac",
            "-b:a",
            AUDIO_BITRATE,
            "-movflags",
            "+faststart",
            str(tmp / "film.mp4"),
        ]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as encoder:
            try:
                for i, shot in enumerate(shots):
                    page, base, svg, paths = _board(
                        content, shot, i, len(shots), size, types, copy.get("terms")
                    )
                    nframes = (shot["end"] - shot["start"]) * 24
                    draw_frames = min(42, nframes // 2)
                    # The opening frame already contains the first complete contour.
                    start_ink = min(.40, max(.18, 1 / max(1, len(paths))))
                    name = f"shot-{i + 1}.svg"
                    (tmp / name).write_bytes(svg)
                    timeline.append(
                        dict(
                            shot, board=name, paths=paths, startInk=start_ink, drawSeconds=draw_frames / 24
                        )
                    )
                    start, end = shot["start"], shot["end"]
                    caption = shot["line"]
                    if i == len(shots) - 1 and (terms := copy.get("terms")) and terms not in caption:
                        caption += "\n" + terms
                    cues.append(
                        f"{i + 1}\n00:{start//60:02d}:{start%60:02d},000 --> "
                        f"00:{end//60:02d}:{end%60:02d},000\n{caption}\n"
                    )
                    thumb = page.image.resize((80, 80))
                    entry = {
                        "size": size,
                        "product": None,
                        "movement": 0,
                        "text": list(types.audit_text),
                        "preview": thumb,
                    }
                    if i == 0:
                        page.image.save(
                            folder / "poster.png", dpi=(out["dpi"], out["dpi"])
                        )
                        frames.append(entry)
                    sequence = []
                    still = page.image.tobytes()
                    for tick in range(nframes):
                        if tick < draw_frames:
                            progress = 1 - (1 - start_ink) * (1 - tick / draw_frames) ** 2
                            im = _stroke_frame(base, paths, progress)
                            sequence.append(im.resize((80, 80)))
                            encoder.stdin.write(im.tobytes())
                        else:
                            sequence.append(thumb)
                            encoder.stdin.write(still)
                    frames.append(
                        dict(
                            entry,
                            startFrame=start * 24,
                            frameCount=nframes,
                            sequence=sequence,
                        )
                    )
            finally:
                encoder.stdin.close()
            if encoder.wait(timeout=120):
                raise ValueError("科普动画编码失败。")
        srt = "\n".join(cues)
        (folder / "captions.srt").write_text(srt, encoding="utf-8")
        _save_project(folder, tmp, {"width": w, "height": h, "shots": timeline}, srt)
        (tmp / "film.mp4").replace(folder / "video.mp4")
    return {
        "frames": frames,
        "videoRenderer": "搭两把手手绘分镜 · FFmpeg",
        "fonts": sorted(types.used),
        "fallback": types.fallback_used,
        "poster": "poster.png",
        "download": "video.mp4",
    }
