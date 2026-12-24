import math
import os
import re
import shutil
import subprocess
import tempfile
import wave
from contextlib import nullcontext
from .formats import output_spec
from pathlib import Path

import numpy as np
from PIL import (
    Image,
    ImageDraw,
    ImageEnhance,
    ImageFilter,
    ImageOps,
    UnidentifiedImageError,
)

ROOT = Path(__file__).resolve().parents[1]
VISUALS = ROOT / "public" / "visuals"
Image.MAX_IMAGE_PIXELS = 32_000_000
SIZES = {
    "portrait": (1080, 1440),
    "square": (1080, 1080),
    "story": (1080, 1920),
    "feed": (1080, 1350),
    "landscape": (1920, 1080),
}
PALETTES = {
    "台球": ("#0d3332", "#eae5c8", "#e1ab50"),
    "火锅": ("#8a2f1c", "#fff1d6", "#efb64e"),
    "饮品": ("#244e33", "#f4f2d6", "#d4e986"),
    "烘焙": ("#163956", "#fcf0d6", "#dbae6b"),
    "日常护理": ("#644654", "#f6ebe7", "#dbc4a6"),
}


def photo_layout_features(path):
    """Summarize the pixels that will be placed, ignoring transparent margins."""
    with Image.open(path) as source:
        source.thumbnail((192, 192), Image.Resampling.BOX)
        return layout_features(source.convert("RGBA"))


def layout_features(preview):
    bounds = preview.getchannel("A").getbbox()
    if not bounds:
        return {}
    preview = preview.crop(bounds).resize((64, 64), Image.Resampling.BOX)
    opacity = np.asarray(preview.getchannel("A")) > 160
    if not opacity.any():
        return {}
    grey = np.asarray(preview.convert("L"), dtype=float)
    visible = grey[opacity]
    # Mask out the matte so its hidden RGB cannot create artificial texture.
    grey = np.where(opacity, grey, np.median(visible))
    tiles = grey.reshape(8, 8, 8, 8)
    local_variation = tiles.std(axis=(1, 3))
    calm = local_variation < 10
    # An even field has no preferred side. Only report a side when the two
    # halves differ by at least a quarter of their tiles.
    horizontal = calm[:, :4].mean() - calm[:, 4:].mean()
    vertical = calm[:4].mean() - calm[4:].mean()
    dx = np.abs(np.diff(grey, axis=1, prepend=grey[:, :1]))
    dy = np.abs(np.diff(grey, axis=0, prepend=grey[:1]))
    low, high = np.percentile(visible, (10, 90))
    return {
        "aspect": round((bounds[2] - bounds[0]) / (bounds[3] - bounds[1]), 3),
        "calmArea": round(float(calm.mean()), 3),
        "quietX": ("left" if horizontal > 0 else "right") if abs(horizontal) >= .25 else None,
        "quietY": ("top" if vertical > 0 else "bottom") if abs(vertical) >= .25 else None,
        "edgeDensity": round(float((np.maximum(dx, dy)[opacity] > 20).mean()), 3),
        "tonalRange": round(float(high - low), 1),
        "brightness": round(float(np.median(visible)), 1),
    }


def inspect_upload(source, folder):
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(source) as raw:
            # Some phones store an auxiliary HDR image in the same JPEG (MPO).
            # The first frame is the owner's ordinary, full-colour photograph.
            if raw.format not in {"JPEG", "MPO", "PNG", "WEBP"}:
                raise ValueError("请选择 JPG、PNG 或 WebP 图片。")
            if raw.width * raw.height > 32_000_000:
                raise ValueError("图片超过 3200 万像素，请先缩小。")
            image = ImageOps.exif_transpose(raw).convert("RGBA")
            original_size = image.size
            alpha = image.getchannel("A")
            supplied_subject = image if alpha.getextrema()[0] < 240 else None
            canvas = Image.new("RGB", image.size, "white")
            canvas.paste(image, mask=alpha)
            image = canvas
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as e:
        raise ValueError("无法读取图片，请重新选择清晰的 JPG、PNG 或 WebP。") from e
    image.save(folder / "original.png")
    image.thumbnail((2600, 2600), Image.Resampling.LANCZOS)
    sample = ImageOps.grayscale(image)
    sample.thumbnail((512, 512))
    arr = np.asarray(sample, dtype=float)
    if min(arr.shape) < 3:
        sharpness = 0
    else:
        sharpness = float(
            np.var(
                arr[1:-1, :-2]
                + arr[1:-1, 2:]
                + arr[:-2, 1:-1]
                + arr[2:, 1:-1]
                - 4 * arr[1:-1, 1:-1]
            )
        )
    lum = float(arr.mean())
    risk = (
        min(original_size) < 220
        or sharpness < 10
        or arr.std() < 6
        or lum < 12
        or lum > 248
    )
    action = "保留原图"
    detail = "清晰度与曝光适合排版。"
    file = "original.png"
    if risk:
        action = "建议换图"
        detail = "请靠近主体，在均匀光线下对焦拍摄，确保商品、包装和标识清晰可辨。"
    elif supplied_subject is not None and alpha.getbbox():
        supplied_subject.save(folder / "subject.png")
        file, action, detail = (
            "subject.png",
            "主体抠图",
            "已沿用上传文件的透明轮廓，请确认主体与标识。",
        )
    elif lum < 65 or lum > 212:
        fixed = ImageEnhance.Brightness(image).enhance(min(1.25, max(0.86, 130 / lum)))
        fixed.save(folder / "adjusted.png")
        file = "adjusted.png"
        action = "轻度调光"
        detail = "已适度校正曝光，保留商品本身的颜色与细节。"
    else:
        tool = Path(os.getenv("TRUPIC_CUTOUT", ROOT / ".trupic/bin/cutout"))
        if tool.is_file():
            try:
                subprocess.run(
                    [str(tool), str(folder / file), str(folder / "subject.png")],
                    timeout=18,
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                with Image.open(folder / "subject.png") as cut:
                    opacity = np.asarray(cut.convert("RGBA"))[:, :, 3]
                    if 0.05 < (opacity > 128).mean() < 0.9:
                        # Native segmentation supplies the matte. Keep source RGB verbatim.
                        with Image.open(folder / "original.png") as original:
                            subject = original.convert("RGBA")
                        subject.putalpha(cut.getchannel("A").resize(subject.size))
                        subject.save(folder / "subject.png")
                        file = "subject.png"
                        action = "主体抠图"
                        detail = "已保留原图主体并分离背景，请在预览中核对包装与标识。"
            except (subprocess.SubprocessError, OSError):
                pass
    return dict(
        width=original_size[0],
        height=original_size[1],
        risk=risk,
        suppliedTransparency=supplied_subject is not None,
        action=action,
        detail=detail,
        file=file,
    )


def picture(plan, asset_path, area, variant, scene, background, dark, accent):
    w, h = area
    if asset_path:
        with Image.open(asset_path) as opened:
            photo = opened.convert("RGBA")
            if "A" in photo.getbands() and photo.getextrema()[-1][0] < 240:
                # Rebuild only the stage. Product pixels and package lettering remain from the photograph.
                from PIL import ImageColor

                yy, xx = np.mgrid[0 : area[1], 0:w]
                light = (
                    0.98
                    - 0.15 * (xx / w)
                    + 0.11
                    * np.exp(-((xx / w - 0.2) ** 2 + (yy / area[1] - 0.3) ** 2) * 7)
                )
                shade = (
                    np.array(ImageColor.getrgb(accent))[None, None, :]
                    * light[:, :, None]
                )
                area_img = Image.fromarray(np.uint8(np.clip(shade, 0, 255)))
                if background:
                    with Image.open(background) as backdrop:
                        area_img = ImageOps.fit(
                            backdrop, area, Image.Resampling.LANCZOS
                        )
                shadow = Image.new("L", area, 0)
                ImageDraw.Draw(shadow).ellipse(
                    (w * 0.24, area[1] * 0.80, w * 0.86, area[1] * 0.98), fill=78
                )
                shadow = shadow.filter(ImageFilter.GaussianBlur(max(5, int(w * 0.023))))
                area_img.paste(ImageColor.getrgb(dark), (0, 0, w, area[1]), shadow)
                box = photo.getbbox()
                photo = photo.crop(box) if box else photo
                photo.thumbnail(
                    (int(w * 0.83), int(area[1] * 0.94)), Image.Resampling.LANCZOS
                )
                area_img.paste(
                    photo,
                    ((w - photo.width) // 2, (area[1] - photo.height) // 2),
                    photo,
                )
            else:
                area_img = Image.new("RGB", area, dark)
                fitted = ImageOps.contain(photo, area, Image.Resampling.LANCZOS)
                area_img.paste(
                    fitted,
                    ((w - fitted.width) // 2, (area[1] - fitted.height) // 2),
                    fitted,
                )
            return area_img
    elif background:
        with Image.open(background) as photograph:
            if scene == 1 or variant % 2:
                ow, oh = photograph.size
                photograph = photograph.crop(
                    (int(ow * 0.12), int(oh * 0.12), int(ow * 0.95), int(oh * 0.95))
                )
            fitted = ImageOps.fit(
                photograph,
                area,
                Image.Resampling.LANCZOS,
                centering=(0.51, 0.52),
            )
            return fitted
    # Abstract imagery makes no claim about a merchant's products.
    out = Image.new("RGB", area, dark)
    draw = ImageDraw.Draw(out)
    # Portrait and square templates reserve the bottom band for the merchant's copy.
    # At y=.61h the motif must end before the caption starts at .829h.
    radius = int(.28 * h if w > h else min(.32 * w, .19 * h))
    for i in range(8):
        x = int(w * ((0.77 + 0.055 * i) if w > h else (0.14 + 0.13 * i)))
        y = int(h * 0.61)
        draw.arc(
            (x - radius, y - radius, x + radius, y + radius),
            198,
            494,
            fill=accent,
            width=max(2, w // 130),
        )
    return out


def soundtrack(path, optical=False, duration=9, cuts=(0,3,6)):
    rate = 22050
    t = np.arange(rate * duration) / rate
    signal = np.zeros_like(t)
    for i, note in enumerate([261.63, 329.63, 392, 523.25, 392, 329.63] * ((duration + 2) // 3)):
        elapsed = t - i * 0.5
        mask = (elapsed >= 0) & (elapsed < 0.46)
        s = elapsed[mask]
        signal[mask] += (
            0.12
            * np.sin(2 * np.pi * note * s)
            * np.exp(-s * 8)
            * np.minimum(s / 0.012, 1)
        )
    if optical:
        # A low tonal bed and three shutter transients follow the cuts of the optics film.
        signal = 0.055 * np.sin(2 * np.pi * 55 * t) + 0.025 * np.sin(
            2 * np.pi * 82.41 * t
        )
        signal *= np.minimum(t / 0.22, 1) * np.clip((duration - t) / 0.45, 0, 1)
        rng = np.random.default_rng(40)
        for when in (cut + 0.05 for cut in cuts):
            span = (t >= when) & (t < when + 0.13)
            elapsed = t[span] - when
            signal[span] += 0.32 * rng.normal(size=span.sum()) * np.exp(-49 * elapsed)
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        f.writeframes((signal * 32767).astype("<i2").tobytes())


def caption_layer(cue, entry, typesetter):
    """Place a spoken phrase in free screen space throughout its camera move."""
    from .visual_review import camera_at, map_box, LayoutOverflow

    width, height = entry["size"]
    short = min(width, height)
    typesetter.editable_text = None
    typesetter.audit_text = []
    # Measure the actual wrapped glyphs before positioning their contrast plate.
    max_width = round(width * (0.4 if width > height else 0.86))
    label = Image.new("RGBA", (max_width, round(height * 0.12)))
    typesetter.draw(
        ImageDraw.Draw(label), cue["text"], (0, 0, *label.size),
        short * 0.042, "body", "#ffffff", align="center",
    )
    ink, mask, font_size, words = typesetter.audit_text[0]
    label = label.crop(ink)
    pad = max(3, round(short * 0.009))
    chip_w, chip_h = label.width + 2 * pad, label.height + 2 * pad
    avoid = [box for box, *_ in entry["text"]]
    if entry["subjectBounds"]:
        for tick in range(entry["frameCount"]):
            avoid.append(map_box(entry["subjectBounds"], camera_at(entry, tick), entry["size"]))
    centers = (0.25, 0.5, 0.75) if width > height else (0.5, 0.27, 0.73)
    for y in (0.885, 0.94, 0.815, 0.735, 0.34, 0.27, 0.17, 0.085, 0.53, 0.63, 0.43):
        for x in centers:
            left = max(pad, min(width - chip_w - pad, round(width * x - chip_w / 2)))
            top = max(pad, min(height - chip_h - pad, round(height * y - chip_h / 2)))
            right, bottom = left + chip_w, top + chip_h
            if any(left < r and l < right and top < b and t < bottom for l, t, r, b in avoid):
                continue
            overlay = Image.new("RGBA", (width, height))
            ImageDraw.Draw(overlay).rounded_rectangle(
                (left, top, right, bottom), radius=pad, fill=(16, 16, 18, 222)
            )
            pos = (left + pad, top + pad)
            overlay.alpha_composite(label, dest=pos)
            samples = [((*pos, pos[0] + label.width, pos[1] + label.height), mask, font_size, words)]
            return overlay, samples
    raise LayoutOverflow("本镜字幕与商品或标题重叠，请缩短口播或调整构图。")


def render(
    folder,
    plan,
    copy,
    kind,
    asset_path,
    ratio,
    variant,
    background=None,
    custom_font=None,
    repair=False,
    clip_root=None,
):
    if kind == "video" and plan.get("knowledgeVisual"):
        from .knowledge_film import render as render_knowledge_film
        return render_knowledge_film(folder, plan, copy, custom_font)

    from .posters import poster
    from .motion import frame
    from .campaign import storyboard
    from .typography import Typesetter

    from .visual_review import product_geometry, map_box
    from .campaign_frame import campaign_frame, film_planes, moving_frame, video_stage
    from .film_timing import camera_tick, frame_count
    from .film_edit import encode
    from .poster_composition import LAYOUTS
    from .reference_style import from_plan

    typesetter = Typesetter(custom_font, title=copy.get("title"), title_face=(plan.get("design") or {}).get("titleFace"))
    folder.mkdir(parents=True, exist_ok=True)
    output = plan.get("output") or output_spec(kind, ratio)
    dims = (output["width"], output["height"])
    style = from_plan(plan)
    dense = kind == "poster" and "满屏字" in plan["original"] and variant == 0 and not style
    frames = []
    original_box = product_geometry(dims, asset_path) if asset_path else None

    directed = (kind == "video" and (output.get("duration", 9) != 9 or plan.get("shotClips"))) or repair or (kind == "video" and asset_path is not None) or bool(
        plan.get("posterArt") and not (dense and not asset_path)
        and (
            kind == "video"
            or plan.get("design", {}).get("id") in {"riso", "ipscene", *LAYOUTS}
            or (asset_path and plan.get("design", {}).get("id", "product") == "product")
        )
    )
    layers = {}
    shot_titles = {}
    video_renderer = None
    narrated = kind == "video" and asset_path is not None and output.get("duration") == 15 and plan.get("productNarration") is True
    narration = None
    pace = plan.get("promptBrief", {}).get("reading", {}).get("pace", "steady")
    cinematic = (plan.get("skillPlan") or {}).get("cinematicAd")
    if not cinematic and plan.get("videoMotion") == "cinematic":
        from . import cinematic_ad
        preset = cinematic_ad.select_preset(plan)
        cinematic = {
            "id": preset["id"],
            "label": preset["label"],
            "cameraStyle": preset["cameraStyle"],
            "sweep": dict(preset["sweep"]),
            "transitionFrames": preset.get("transitionFrames", 6),
        }
    cloud_frames = Path(plan["videoBackground"]) if plan.get("videoBackground") else None
    hero_frames = Path(plan["videoHeroFrames"]) if plan.get("videoHeroFrames") else None
    if plan.get("_filmRevision", {}).get("sourceEdit"):
        cloud_frames = None
        hero_frames = None
        plan = {k: v for k, v in plan.items() if k not in ("videoBackground", "videoHeroFrames")}
    base_archive = plan.get("_filmRevision", {}).get("backgroundArchive")
    if base_archive:
        from . import film_background
        if not narrated or not cloud_frames:
            raise ValueError("背景对照缺少原商品短片或已生成的动态背景。")
        # Derive the protected region using the original layout. A fresh cloud layout
        # can change product scale, typography and camera composition.
        plan = {k: v for k, v in plan.items() if k != "videoBackground"}
        hero_frames = None
    elif cloud_frames:
        background = cloud_frames / "001.jpg"
    silhouette = None
    if asset_path and asset_path.name == "subject.png":
        with Image.open(asset_path) as subject:
            alpha_box = subject.getchannel("A").getbbox()
            if alpha_box:
                silhouette = tuple(v / subject.size[i % 2] for i,v in enumerate(alpha_box))

    def draw_frame(index, shot=None, movement=0):
        typesetter.audit_text = [] if kind != "copy" else None
        typesetter.offer_group = None
        typesetter.feature_proof = None
        box = original_box
        layer_info = {}
        directed_cover = plan.get("design", {}).get("id") in ("photo-grid", "quiet-light", "riso") and plan.get("bundleRole") in (
            "hero", "cover", "campaign", "promotion", "price", "banner"
        )
        catalog_page = plan.get("bundleSkill") in ("detail_page", "ecommerce_listing")
        keep_role_layout = style and not directed_cover
        mounted_gallery = (asset_path and plan.get("posterOutput") == "layered" and
                           (plan.get("posterRecipe") or {}).get("typesetting", {}).get("merchantFrame") and
                           plan.get("bundleRole") in (None, "promotion", "campaign") and not dense and
                           not (plan.get("references") or plan.get("moment")) and plan.get("lettering") not in ("both", "han", "latin"))
        if (kind == "poster" and (plan.get("posterRecipe") or {}).get("typesetting")
                and (mounted_gallery or plan.get("artTitleModel") or plan.get("posterStudy") or (
                    not (dense or plan.get("bundleRole") or plan.get("moment") or plan.get("references")
                         or (plan.get("brandKit") or {}).get("logo"))
                    and plan.get("lettering") not in ("both", "han", "latin")))):
            from .gallery_layout import compose
            from .design_source import save_source
            typesetter.editable_text = []
            from .title_art import TitleArt
            artist = TitleArt(folder, plan) if plan.get("artTitleModel") else None
            plate, overlay, box = compose(dims, plan, copy, asset_path, background, typesetter, artist, repair=repair)
            planes = [("photograph", plate, (0, 0))]
            if (plan.get("brandKit") or {}).get("logo") and (mounted_gallery or artist or plan.get("posterStudy")):
                from .skill_render import brand_logo
                assets_dir = folder.parents[2] / "assets" if folder.parent.parent.name == "works" else None
                if logo_path := brand_logo(asset_path, plan["brandKit"], assets_dir=assets_dir):
                    # Choose an unoccupied margin. The logo remains an independent source layer.
                    with Image.open(logo_path) as original_logo:
                        logo = ImageOps.contain(original_logo.convert("RGBA"), (max(1,dims[0]//10),max(1,dims[1]//16)))
                    for ax,ay in ((.04,.035),(.84,.035),(.04,.88),(.84,.88),(.04,.45),(.84,.45)):
                        x,y = round(ax*dims[0]),round(ay*dims[1])
                        bounds = (x,y,x+logo.width,y+logo.height)
                        if overlay.getchannel("A").crop(bounds).getbbox():
                            continue
                        if box and x < box[2] and bounds[2] > box[0] and y < box[3] and bounds[3] > box[1]:
                            continue
                        planes.append(("brand-logo",logo,(x,y)))
                        break
                    else:
                        from .visual_review import LayoutOverflow
                        raise LayoutOverflow("当前标题落点和品牌标识重叠，请选择其它标题位置。")
            if artist:
                artist.layer.save(folder / "title-layer.png")
                copy["titleArtReview"] = {**artist.receipt, "prompt": artist.instruction}
                if artist.receipt["status"] == "matched":
                    planes.append(("title-art", artist.layer, (0, 0)))
            save_source(folder / "poster.svg", dims, planes, typesetter.editable_text)
            image = plate.copy()
            for name, extra, point in planes[1:]:
                if name == "brand-logo":
                    image.paste(extra, point, extra)
            image.paste(overlay, mask=overlay.getchannel("A"))
            if box and asset_path:
                layer_info["photoInk"] = overlay
                if plan.get("posterStudy") == "portrait" and not plan.get("identityRegion"):
                    layer_info["portraitLight"] = True
        elif plan.get("bundleRole") and kind == "poster" and asset_path and (catalog_page or keep_role_layout or not (plan.get("layoutOverride") or directed_cover)):
            from .product_bundle import render_product
            image, box = render_product(plan, copy, asset_path, dims, typesetter, background)
        elif directed:
            save_design = kind == "poster" and index == 0
            separate_shot = shot and asset_path and (asset_path.name == "subject.png" or cloud_frames) and (cloud_frames or not plan.get("posterArt", {}).get("print"))
            source_layers = [] if save_design or separate_shot else None
            typesetter.editable_text = [] if save_design or shot else None
            plate, overlay, box = campaign_frame(
                plan,
                copy,
                shot,
                dims,
                asset_path,
                background,
                typesetter,
                index,
                source_layers,
                repair=repair,
                variant=variant,
            )
            if save_design:
                from .design_source import save_source

                save_source(
                    folder / "poster.svg", dims, source_layers, typesetter.editable_text
                )
            image = plate.copy()
            image.paste(overlay, mask=overlay.getchannel("A"))
            if shot:
                shot_titles[index] = typesetter.editable_text
                planes = film_planes(source_layers, dims)
                plate, foreground = planes or (plate, None)
                layers[index] = plate, foreground, overlay
                layer_info = {
                    "cameraShot": index,
                    "evidence": shot.get("evidence"),
                    "pace": pace,
                    "plate": plate.resize((160, 160)),
                    "overlay": overlay.resize((160, 160)),
                    "foreground": foreground.resize((160, 160)) if foreground else None,
                }

        elif shot is not None:
            image = frame(
                plan, shot, index - 1, asset_path, dims, variant, background, typesetter
            )
            if box:
                box = map_box(box, typesetter.camera, dims)
        else:
            photo_box = None
            if asset_path and plan.get("posterRecipe"):
                has_footer = any(copy.get(k) for k in ("body", "cta", "offer", "terms")) or bool(plan.get("facts"))
                photo_box = product_geometry(dims, asset_path, gallery_footer=has_footer)
                box = photo_box
            image = poster(
                plan,
                copy,
                asset_path,
                dims,
                variant,
                dense=dense,
                background=background,
                typesetter=typesetter,
                photo_box=photo_box,
            )
        if kind != "copy":
            frames.append(
                {
                    "text": typesetter.audit_text,
                    "offerGroup": typesetter.offer_group,
                    "featureProof": typesetter.feature_proof,
                    "size": dims,
                    "product": box,
                    "subjectBounds": tuple(
                        box[i % 2] + v * (box[i % 2 + 2] - box[i % 2])
                        for i, v in enumerate(silhouette)
                    ) if silhouette and box else box,
                    "preview": image.convert("RGB").resize((160, 160)),
                    "movement": movement,
                    **layer_info,
                }
            )
        return image

    img = draw_frame(0)
    img.save(
        folder / "poster.png", compress_level=6, dpi=(output["dpi"], output["dpi"])
    )
    with (folder / "copy.txt").open("w", encoding="utf-8") as fp:
        from .campaign import published_text
        fp.write(published_text(copy, "moment" in plan))
    if kind == "video":
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise ValueError("短片导出需要 FFmpeg，请在服务端安装后重试。")
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            tmp = Path(tmp)
            size = dims
            shots = copy.get("storyboard") or storyboard(plan, copy, asset_path)
            from .montage import prepare_sources
            clip_sources = prepare_sources(shots, clip_root, tmp, dims)
            soundtrack(
                tmp / "track.wav", optical=bool(plan.get("posterArt", {}).get("optics")),
                duration=shots[-1]["end"], cuts=[s["start"] for s in shots]
            )
            cues = []
            if narrated:
                from .film_voice import render_narration

                if base_archive:
                    narration, original_titles, original_captions = film_background.locked_tracks(tmp, base_archive, shots, output)
                elif plan.get("_filmRevision"):
                    from .merchant_voice_revision import render_revision
                    narration = render_revision(tmp, shots, tmp / "track.wav", plan["_filmRevision"], dims)
                else:
                    narration = render_narration(tmp, shots, tmp / "track.wav", duration=output["duration"])
                cues = narration["cues"]
            caption_layers = []
            drift = {"quiet": 0.0006, "steady": 0.0009, "brisk": 0.0012}[pace]
            for i, shot in enumerate(shots):
                movement = drift * (1.6 if i == 0 else 1.2 if i == 1 else 0.65) if directed else drift
                display = shot
                shot_cues = [c for c in cues if c["shotIndex"] == i]
                if shot_cues:
                    def normalize(s):
                        return re.sub(r"[\W_]+", "", s or "").casefold()

                    spoken = {normalize(c["text"]) for c in shot_cues} | {normalize(shot["narration"])}
                    display = {**shot, **{k: "" for k in ("line", "caption") if normalize(shot.get(k)) in spoken}}
                image = draw_frame(i + 1, display, movement)
                if base_archive:
                    plate, foreground, _ = layers[i+1]
                    layers[i+1] = plate, foreground, original_titles[i]
                frames[-1].update(startFrame=shot["start"]*24, frameCount=frame_count(shot))
                if clip := shot.get("footage"):
                    frames[-1]["footageFrames"] = clip["frames"]
                for cue in shot_cues:
                    overlay, samples = caption_layer(cue, frames[-1], typesetter)
                    if base_archive:
                        overlay = original_captions[len(caption_layers)]
                    item = dict(
                        cue, layer=f"spoken-{len(caption_layers) + 1}.png",
                        startFrame=math.ceil(cue["start"] * 24 - 1e-8),
                        endFrame=math.ceil(cue["end"] * 24 - 1e-8),
                    )
                    caption_layers.append((item, overlay))
                    frames[-1].setdefault("spoken", []).append(
                        dict(item, preview=overlay.resize((160, 160)), samples=samples)
                    )
                if not directed:
                    image.save(tmp / f"shot{i}.png")
            if directed:
                from .video_api import frame_path as video_frame_path

                total_video_frames = shots[-1]["end"] * 24
                has_source_picture = bool(narration and narration.get("picture"))
                effective_hero_frames = None if (base_archive or has_source_picture) else hero_frames
                use_cinematic_fx = bool(cinematic and not base_archive and not has_source_picture)
                # Keep original cameraStyle during source_picture revisions so visual_review maps product boxes accurately.
                camera_style = cinematic["cameraStyle"] if (cinematic and not base_archive) else None
                for i in layers:
                    if camera_style:
                        frames[i]["cameraStyle"] = camera_style
                    if (
                        effective_hero_frames
                        and i < len(shots)
                        and not frames[i].get("footageFrames")
                        and video_frame_path(effective_hero_frames, shots[i - 1]["start"] * 24 + 1, total_video_frames).is_file()
                    ):
                        frames[i]["cinematicI2V"] = True

                def motion(bg, fg, index, tick):
                    shot = shots[index - 1]
                    frame_no = shot["start"] * 24 + tick + 1
                    is_footage = tick < frames[index].get("footageFrames", 0)
                    if is_footage and not base_archive:
                        with Image.open(tmp / f"clip-{shot['start']}" / f"{tick:04d}.jpg") as filmed:
                            return filmed.convert("RGB")
                    if effective_hero_frames and frames[index].get("cinematicI2V"):
                        fpath = video_frame_path(effective_hero_frames, frame_no, total_video_frames)
                        if fpath.is_file():
                            with Image.open(fpath) as hero:
                                return hero.convert("RGB")
                    if cloud_frames:
                        cpath = video_frame_path(cloud_frames, frame_no, total_video_frames)
                        with Image.open(cpath) as cloud:
                            if base_archive:
                                original = read_master()
                                result = original if is_footage else film_background.swap_frame(
                                    original, cloud.convert("RGB"), masks[index], shot, index, tick, pace)
                                sample = result.resize((80, 80))
                                title = original_titles[index - 1].resize(sample.size)
                                sample.paste(title, mask=title.getchannel("A"))
                                frames[index]["sequence"].append(sample)
                                return result
                            bg = video_stage(cloud)
                    total_ticks = frame_count(shot)
                    sweep = None
                    progress = None
                    if use_cinematic_fx and not cloud_frames:
                        base_sweep = cinematic.get("sweep") or {}
                        # Keep the final packshot subtle so price & SKU stay crisp for visual verification.
                        scale = 0.35 if index == len(shots) else 1.0
                        sweep = {**base_sweep, "strength": float(base_sweep.get("strength", 0.18)) * scale}
                        progress = tick / max(1, total_ticks - 1)
                    return moving_frame(
                        bg, fg, index, camera_tick(tick, total_ticks),
                        pace=pace, style=camera_style, sweep=sweep, progress=progress,
                        protect_box=frames[index].get("product"),
                    )

                # Cross-dissolve only between dynamic I2V hero shots; cut cleanly into the final SKU packshot
                # so verified product pixels on frame 0 and the closing frame stay 100% unblended.
                i2v_shot_indices = {i for i in layers if frames[i].get("cinematicI2V")}
                transition_frames = (
                    int(cinematic.get("transitionFrames", 6))
                    if use_cinematic_fx and len(i2v_shot_indices) >= 2
                    else 0
                )
                transition_pairs = {
                    (i, i + 1)
                    for i in i2v_shot_indices
                    if (i + 1) in i2v_shot_indices
                }
                record_on_encode = bool((use_cinematic_fx or effective_hero_frames) and not base_archive and not has_source_picture)
                if base_archive:
                    masks = {i: film_background.photo_mask(dims, frames[i]["product"], asset_path) for i in layers}
                    for i in layers:
                        frames[i]["sequence"] = []
                elif has_source_picture and (cinematic or hero_frames):
                    decoded = subprocess.run(
                        [
                            ffmpeg, "-v", "error", "-i", str(narration["picture"]),
                            "-map", "0:v:0", "-vf", "scale=80:80",
                            "-frames:v", str(total_video_frames),
                            "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
                        ],
                        capture_output=True,
                        check=True,
                        timeout=45,
                    )
                    if len(decoded.stdout) == total_video_frames * 80 * 80 * 3:
                        raw_seq = np.frombuffer(decoded.stdout, dtype=np.uint8).reshape(total_video_frames, 80, 80, 3)
                        for index, (_, _, overlay) in layers.items():
                            ov80 = overlay.resize((80, 80))
                            start_f = shots[index - 1]["start"] * 24
                            n_f = frame_count(shots[index - 1])
                            seq = []
                            for tick in range(n_f):
                                sample = Image.fromarray(raw_seq[start_f + tick], mode="RGB")
                                sample.paste(ov80, mask=ov80.getchannel("A"))
                                seq.append(sample)
                            frames[index]["sequence"] = seq
                            if hero_frames and index < len(shots) and not frames[index].get("footageFrames"):
                                frames[index]["cinematicI2V"] = True
                elif record_on_encode:
                    for i in layers:
                        frames[i]["sequence"] = []
                elif cloud_frames or clip_sources:
                    for index, (bg, fg, overlay) in layers.items():
                        if not cloud_frames and not frames[index].get("footageFrames"):
                            continue
                        sequence = []
                        for tick in range(frame_count(shots[index - 1])):
                            expected = motion(bg, fg, index, tick)
                            expected.paste(overlay, mask=overlay.getchannel("A"))
                            sequence.append(expected.resize((80, 80)))
                        frames[index]["sequence"] = sequence

                def post_hero_frame(index, tick, frame_img):
                    if not frames[index].get("cinematicI2V"):
                        return frame_img
                    from .cinematic_ad import apply_readability_scrim
                    boxes = [item[0] for item in frames[index].get("text", ())]
                    return apply_readability_scrim(frame_img, boxes, layers[index][2])

                def record_frame(index, tick, frame_img):
                    sample = frame_img.resize((80, 80))
                    overlay = layers[index][2].resize((80, 80))
                    sample.paste(overlay, mask=overlay.getchannel("A"))
                    frames[index]["sequence"].append(sample)

                with (film_background.master_frames(tmp / "picture.mp4", dims) if base_archive else nullcontext()) as read_master:
                    video_renderer = encode(
                        layers, folder, narration["mix"] if narration else tmp / "track.wav", dims, shots,
                        motion, shot_titles, pace, dynamic=bool(cloud_frames or effective_hero_frames or clip_sources or use_cinematic_fx),
                        narration=narration, captions=caption_layers, clip_sources=clip_sources,
                        transition_frames=transition_frames,
                        transition_pairs=transition_pairs,
                        post_frame=post_hero_frame if effective_hero_frames else None,
                        on_frame=record_frame if record_on_encode else None,
                    )
            else:
                from .film_edit import AUDIO_BITRATE, BT709_TAGS, BT709_VF
                video_renderer = "FFmpeg"
                camera = f"zoompan=z='1+{drift}*mod(on,72)':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=72:s={size[0]}x{size[1]}:fps=24"
                subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-framerate",
                        "1/3",
                        "-i",
                        str(tmp / "shot%d.png"),
                        "-i",
                        str(tmp / "track.wav"),
                        "-vf",
                        camera + f",setsar=1,{BT709_VF},format=yuv420p",
                        "-c:v",
                        "libx264",
                        "-threads",
                        "2",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "23",
                        *BT709_TAGS,
                        "-c:a",
                        "aac",
                        "-b:a",
                        AUDIO_BITRATE,
                        "-t",
                        "9",
                        "-movflags",
                        "+faststart",
                        str(folder / "video.mp4"),
                    ],
                    timeout=300,
                    check=True,
                    capture_output=True,
                )
    return dict(
        frames=frames,
        **({"requiredDeal": plan["requiredDeal"]}
           if kind == "poster" and plan.get("requiredDeal") and not plan.get("moment")
           and plan.get("bundleRole") in (None, "promotion", "campaign", "price", "banner") else {}),
        **({"requiredPosterWords": [copy["title"], copy.get("posterDeck",copy.get("body")), copy.get("offer"), copy.get("terms"), copy.get("cta")]}
           if kind == "poster" and (plan.get("posterRecipe") or (
               copy.get("engine") == "商家定稿" and plan.get("requiredDeal")
               and not plan.get("bundleRole") and "moment" not in plan)) else {}),
        videoRenderer=video_renderer,
        **({"narration": {key: narration[key] for key in ("provider", "speaker", "cues", "style", "styleApplied")
                          if key in narration}} if narration else {}),
        fonts=sorted(typesetter.used),
        fallback=typesetter.fallback_used,
        poster="poster.png",
        download={"poster": "poster.png", "video": "video.mp4", "copy": "copy.txt"}[
            kind
        ],
    )
