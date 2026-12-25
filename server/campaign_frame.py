"""Compose the photographic plate and exact typography as separate film layers."""

import re
from pathlib import Path
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageOps, ImageStat
import numpy as np

from .posters import backdrop, extend_edges, luminance
from .poster_quality import best_p10_ink
from .design import DIRECTIONS, visual_sector
from .poster_composition import LAYOUTS, boxes as reference_boxes, picture_layout
from .shot_detail import textured_patch
from .photo_grid import grid_layout, sale_layout
from . import reference_style, studio_optics
from .campaign import poster_footer


def video_stage(image):
    # Keep moving footage readable beneath stationary light captions, without
    # altering the separately composited original product pixels.
    return Image.blend(image.convert('RGB'), Image.new('RGB',image.size,'#0d0c0d'),0.78)


def _continue_photo(image, size, visible):
    """Match the last real pixel at every edge, then diffuse only the margins."""
    l, t, r, b = visible
    w, h = size
    if (l, t, r, b) == (0, 0, w, h):
        return image
    # Avoid stretching a single tinted JPEG border pixel across the whole
    # margin. Continue a narrow strip of neighbouring light, not the subject.
    inset = min(6, min(image.size) // 4)
    margin_px = np.array(((t, h-b), (l, w-r), (0, 0)))
    rim = np.minimum(margin_px, inset)
    border = np.pad(np.asarray(image), rim, mode="symmetric")
    extended = Image.fromarray(np.pad(border, margin_px - rim, mode="edge"))
    y, x = np.ogrid[0:h, 0:w]
    margin = np.maximum(np.maximum(l-x, x-r+1), np.maximum(t-y, y-b+1))
    # No feathering over the photographed product, even its outermost pixel.
    blend = np.clip((margin - 1) / max(1, min(w, h) * .12), 0, 1)
    mask = Image.fromarray(np.uint8(255 * blend * blend * (3 - 2 * blend)))
    return Image.composite(extended.filter(ImageFilter.GaussianBlur(min(w, h) * .06)), extended, mask)


def material_plate(photo, bounds, size):
    """Find a textured, opaque patch inside the subject rather than magnifying its backdrop."""
    rect = textured_patch(photo, bounds)
    if not rect:
        return None
    detail = photo.crop(rect).convert("RGB")
    stage = ImageOps.fit(detail, size, Image.Resampling.BICUBIC)
    # Lift the colours at the text edge while keeping the far end of the macro legible.
    paper = Image.blend(detail.resize((1, 1)), Image.new("RGB", (1, 1), "#fffae8"), 0.82)
    yy, xx = np.mgrid[0:1:160j, 0:1:160j]
    fade = Image.fromarray(np.uint8(230 * np.clip(1 - xx * 0.95 - yy * 0.55, 0, 1) ** 1.4))
    fade = fade.resize(size, Image.Resampling.BILINEAR)
    return Image.composite(paper.resize(size), stage, fade)


def print_plate(photo, size, palette, layers=None):
    """Separate the tonal roles of a photographic detail into screened inks."""
    w, h = size
    paper = Image.new("RGB", size, palette["paper"])
    if layers is not None:
        layers.append(("paper", paper.copy(), (0, 0)))
    # An observed detail in the upper-right becomes a printed counterpoint to the exact product.
    aw, ah = photo.size
    detail = photo.crop(
        (round(aw * 0.34), round(ah * 0.29), round(aw * 0.81), round(ah * 0.79))
    )
    dw, dh = round(w * 0.62), round(h * 0.34)
    grey = (
        np.asarray(ImageOps.fit(detail.convert("L"), (dw, dh)), dtype=np.float32) / 255
    )
    yy, xx = np.ogrid[:dh, :dw]
    pitch = max(3, min(size) * 0.006)
    screen = (
        np.cos((xx * 0.93 + yy * 0.37) * 2 * np.pi / pitch)
        + np.cos((yy * 0.93 - xx * 0.37) * 2 * np.pi / pitch)
    ) / 4 + 0.5
    coverage = np.clip((1 - grey - screen) * 6 + 0.45, 0, 1)
    origin = (w - dw, round(h * 0.29))

    def apply_ink(name, color, coverage_mask):
        ink_layer = Image.new("RGBA", (dw, dh), color)
        ink_layer.putalpha(coverage_mask)
        paper.paste(ink_layer, origin, coverage_mask)
        if layers is not None:
            layers.append((name, ink_layer, origin))

    if palette["ink"] != palette["accent"]:
        warm = np.asarray(ImageOps.fit(detail.convert("RGB"), (dw, dh)), dtype=float)
        second = np.clip((warm[:, :, 0] - warm[:, :, 2]) / 96, 0, 1)
        ink = Image.fromarray(
            np.uint8(255 * np.clip((second - screen) * 5 + 0.4, 0, 1))
        )
        apply_ink("accent-ink", palette["accent"], ink)
    mask = Image.fromarray(np.uint8(225 * coverage))
    apply_ink("primary-ink", palette["ink"], mask)
    return paper


def photograph(plan, asset, background, size, index, image_layers, repair, ts, detail=None, photo_area=None, sale_paper=None):
    w, h = size
    wide = w > h
    if index == 2 and not detail and plan.get("identityRegion"):
        detail = {"region": plan["identityRegion"]}
    art = plan.get("posterArt", {})
    if plan.get("videoBackground"):
        art = {k:v for k,v in art.items() if k not in ("print","composition","story")}
    treatment = art.get("composition")
    if not index and treatment in LAYOUTS:
        source = asset or background
        photo = None
        if source:
            with Image.open(source) as opened:
                photo = opened.convert("RGBA" if "A" in opened.getbands() else "RGB")
        light = art.get("productLight") or art.get("lighting")
        if (treatment == "photo-grid" and plan.get("design", {}).get("photoLayout") == "bleed"
                and plan.get("visualSource") == "photograph"
                and plan.get("skillPlan", {}).get("commercialVisuals", {}).get("mode") == "product"):
            # Continue the actual light at the edges of an opaque product photograph.
            # A separate studio plate would leave a visible rectangle around the original.
            light = ""
        style = reference_style.from_plan(plan)
        if direction := plan.get("photoDirection"):
            # Use the generated plate at full strength. The SKU is added only afterwards.
            plate = Image.new("RGB", size, direction["paper"])
            if background:
                with Image.open(background) as source:
                    plate = ImageOps.fit(source.convert("RGB"), size, method=Image.Resampling.LANCZOS)
                # Protect type against a busy or bright patch. Feather the backing
                # into the set before placing the original, never over the product.
                edge = direction["textEdge"]
                horizontal = edge in ("left", "right")
                extent = w if horizontal else h
                boundary = dict(left=photo_area[0], right=w-photo_area[2],
                                top=photo_area[1], bottom=h-photo_area[3])[edge]
                mask = Image.new("L", (1, extent))
                mask.putdata([round(224 * max(0, min(1, (boundary - y) / (extent * .12))))
                              for y in range(extent)])
                if horizontal:
                    mask = mask.transpose(Image.Transpose.ROTATE_90)
                if edge in ("right", "bottom"):
                    mask = mask.transpose(Image.Transpose.ROTATE_180)
                plate.paste(direction["paper"], (0, 0, w, h), mask.resize(size))
            return picture_layout(treatment, size, photo, "", image_layers, photo_area,
                                  framed=False, plate=plate, contact_shadow=True)
        return picture_layout(
            treatment, size, photo, light, image_layers, photo_area, repair,
            reference_color=next((r["color"] for r in plan.get("references",[]) if r["role"]=="color"),None),
            framed=plan.get("design", {}).get("photoLayout", "framed") == "framed" if treatment == "photo-grid" else None,
            background=background if asset and treatment == "photo-grid" and not repair else None,
            plate=Image.new("RGB", size, sale_paper or style["palette"][0]["hex"]) if sale_paper or style else None,
            frame_color=(plan.get("brandKit", {}).get("color") or style["accent"]) if style else None,
        )
    if not asset:
        sector = DIRECTIONS.get(visual_sector(plan), DIRECTIONS["general"])
        stage = backdrop(plan, None, size, "product", 0, index, background, sector)
        return (
            print_plate(stage, size, art["print"]) if art.get("print") else stage
        ), None
    with Image.open(asset) as opened:
        photo = (
            opened.convert("RGBA")
            if "A" in opened.getbands()
            else opened.convert("RGB")
        )
    alpha = photo.getchannel("A") if photo.mode == "RGBA" else None
    cut = alpha is not None and alpha.getextrema()[0] < 240
    aw, ah = photo.size
    bounds = alpha.getbbox() if cut else (0, 0, aw, ah)
    if not bounds:
        bounds = (0, 0, aw, ah)
    l, t, r, b = bounds
    factor = (1, 1.12, 1.85, 0.91, 1.32, 1.06, 1.55, 0.96)[index]
    max_w, max_h = (0.56 * w, 0.80 * h) if wide else (0.91 * w, 0.49 * h)
    if art.get("print") and not wide:
        max_w, max_h = 0.54 * w, 0.36 * h
    if art.get("story") and not wide:
        max_w, max_h = 0.70 * w, 0.49 * h
    projection = cut and art.get("composition") == "projection"
    ingredient = cut and art.get("composition") == "ingredient"
    material = cut and art.get("composition") == "material"
    if material and not wide:
        max_w, max_h = w * 0.63, h * 0.62
    if ingredient and not wide:
        max_w, max_h = w * 0.58, h * 0.58
    if projection and not wide:
        max_w, max_h = w * 0.63, h * 0.44
    if repair:
        # Leave additional clearance around the mark and copy when rebuilding the composition.
        factor = min(factor, 1.48) * 0.94
    scale = min(max_w / (r - l), max_h / (b - t)) * factor
    if detail:
        region = detail["region"]
        mark = plan.get("identityRegion") or region
        left, top = min(region[0], mark[0]), min(region[1], mark[1])
        right, bottom = max(region[2], mark[2]), max(region[3], mark[3])
        # Leave room for both the selected feature and the identity mark throughout the push.
        safe_x = (0.54 * w, 0.91 * w) if wide else (0.11 * w, 0.89 * w)
        safe_y = (0.15 * h, 0.84 * h) if wide else (0.33 * h, 0.79 * h)
        feature_fit = min((safe_x[1] - safe_x[0]) / ((region[2] - region[0]) * aw),
                          (safe_y[1] - safe_y[0]) / ((region[3] - region[1]) * ah))
        # Let the feature occupy the picture area, while bounding upsampling of small details.
        scale = max(scale, min(feature_fit * 0.86, scale * 2.4))
        scale = min(scale, (safe_x[1] - safe_x[0]) / ((right - left) * aw),
                    (safe_y[1] - safe_y[0]) / ((bottom - top) * ah))
    # Leave a strip of the set outside the photographed SKU, including during
    # the detail push. The subtitle is fitted into that strip after typesetting.
    spoken = index and plan.get("productNarration") is True and plan.get("output", {}).get("duration") == 15
    # New local single-photo plans use one continuous set. Keep older framing for
    # archived edits: their masks, subtitle positions and clean plates are locked.
    local_photo = spoken and not cut and not background and not art.get("print") and bool(plan.get("photoDetail"))
    if spoken:
        # The detail view can be larger than the opening and end card while the
        # stationary headline and lower caption remain outside its camera sweep.
        if local_photo and not repair:
            # Show the product, move in on the recorded feature, then reveal
            # the full pack. Respect a separate identity mark during the move.
            if index == 2 and detail:
                scale = min(scale, .82 * h / ah, (0.50 if wide else 1.65) * w / aw)
            else:
                width = .44 if wide else (.90 if index == 3 or plan.get("identityRegion") else 1)
                scale = min(width * w / aw, (.76 if wide else .59) * h / ah)
        else:
            max_height = (0.52 if index == 2 else 0.46) * h
            scale = min(scale, 0.44 * w / (r - l) if wide else max_height / (b - t))
    pw, ph = max(1, round(aw * scale)), max(1, round(ah * scale))
    cx, cy = (0.70, 0.51) if wide else (0.51, 0.57)
    if art.get("print") and not wide:
        cx, cy = 0.32, 0.65
    if art.get("story") and not wide:
        cx, cy = 0.41, 0.61
    if projection and not wide:
        cx, cy = (0.645, 0.49) if index != 2 else (0.54, 0.49)
    if ingredient and not wide:
        cx, cy = 0.62, 0.49
    if material and not wide:
        cx, cy = (0.73 if index == 2 else 0.64), 0.55
    fx, fy = (l + r) / (2 * aw), (t + b) / (2 * ah)
    if detail:
        fx, fy = (region[0] + region[2]) / 2, (region[1] + region[3]) / 2
        cx, cy = (0.73 if wide else 0.5), 0.55
    x, y = round(cx * w - fx * pw), round(cy * h - fy * ph)
    if detail:
        x = round(max(safe_x[0] - left * pw, min(x, safe_x[1] - right * pw)))
        y = round(max(safe_y[0] - top * ph, min(y, safe_y[1] - bottom * ph)))
    if spoken:
        if local_photo and not repair and not wide:
            if not detail:
                x, y = (w - pw) // 2, (h - ph) // 2
            else:
                # Leave a continuous subtitle band below or above the image.
                # Never shift a protected detail or mark outside its safe area.
                below = round(.81 * h - ph)
                above = round(.19 * h)
                if detail.get("source") == "原图取景" and not plan.get("identityRegion"):
                    y = min(y, max(below, round(.12 * h - top * ph)))
                if y > below and y < above:
                    if below >= safe_y[0] - top * ph:
                        y = below
                    elif above <= safe_y[1] - bottom * ph:
                        y = above
        elif wide:
            x = round(max(x, 0.49 * w - l * pw / aw))
        else:
            y = round(max(0.30 * h - t * ph / ah, min(y, 0.825 * h - b * ph / ah)))
    box = (x, y, x + pw, y + ph)
    visible = (max(x, 0), max(y, 0), min(w, x + pw), min(h, y + ph))
    if detail:
        # Sample only on-screen pixels. A macro of a small object in a large PNG
        # must not allocate its enlarged, mostly off-screen transparent margins.
        sample = tuple((v - (x, y)[i % 2]) * (aw, ah)[i % 2] / (pw, ph)[i % 2]
                       for i, v in enumerate(visible))
        placed = photo.resize((visible[2] - visible[0], visible[3] - visible[1]),
                              Image.Resampling.LANCZOS, box=sample)
        position = visible[:2]
    else:
        placed = photo.resize((pw, ph), Image.Resampling.LANCZOS)
        position = (x, y)
    if not cut and not art.get("print") and not background:
        # Preserve a continuous photographic setting beyond the edges of the source.
        cropped = placed if detail else placed.crop(tuple(v - position[i % 2] for i, v in enumerate(visible)))
        if local_photo:
            return _continue_photo(cropped.convert("RGB"), size, visible), box
        return extend_edges(cropped.convert("RGB"), size, visible), box
    macro = material_plate(photo, bounds, size) if material else None
    if macro is not None:
        scene = macro
    elif ingredient and not background:
        tone = np.asarray(photo.convert("RGB").resize((48, 48)), dtype=float)
        visible = np.asarray(alpha.resize((48, 48))) > 220
        pixels = tone[visible] if visible.any() else tone.reshape(-1, 3)
        pigment = np.percentile(pixels, 55, axis=0)
        ink_color = tuple(int(v) for v in np.clip(pigment * 0.38, 14, 92))
        paper = tuple(int(v) for v in (np.array([248, 239, 220]) * 0.9 + pigment * 0.1))
        rng = np.random.default_rng(71)
        grain = rng.normal(0, 2, (360, 270, 1))
        scene = Image.fromarray(
            np.uint8(np.clip(np.array(paper) + grain, 0, 255))
        ).resize(size, Image.Resampling.BILINEAR)
    elif art.get("print"):
        scene = print_plate(photo, size, art["print"], image_layers)
    elif background:
        with Image.open(background) as plate:
            scene = ImageOps.fit(plate.convert("RGB"), size, Image.Resampling.LANCZOS)
            if plan.get("videoBackground"):
                scene = video_stage(scene)
    else:
        # Commercial tabletop studio cyclorama derived from the subject, with upper-left softbox key.
        bottom_ratio = (y + b * ph / ah) / max(1, h)
        scene = studio_optics.studio_backdrop_set(
            size,
            photo,
            brand_color=plan.get("brandKit", {}).get("color"),
            subject_bottom_ratio=bottom_ratio,
            seed_text=f"{plan.get('original', '')}|{plan.get('subject', '')}",
        )
    if (projection or ingredient) and not index and art.get("modelMark"):
        from .typography import Typesetter

        mark = Image.new("RGBA", size)
        writing = Typesetter(ts.custom)
        writing.editable_text = []
        rect = (round(0.24 * w), round(0.055 * h), round(0.988 * w), round(0.38 * h))
        if wide:
            rect = (round(0.51 * w), round(0.03 * h), round(0.98 * w), round(0.42 * h))
        word, role, color, align = art["modelMark"], "display", "#452A21", "right"
        if ingredient:
            word = "\n".join(word) if not wide else word
            rect = (round(0.045 * w), round(0.06 * h), round(0.79 * w), round(0.74 * h))
            role, color, align = (
                "serif",
                "#%02x%02x%02x" % (ink_color if not background else (49, 61, 30)),
                "left",
            )
        writing.draw(
            ImageDraw.Draw(mark), word, rect, min(size) * 0.55, role, color, align=align
        )
        ts.used.update(writing.used)
        mark.info["editable_runs"] = writing.editable_text
        if image_layers is not None:
            image_layers.extend(
                [
                    ("background", scene.copy(), (0, 0)),
                    ("model-lettering", mark, (0, 0)),
                ]
            )
        scene.paste(mark, mask=mark.getchannel("A"))
    if cut and not art.get("print"):
        bg_snap = scene.copy()
        scene, contact, final_placed = studio_optics.composite_studio_subject(
            scene, placed, position
        )
        if image_layers is not None:
            if not image_layers:
                image_layers.append(("background", bg_snap, (0, 0)))
            image_layers.extend(
                [("shadow", contact, (0, 0)), ("subject", final_placed, position)]
            )
    else:
        shadow = Image.new("L", (max(2, w // 4), max(2, h // 4)))
        ground = y + b * ph / ah
        sx = x + (l + r) * pw / (2 * aw)
        sw = (r - l) * pw / aw * 0.51
        sy = max(5, 0.022 * h)
        ImageDraw.Draw(shadow).ellipse(
            ((sx - sw) / 4, (ground - sy) / 4, (sx + sw) / 4, (ground + sy) / 4), fill=160
        )
        shadow = shadow.filter(ImageFilter.GaussianBlur(max(1, w * 0.006))).resize(size)
        if image_layers is not None:
            if not image_layers:
                image_layers.append(("background", scene.copy(), (0, 0)))
            contact = Image.new("RGBA", size, (6, 5, 6))
            contact.putalpha(shadow)
            image_layers.extend([("shadow", contact, (0, 0)), ("subject", placed, position)])
        scene.paste((6, 5, 6), (0, 0, w, h), shadow)
        scene.paste(placed, position, placed.getchannel("A") if cut else None)
    return scene, box


def campaign_frame(
    plan,
    copy,
    shot,
    size,
    asset,
    background,
    ts,
    index,
    image_layers=None,
    repair=False,
    variant=0,
):
    w, h = size
    wide = w > h
    min_edge = min(size)
    art = plan.get("posterArt", {})
    if plan.get("videoBackground"):
        art = {k:v for k,v in art.items() if k not in ("print","composition","story")}
    treatment = art.get("composition") if not shot else None
    reference_layout = LAYOUTS.get(treatment)
    photo_area = entries = sale_paper = None
    kit = plan.get("brandKit", {})
    style = reference_style.from_plan(plan)
    from .skill_render import brand_logo
    logo_path = brand_logo(asset, kit) if not shot and plan.get("kind") == "poster" else None
    direction = plan.get("photoDirection") if not shot else None
    if not shot and not direction and treatment in ("studio", "photo-grid", "quiet-light", "photograph", "material"):
        from .product_feature import feature_poster, poster_feature
        if feature := poster_feature(plan, asset, copy):
            return feature_poster(plan, copy, asset, size, ts, feature, image_layers, logo_path)
    motif = copy.get("motif")
    if (treatment == "photo-grid" and motif in ("columns", "reply") and asset and not logo_path
            and plan.get("design", {}).get("photoLayout") == motif and w <= h):
        from .moment_poster import conversation
        return conversation(copy, asset, size, ts, image_layers, background, repair)
    if (treatment == "photo-grid" and plan.get("design", {}).get("photoLayout") in ("time", "clock-object", "object")
            and asset and asset.name == "subject.png" and not logo_path):
        from .moment_poster import compose
        return compose(plan, copy, asset, size, background, ts, image_layers)
    if treatment == "photo-grid":
        design = plan.get("design", {})
        mode = design.get("photoLayout", "framed")
        first = design.get("readingOrder", {}).get("first", "offer" if mode == "bleed" and copy.get("offer") else "title")
        brand = kit.get("name") or plan["profile"].get("name", "")
        group_offer = bool(copy.get("offer") and copy.get("terms") and "moment" not in plan)
        # Keep the full merchant photograph on its own layer, with no edge enlargement
        # behind the terms. Explicit references, creative plates and frames take priority.
        if (group_offer and asset and asset.name == "original.png" and not background
                and not (direction or style or plan.get("references") or plan.get("layoutOverride"))
                and mode == "bleed" and not plan.get("bundleRole")):
            with Image.open(asset) as original:
                tone = original.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
                aspect = original.width / original.height
            evening = re.search(r"晚|夜|(?:1[789]|2[0-3])[:：点]", copy["terms"])
            sale_paper = kit.get("color") or (
                tuple(round(v * .53) for v in tone) if evening else
                tuple(round(v * .09 + p * .91) for v, p in zip(tone, (255, 249, 235)))
            )
            if not logo_path:
                product = plan.get("promotedItem") or plan["profile"].get("product", "")
                if product and len(product) <= 15 and product not in copy["offer"] + copy["title"] and product != brand:
                    brand = " · ".join(filter(None, (brand, product)))
                if fit := sale_layout(size, ts, copy, brand, first, aspect, repair=repair):
                    photo_area, entries = fit
        hero_path = asset or background
        use_editorial = (
            not shot and not direction
            and not plan.get("layoutOverride")
            and "取景框" not in plan.get("original", "")
            and not plan.get("bundleRole")
            and "moment" not in plan
            and not plan.get("references")
            and not (art.get("productLight") or group_offer)
            and not (asset and asset.name == "subject.png")
            and hero_path is not None
            and Path(hero_path).is_file()
        )
        if use_editorial:
            from .layout_engine import compose_editorial_poster
            with Image.open(hero_path) as hero_src:
                hero_img = hero_src.convert("RGB")
            seed_text = f"{copy.get('title','')}|{plan.get('original','')}|{w}x{h}|v{variant}|m{mode}"
            scene, layer, box, recipe = compose_editorial_poster(
                size,
                hero_img,
                ts,
                brand,
                copy,
                seed_text=seed_text,
                logo_path=logo_path,
                protected_subject=bool(asset),
                repair=repair,
                image_layers=image_layers,
                kit=kit,
            )
            plan["editorialLayout"] = recipe
            return scene, layer, box
        # The note belongs in the caption. Leave the merchant's photograph room on the card.
        grid_copy = {**copy, "body": copy.get("posterDeck", "")} if "moment" in plan else copy
        # Keep the signed deck intact. Avoid repeating its brand as a second masthead.
        if direction and brand and grid_copy.get("body", "").startswith(brand + " "):
            brand = ""
        if entries is None:
            photo_area, entries = grid_layout(
                size, ts, brand, grid_copy, "" if "moment" in plan else art.get("detail"), mode, first,
                body=copy.get("body") if plan.get("bundleRole") else "",
                logo=bool(logo_path), has_picture=bool(asset or background),
                group_offer=group_offer, style=style, direction=direction,
            )
        if group_offer:
            ts.offer_group = (copy["offer"], copy["terms"])
    scene, box = photograph(
        plan, asset, background, size, index, image_layers, repair, ts,
        (shot or {}).get("evidence") if index == 2 else None, photo_area, sale_paper,
    )
    layer = Image.new("RGBA", size)
    draw = ImageDraw.Draw(layer)
    # Preserve exact source pixels; add contrast to the surrounding stage only.
    mask = Image.new("L", (1, 256))
    mask.putdata(
        [
            round(191 * max((1 - y / 100) if y < 100 else 0, (y - 180) / 75, 0))
            for y in range(256)
        ]
    )
    if wide:
        mask = mask.transpose(Image.Transpose.ROTATE_90)
    shade = mask.resize(size, Image.Resampling.BILINEAR)
    if ((shot and plan.get("photoDetail")) or plan.get("videoBackground") or reference_layout
            or art.get("print") or art.get("story") or (asset and asset.name == "subject.png")):
        # The spoken titles have their own contrast plate. A separate vignette
        # cut out at the photo boundary would put the rectangle back in view.
        shade = Image.new("L", size, 0)
    elif box:
        ImageDraw.Draw(shade).rectangle(box, fill=0)
    scene = Image.composite(Image.new("RGB", size, (13, 12, 13)), scene, shade)
    if image_layers is not None and not image_layers:
        image_layers.append(("photograph", scene, (0, 0)))
    if plan.get("lettering") in ("both", "han", "latin") and index in (0, 1):
        from .lettering import apply_lettering

        protected = Image.new("L", size, 0)
        if box:
            ImageDraw.Draw(protected).rectangle(box, fill=255)
        sector = DIRECTIONS.get(visual_sector(plan), DIRECTIONS["general"])
        if palette := art.get("print"):
            sector = {**sector, "ink": palette["ink"], "paper": palette["paper"]}
        marked = apply_lettering(
            scene,
            plan,
            ts,
            sector,
            plan.get("design", {}).get("id", "product"),
            protected,
            margin=bool(asset),
        )
        if image_layers is not None:
            difference = ImageChops.difference(scene, marked)
            bounds = difference.getbbox()
            if bounds:
                patch = marked.crop(bounds).convert("RGBA")
                channels = difference.crop(bounds).split()
                patch.putalpha(
                    ImageChops.lighter(
                        ImageChops.lighter(channels[0], channels[1]), channels[2]
                    ).point(lambda v: 255 if v else 0)
                )
                image_layers.append(("letterforms", patch, bounds[:2]))
        scene = marked

    def place_logo(area):
        with Image.open(logo_path) as source:
            logo = ImageOps.contain(source.convert("RGBA"), (area[2] - area[0], area[3] - area[1]))
        scene.paste(logo, area[:2], logo)
        if image_layers is not None:
            image_layers.append(("brand-logo", logo, area[:2]))

    if entries is not None:
        if style and style["accent"] and entries and (not box or mode != "framed"):
            # A framed photograph already carries the accent. A text-only or
            # full-bleed layout can use it at the leading edge of the type group.
            left, top = entries[0][-1][:2]
            position = (left, max(0, top - round(min_edge * .018)))
            rule = Image.new("RGB", (max(1, round(min_edge * .12)), max(1, round(min_edge * .004))),
                             kit.get("color") or style["accent"])
            scene.paste(rule, position)
            if image_layers is not None:
                image_layers.append(("accent-rule", rule, position))
        for value, role, points, area in entries:
            if role == "logo":
                place_logo(area)
                continue
            patch = scene.crop(area)
            if sale_paper:
                accent = "#ffdba4" if evening else "#a13417"
                inks = [accent] if role == "numeric" and not kit.get("color") else []
                ink = best_p10_ink(patch, [*inks, "#211b15", "#fffaf1"])
            elif direction:
                ink = best_p10_ink(patch, [kit.get("color"), direction["ink"], "#181417", "#fffaf1"])
            elif style:
                accents = [kit.get("color"), style["accent"]] if role == "numeric" or value == copy.get("cta") else []
                if role == "display":
                    accents.insert(0, kit.get("color"))
                ink = best_p10_ink(patch, [*accents, *(s["hex"] for s in style["palette"]), "#181417", "#fffaf1"])
            elif kit.get("color") and role in ("display", "numeric"):
                ink = best_p10_ink(patch, [kit["color"], "#181417", "#fffaf1"])
            else:
                ink = best_p10_ink(patch, ["#181417", "#fffaf1"])
            ts.draw(draw, value, area, points, role, ink, align=direction["align"] if direction else "left")
        return scene, layer, box
    if wide:
        brand = (0.05, 0.085, 0.43, 0.15)
        headline = (0.05, 0.19, 0.45, 0.60)
        support = (0.05, 0.65, 0.43, 0.80)
        foot = (0.05, 0.82, 0.45, 0.94)
    else:
        brand = (0.055, 0.045, 0.945, 0.089)
        headline = (0.05, 0.095, 0.96, 0.285)
        support = (0.055, 0.825, 0.945, 0.905)
        foot = (0.055, 0.915, 0.945, 0.975)
    projected = bool(
        asset and asset.name == "subject.png" and art.get("composition") == "projection"
    )
    food_type = bool(
        asset and asset.name == "subject.png" and art.get("composition") == "ingredient"
    )
    if food_type and not wide:
        brand = (0.58, 0.035, 0.95, 0.080)
        headline = (0.052, 0.75, 0.95, 0.88)
        support = (0.055, 0.885, 0.95, 0.937)
        foot = (0.055, 0.939, 0.95, 0.985)
    if projected and not wide:
        brand = (0.055, 0.035, 0.52, 0.075)
        headline = (0.045, 0.69, 0.95, 0.855)
        support = (0.055, 0.865, 0.94, 0.915)
        foot = (0.055, 0.92, 0.945, 0.973)
    if art.get("story") and not wide:
        headline = (0.055, 0.10, 0.62, 0.29)
    material_title = art.get("composition") == "material" and not wide and not shot
    upright = material_title and re.fullmatch(r"[\u3400-\u9fff]{2,7}", copy["title"]) and not re.search("横排|横向排字", plan["original"])
    if material_title:
        headline = (0.065, 0.10, 0.23, 0.70) if upright else (0.052, 0.096, 0.94, 0.215)
    if art.get("print") and not wide:
        headline = (0.055, 0.11, 0.89, 0.28)
        support = (0.055, 0.32, 0.36, 0.48)
    if index == 2 and not wide and not projected:
        headline = (0.055, 0.10, 0.945, 0.235)
    if shot and art.get("composition") == "material" and not wide:
        # The camera moves on the product plane; keep the stationary title outside its sweep.
        headline = (0.05, 0.09, 0.35, 0.32) if index == 2 else (0.05, 0.095, 0.74, 0.17)
    if index == 2 and shot and shot.get("evidence") and not wide:
        headline = (0.055, 0.10, 0.945, 0.235)
    if reference_layout:
        _, brand, headline, support, foot = reference_boxes(treatment, size)

    def line(text, rect, points, role, align="left"):
        if not text:
            return
        area = tuple(round(v * size[i % 2]) for i, v in enumerate(rect))

        def ink(bounds):
            narrated = shot and plan.get("productNarration") is True and plan.get("output", {}).get("duration") == 15
            # A poster plate cannot predict contrast over the merchant's moving footage.
            # Keep a backing on those captions for both playback and the editable project.
            moving_source = bool(shot and (shot.get("footage") or plan.get("shotClips")))
            if not narrated and not moving_source and (shot or plan.get("kind") == "video") and not plan.get("videoBackground"):
                # An average can hide a light-to-dark transition across one headline.
                patch = scene.crop(bounds).convert("RGB").resize((20, 12), Image.Resampling.BOX)
                levels = [luminance(pixel) for pixel in np.asarray(patch).reshape(-1, 3)]
                low, high = np.percentile(levels, (12, 88))
                dark = (low + 0.05) / (luminance((25, 21, 25)) + 0.05)
                light = (luminance((255, 248, 238)) + 0.05) / (high + 0.05)
                if max(dark, light) >= 4.5:
                    return "#191519" if dark >= light else "#fff8ee"
            elif not narrated and not moving_source:
                if plan.get("videoBackground"):
                    return "#fff8ee"
                if palette := art.get("print"):
                    return palette["ink"]
                patch = scene.crop(bounds)
                if (preferred := (plan.get("posterRecipe") or {}).get("titleInk")) and rect == headline:
                    return best_p10_ink(patch, [preferred, "#191519", "#fff8ee"])
                return best_p10_ink(patch, ["#191519", "#fff8ee"])
            # Keep the letters legible over moving or mixed light.
            padding = max(2, round(min_edge * 0.006))
            left, top, right, bottom = bounds
            backing = (left - padding, top - padding, right + padding, bottom + padding)
            draw.rounded_rectangle(backing, radius=padding, fill=(20, 20, 24, 218))
            layer.info.setdefault("titleBackings", []).append((backing, padding))
            return "#fffaf3"

        ts.draw(draw, text, area, min_edge * points / 1080, role, ink, align=align)

    if logo_path:
        left, top, right, bottom = brand
        edge = round(h * (bottom - top))
        pos = round(w * left), round(h * top)
        place_logo((*pos, pos[0] + edge, pos[1] + edge))
        brand = (left + (edge + min_edge * 0.016) / w, top, right, bottom)
    brand_name = kit.get("name") or plan["profile"].get("name", "")
    if not shot or (index == 3 and shot.get("line") != brand_name):
        line(brand_name, brand, 36, "body")
    role = "serif" if (plan.get("design") or {}).get("id") == "editorial" else "display"
    if projected:
        role = "serif"
    if shot:
        line(shot["line"], headline, 155 if index != 2 else 110, role)
        if index == 3 and plan.get("photoDetail") and not wide and not shot["line"]:
            # A stationary product name or approved offer above the packshot
            # leaves the lower speech band in the same place across the cut.
            line(shot.get("caption"), (.06, .10, .94, .175), 69, "display", align="center")
        else:
            line(shot.get("caption"), foot, 39, "body")
    else:
        title = "\n".join(copy["title"]) if upright else copy["title"]
        points = reference_layout["points"] if reference_layout else 225
        title_role = "serif" if material_title else role
        if reference_layout:
            title_role = reference_layout["role"]
            if re.fullmatch(r".{3,14}[，。！？：].{3,16}", title) and ts.width(
                title, round(min_edge * points / 1080), title_role
            ) > w * (headline[2] - headline[0]):
                title = re.sub(r"([，。！？：])", r"\1\n", title, count=1)
        line(title, headline, points, (plan.get("posterRecipe") or {}).get("titleFace", title_role))
        # Full copy is included in copy.txt. The key visual carries its factual support.
        if copy.get("writingSkill", {}).get("posterHeadings") or copy.get("engine") == "商家定稿":
            line(copy.get("posterDeck") or copy.get("body"), support, 48, "body")
            line(poster_footer(copy, copy.get("offer"), copy.get("terms")), foot, 36, "body")
        else:
            support_text = (
                copy.get("offer")
                or art.get("detail")
                or ("" if food_type or art.get("composition") == "material" else re.split(r"[。！？]", copy.get("body", ""))[0])
            )
            if plan.get("bundleRole") and plan.get("kind") == "poster":
                support_text = copy.get("body") or support_text
                if copy.get("offer") and copy["offer"] not in support_text:
                    support_text = copy["offer"] + "  " + support_text
            if copy.get("terms") and copy["terms"] not in support_text:
                support_text += "  " + copy["terms"]
            if (
                not wide
                and not reference_layout
                and not art.get("print")
                and asset
                and asset.name == "subject.png"
                and support_text
                and box
                and box[3] < round(support[1] * h) - max(6, round(min_edge * 0.014))
            ):
                # Subtle editorial hairline separating the studio stage from the offer/footer strip.
                rule_y = round((support[1] - 0.010) * h)
                rx0, rx1 = round(support[0] * w), round(support[2] * w)
                patch_r = scene.crop((rx0, max(0, rule_y - 2), rx1, min(h, rule_y + 3)))
                rule_hex = best_p10_ink(patch_r, ["#191519", "#fff8ee"])
                rule_rgb = ImageColor.getrgb(rule_hex)
                draw.line(
                    (rx0, rule_y, rx1, rule_y),
                    fill=(*rule_rgb, 68),
                    width=max(1, round(min_edge * 0.0018)),
                )
            line(support_text, support, 44, "body")
            line(copy.get("cta"), foot, 42, "display")
    return scene, layer, box


def camera_window_float(size, shot, tick, pace="steady", style=None):
    """Return sub-pixel floating-point camera bounds over the photographic layer."""
    w, h = float(size[0]), float(size[1])
    # Anchor the detail before the push, and hold the end frame for the name or offer.
    if shot == 2:
        t = max(0.0, tick - 10) / 61.0
    elif shot == 3:
        t = min(tick, 53) / 53.0
    else:
        t = tick / 71.0
    t = max(0.0, min(1.0, float(t)))
    ease = t * t * (3.0 - 2.0 * t)
    if style == "orbit_hero":
        # Smooth lateral arc + restrained push-in, landing cleanly on packshot.
        if shot == 1:
            zoom, ax, ay = 1.18 - 0.14 * ease, 0.20 + 0.42 * ease, 0.56 - 0.04 * ease
        elif shot == 2:
            zoom, ax, ay = 1.06 + 0.14 * ease, 0.72 - 0.34 * ease, 0.54
        elif shot >= 4:
            strength = (0.12, 0.08, 0.15, 0.08)[(shot - 4) % 4]
            zoom, ax, ay = 1.0 + strength * (1.0 - ease), 0.25 + 0.48 * ease, 0.52
        else:
            zoom, ax, ay = 1.06 - 0.06 * ease, 0.54, 0.56
    elif style == "liquid_flow":
        # Gentle macro push with fluid diagonal drift.
        if shot == 1:
            zoom, ax, ay = 1.04 + 0.15 * ease, 0.42 + 0.16 * ease, 0.62 - 0.10 * ease
        elif shot == 2:
            zoom, ax, ay = 1.08 + 0.14 * ease, 0.58 - 0.14 * ease, 0.50 + 0.06 * ease
        elif shot >= 4:
            zoom, ax, ay = 1.05 + 0.10 * ease, 0.38 + 0.24 * ease, 0.55
        else:
            zoom, ax, ay = 1.05 - 0.05 * ease, 0.52, 0.56
    elif style == "light_sweep":
        # Controlled commercial dolly matching a sweeping softbox key light.
        if shot == 1:
            zoom, ax, ay = 1.16 - 0.12 * ease, 0.30 + 0.28 * ease, 0.56
        elif shot == 2:
            zoom, ax, ay = 1.05 + 0.13 * ease, 0.68 if w > h else 0.46 + 0.12 * ease, 0.54
        elif shot >= 4:
            zoom, ax, ay = 1.08 - 0.06 * ease, 0.34 + 0.30 * ease, 0.52
        else:
            zoom, ax, ay = 1.05 - 0.05 * ease, 0.52, 0.57
    elif style == "sensory_steam":
        # Probe macro slow rise through rising steam.
        if shot == 1:
            zoom, ax, ay = 1.06 + 0.13 * ease, 0.48, 0.64 - 0.16 * ease
        elif shot == 2:
            zoom, ax, ay = 1.05 + 0.15 * ease, 0.54, 0.58 - 0.12 * ease
        elif shot >= 4:
            zoom, ax, ay = 1.04 + 0.10 * ease, 0.46 + 0.12 * ease, 0.56 - 0.08 * ease
        else:
            zoom, ax, ay = 1.05 - 0.05 * ease, 0.52, 0.56
    elif style == "studio_minimal":
        # Restrained luxury gallery pull/push with minimal lateral travel.
        if shot == 1:
            zoom, ax, ay = 1.10 - 0.08 * ease, 0.46 + 0.08 * ease, 0.54
        elif shot == 2:
            zoom, ax, ay = 1.03 + 0.09 * ease, 0.52, 0.54
        elif shot >= 4:
            zoom, ax, ay = 1.06 - 0.05 * ease, 0.48 + 0.06 * ease, 0.52
        else:
            zoom, ax, ay = 1.04 - 0.04 * ease, 0.50, 0.55
    else:
        if shot == 1:
            zoom, ax, ay = 1.20 - 0.17 * ease, 0.28 + 0.20 * ease, 0.56
        elif shot == 2:
            zoom, ax, ay = 1.04 + 0.12 * ease, 0.73 if w > h else 0.50, 0.55
        elif shot >= 4:
            strength = (0.10, 0.05, 0.14, 0.065)[(shot - 4) % 4]
            zoom, ax, ay = 1.0 + strength * (1.0 - ease), 0.30 + 0.40 * ease, 0.50
        else:
            zoom, ax, ay = 1.055 - 0.055 * ease, 0.55, 0.58
    travel = {"quiet": 0.55, "brisk": 1.22}.get(pace, 1.0)
    zoom = 1.0 + (zoom - 1.0) * travel
    cw, ch = w / zoom, h / zoom
    x = max(0.0, min(w - cw, (w - cw) * ax))
    y = max(0.0, min(h - ch, (h - ch) * ay))
    return (x, y, x + cw, y + ch)


def camera_window(size, shot, tick, pace="steady", style=None):
    """Move the lens over the photographic layer; editorial type stays on screen."""
    x, y, r, b = camera_window_float(size, shot, tick, pace, style)
    w, h = size
    cw, ch = max(1, round(r - x)), max(1, round(b - y))
    ix = max(0, min(w - cw, round(x)))
    iy = max(0, min(h - ch, round(y)))
    return ix, iy, ix + cw, iy + ch


def _extent_sample(image, box, dims):
    """Sub-pixel EXTENT sampling avoids integer-pixel jitter during slow camera moves."""
    w, h = dims
    if (
        image.size == dims
        and abs(box[0]) < 1e-6
        and abs(box[1]) < 1e-6
        and abs(box[2] - w) < 1e-6
        and abs(box[3] - h) < 1e-6
    ):
        return image.copy()
    return image.transform(
        dims,
        Image.Transform.EXTENT,
        box,
        resample=Image.Resampling.BILINEAR,
    )


def film_planes(layers, size):
    """Place the subject and contact shadow in front of the photographic set."""
    if not layers or layers[0][0] != "background":
        return None
    near = Image.new("RGBA", size)
    for _, image, xy in layers[1:]:
        near.alpha_composite(image.convert("RGBA"), dest=xy)
    return layers[0][1], near


def moving_frame(plate, foreground, index, tick, pace="steady", style=None, sweep=None, progress=None, protect_box=None):
    dims = plate.size
    window = camera_window_float(dims, index, tick, pace, style)
    if foreground is None:
        frame = _extent_sample(plate, window, dims)
    else:
        # During a dolly the distant set travels less than the product nearest the lens.
        far = tuple(
            v + (target - v) * 0.45 for v, target in zip((0.0, 0.0, float(dims[0]), float(dims[1])), window)
        )
        frame = _extent_sample(plate, far, dims)
        subject = _extent_sample(foreground, window, dims)
        frame.paste(subject, mask=subject.getchannel("A"))
    if sweep and progress is not None:
        from .cinematic_ad import apply_light_sweep

        mapped_protect = None
        if protect_box is not None:
            l, t, r, b = protect_box
            wl, wt, wr, wb = window
            sx = dims[0] / max(1e-6, wr - wl)
            sy = dims[1] / max(1e-6, wb - wt)
            mapped_protect = ((l - wl) * sx, (t - wt) * sy, (r - wl) * sx, (b - wt) * sy)
        frame = apply_light_sweep(
            frame,
            progress,
            angle=sweep.get("angle", 30.0),
            width=sweep.get("width", 0.24),
            strength=sweep.get("strength", 0.20),
            tint=tuple(sweep.get("tint", (255, 248, 232))),
            protect_box=mapped_protect,
        )
    return frame
