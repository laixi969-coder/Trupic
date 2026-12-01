"""Compose a source-backed product close-up with a complete identifying view."""

import re

from PIL import Image, ImageDraw, ImageOps

from .campaign import poster_footer
from .design import visual_requests
from .poster_composition import mean_color, pixel_box
from .shot_detail import normalized_box, product_detail


def located_feature(plan, asset):
    detail = product_detail(plan, asset)
    if (not detail or not normalized_box(detail.get("region"))
            or detail.get("source") == "完整原图" or detail.get("label") == "商品轮廓"):
        return None
    a, b, c, d = detail["region"]
    return detail if (c - a) * (d - b) < .80 else None


def poster_feature(plan, asset, copy):
    if (not asset or plan.get("bundleRole") or plan.get("layoutOverride") or plan.get("references")
            or plan.get("moment") or plan.get("design", {}).get("selection", "auto") != "auto"
            or plan.get("posterArt", {}).get("print") or plan.get("posterArt", {}).get("story")
            or (copy.get("offer") and copy.get("terms"))):
        return None
    if not any(item["id"] in ("paid_social", "poster_design") for item in plan.get("skillPlan", {}).get("skills", [])):
        return None
    original = plan.get("original", "")
    if re.search(r"(?:不要|不用|避免|禁止|只要全[貌景]).{0,5}(?:局部|特写|放大)|只(?:用|要|看)全[貌景]", original):
        return None
    study = plan.get("skillPlan", {}).get("study", {})
    if plan.get("markedDetail") or study.get("detail") or re.search(r"特写|放大.{0,9}细节|材质|纹理|卖点|细节海报", visual_requests(original)):
        return located_feature(plan, asset)


def draw_feature(plate, photo, region, area, layers=None):
    """Expand around the selected region to fit the window without losing its edges."""
    aw, ah = photo.size
    left, top, right, bottom = region
    cx, cy = (left + right) * aw / 2, (top + bottom) * ah / 2
    width, height = (right - left) * aw, (bottom - top) * ah
    l, t, r, b = area
    aspect = (r - l) / (b - t)
    cw = min(aw, max(width, height * aspect) * 1.15)
    ch = min(ah, max(height, width / aspect) * 1.15)
    x = round(max(0, min(aw - cw, cx - cw / 2)))
    y = round(max(0, min(ah - ch, cy - ch / 2)))
    crop = (x, y, min(aw, x + max(1, round(cw))), min(ah, y + max(1, round(ch))))
    patch = ImageOps.contain(photo.crop(crop), (r - l, b - t), Image.Resampling.LANCZOS)
    px, py = l + (r - l - patch.width) // 2, t + (b - t - patch.height) // 2
    plate.paste(patch, (px, py), patch if patch.mode == "RGBA" else None)
    if layers is not None:
        layers.append(("product-detail", patch, (px, py)))
    sx, sy = patch.width / (crop[2] - x), patch.height / (crop[3] - y)
    return (px - x * sx, py - y * sy, px + (aw - x) * sx, py + (ah - y) * sy)


def feature_poster(plan, copy, asset, size, ts, detail, layers, logo_path=None):
    with Image.open(asset) as opened:
        photo = opened.convert("RGBA" if "A" in opened.getbands() else "RGB")
    w, h = size
    unit = min(size)
    warm = plan.get("posterArt", {}).get("productLight") in ("gloss", "soft")
    mean = mean_color(photo)
    paper = tuple(int(239 + c * .045) for c in mean) if warm else tuple(int(15 + c * .09) for c in mean)
    ink = "#211e1e" if warm else "#fff9ed"
    plate = Image.new("RGB", size, paper)
    if layers is not None:
        layers.append(("stage", plate.copy(), (0, 0)))
    if w > h:
        macro = (.0, .0, .54, 1.0)
        primary, heading = (.77, .59, .96, .93), (.58, .18, .96, .57)
        caption, support, sign = (.58, .08, .95, .16), (.58, .62, .75, .92), (.58, .925, .96, .985)
    elif warm:
        macro, primary = (.43, .29, 1.0, .91), (.055, .42, .39, .79)
        heading, caption = (.055, .075, .96, .23), (.435, .24, .96, .285)
        support, sign = (.055, .80, .395, .925), (.055, .935, .95, .982)
    else:
        macro, primary = (0, 0, 1, .565), (.695, .60, .965, .925)
        heading, caption = (.055, .64, .68, .815), (.055, .585, .68, .64)
        support, sign = (.055, .825, .66, .92), (.055, .935, .96, .981)
    project = draw_feature(plate, photo, detail["region"], pixel_box(macro, size), layers)
    ts.feature_proof = (project, detail["region"])
    # Keep the whole product separately, with the original canvas-to-output mapping.
    bounds = photo.getchannel("A").getbbox() if photo.mode == "RGBA" else None
    x0, y0, x1, y1 = bounds or (0, 0, *photo.size)
    l, t, r, b = pixel_box(primary, size)
    full = ImageOps.contain(photo.crop((x0, y0, x1, y1)), (r - l, b - t), Image.Resampling.LANCZOS)
    x, y = l + (r - l - full.width) // 2, t + (b - t - full.height) // 2
    plate.paste(full, (x, y), full if full.mode == "RGBA" else None)
    if layers is not None:
        layers.append(("source-photo", full, (x, y)))
    sx, sy = full.width / (x1 - x0), full.height / (y1 - y0)
    box = (x - x0 * sx, y - y0 * sy, x + (photo.width - x0) * sx, y + (photo.height - y0) * sy)
    overlay = Image.new("RGBA", size)
    draw = ImageDraw.Draw(overlay)
    def write(value, area, ratio, role):
        ts.draw(draw, value, pixel_box(area, size), unit * ratio, role, ink)

    write(detail["label"], caption, .035, "body")
    write(copy["title"], heading, .122 if warm else .117, "serif" if warm else "display")
    write(copy.get("posterDeck") or copy.get("body"), support, .041, "body")
    footer = poster_footer(copy, copy.get("offer"), copy.get("terms"))
    brand = (plan.get("brandKit") or {}).get("name") or plan.get("profile", {}).get("name")
    if logo_path:
        left, top, right, bottom = pixel_box(sign, size)
        with Image.open(logo_path) as src:
            logo = ImageOps.contain(src.convert("RGBA"), (round(.13 * unit), bottom - top))
        plate.paste(logo, (left, top), logo)
        if layers is not None:
            layers.append(("brand-logo", logo, (left, top)))
        sign = (sign[0] + .15 * unit / w, sign[1], sign[2], sign[3])
    write("  ".join(dict.fromkeys(filter(None, (brand, footer)))), sign, .030, "body")
    return plate, overlay, box
