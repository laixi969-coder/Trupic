"""Lay out printed pieces once for the PDF and its two previews."""

import io
import re

from PIL import Image, ImageDraw, ImageOps
from PIL.ImageColor import getrgb

from .industry_notes import BRIEFS
from .material_formats import PAPER_FORMATS
from .typography import Typesetter
from .visual_review import LayoutOverflow


# The copy selects a palette only. No sample artwork enters the PDF.
_COLLECTIONS = {
    "table": "chinese_food hotpot snacks barbecue world_food meat seafood deli",
    "cup": "tea coffee milk_tea bar",
    "steam": "bakery grocery snack_retail food_making",
    "leaf": "fruit fresh_food farming gardening environment",
    "fold": "apparel convenience jewelry electronics online_store resale photo film design creator craft textiles printing",
    "flower": "flowers cosmetics beauty nails spa wellness weddings yoga dance mother_baby",
    "landscape": "outdoors hotel travel attractions",
    "book": "books early_ed academic languages art_lessons vocational science_ed writing research",
    "arch": "interior homeware building property estate construction cleaning repairs",
    "wave": "software ai it_services hardware gaming games music_venue automation",
    "lines": "cars auto_repair car_care bikes car_rental driving logistics energy machinery fitness sports moving",
}
_EDITION = {
    title: next((theme for theme, codes in _COLLECTIONS.items() if key in codes.split()), "rings")
    for key, brief in BRIEFS.items() for title in (brief.invitation, brief.choice)
}
_INKS = {
    # ground, type, accent, contrasting spot
    "cup": ("#f2e4ce", "#3b2720", "#8b3925", "#d7653e"),
    "steam": ("#f9e9c2", "#492820", "#904124", "#d78524"),
    "lines": ("#132e39", "#fdf5e4", "#ffb46c", "#ef623e"),
    "rings": ("#ebefe9", "#193836", "#275e6b", "#7ba8a1"),
    "table": ("#ffefcb", "#47241d", "#a73517", "#de5425"),
    "leaf": ("#fcf5d6", "#16382b", "#436329", "#f49827"),
    "fold": ("#f7efdf", "#1f3055", "#963727", "#ef623a"),
    "flower": ("#f6e6dc", "#421e32", "#8e2a4c", "#d97885"),
    "landscape": ("#f7eecf", "#142f37", "#206360", "#ec6036"),
    "book": ("#e8eff6", "#18294a", "#294f94", "#e39232"),
    "arch": ("#efe4d6", "#392519", "#894023", "#bb653d"),
    "wave": ("#142641", "#f6f9ec", "#88e6d6", "#6b8bf5"),
}


def photo_area(safe, kind):
    """Fractions of the printable area, with space for a QR below on compact pieces."""
    w, h = safe["width"], safe["height"]
    return (
        (w, h * 0.27)
        if kind in ("menu", "flyer", "insert_card")
        else (w * 0.24, h * 0.41)
    )


def display_footer(w, h, details, has_qr):
    code = min(w * .24, h * .19, 120) if has_qr else 0
    copy = h * min(.42, .21 + len(details) / 1100) if details else 0
    return max(code, copy)


def display_photo_area(w, h, footer):
    # Reserve 42% of the area above the footer for type, plus two gutters.
    return w, (h - footer) * .58 - h * .06


def placed_photo(path, paper):
    with Image.open(path) as source:
        photo = ImageOps.exif_transpose(source)
        if "A" not in photo.getbands():
            return photo.convert("RGB")
        alpha = photo.getchannel("A")
        if not (bounds := alpha.getbbox()):
            raise ValueError("抠图主体为空，请使用原图。")
        result = Image.new("RGB", photo.size, paper)
        result.paste(photo, (0, 0), alpha)
        return result.crop(bounds)


def _jump_track(pf, rect, polygon, text, brand, spot):
    """Lay out every mark once, in millimetres from the top of the media box."""
    sb, bleed = pf["safeBoxMm"], pf["bleedMm"]
    mw, mh = pf["mediaWidthMm"], pf["mediaHeightMm"]
    x, y, width = bleed + sb["left"], bleed + sb["top"], sb["width"]
    start = mh - bleed - sb["startLineMm"]
    distances = [round(t["meters"] * 1000) for t in pf["tiers"]]
    header = min(155, start - distances[-1] - y - 22)
    if width < 160 or header < 80:
        raise ValueError("刻度与文字空间不足，请加大地贴尺寸或降低最高距离。")

    asphalt, red, yellow, white = (26, 26, 28), (190, 39, 26), (248, 200, 44), (255, 255, 255)
    rect(0, 0, mw, mh, asphalt)
    lane = x + width * .14
    rect(lane, 0, width * .86, start, (36, 36, 40))
    for left in (lane - 6, x + width):
        rect(left, 0, 6, start, yellow)
    for offset in (400, 800, 1200):
        middle = start - offset
        if middle - 30 < y + header + 8:
            continue
        cx, hw = lane + width * .44, width * .2
        polygon([(cx-hw, middle+28), (cx, middle-30), (cx+hw, middle+28),
                 (cx+hw-26, middle+28), (cx, middle-6), (cx-hw+26, middle+28)], (54, 54, 60))

    rect(0, 0, mw, y + header, red)
    rect(0, y + header, mw, 8, spot or yellow)
    brand_h = 28 if brand else 0
    if brand:
        text(brand, x, y, width, brand_h, 19, white, align="center")
    title_h = (header - brand_h) * (.58 if pf["subtitle"] else 1)
    text(pf["title"], x, y + brand_h, width, title_h, 44, white, align="center")
    if pf["subtitle"]:
        text(pf["subtitle"], x, y + brand_h + title_h, width,
             header - brand_h - title_h, 24, white, align="center")

    rect(x, start - 14, width, 28, yellow)
    for dx in range(0, int(width), 48):
        polygon([(x + min(width, dx + i), start + j) for i, j in
                 ((0, 14), (22, 14), (34, -14), (12, -14))], asphalt)
    text("起跳线 0.0m · 双脚请勿越线", x, start + 22, width, 36, 24, yellow, align="center")
    foot = pf["details"] or "安全提示：穿高跟鞋、饮酒后及老人儿童请勿参与。"
    text(foot, x, start + 66, width, y + sb["height"] - start - 66, 22, white, align="center")

    # Keep distance numerals on the left, clear of the stripe and prize labels.
    for mm in range(100, distances[-1] + 1, 100):
        major = mm % 500 == 0
        thickness = 2 if major else 1
        rect(x, start - mm - thickness / 2, width * (.10 if major else .05),
             thickness, yellow if major else (150, 150, 158))
        if major and all(abs(mm - d) > 30 for d in distances):
            text(f"{mm / 1000:.1f}M", lane + 4, start - mm - 20, width * .17 - 8,
                 40, 26, white, role="numeric", align="center")

    pf["calibrationChecks"] = []
    for i, (tier, distance) in enumerate(zip(pf["tiers"], distances)):
        line = start - distance
        color = ((243, 164, 46), (234, 102, 40), red)[min(i, 2)]
        badge_w = min(width * .68, 360)
        rect(x, line - 5, width, 10, color)
        rect(x + width - badge_w, line + 5, badge_w, 56, color)
        text(tier["label"], x + width - badge_w + 6, line + 5, badge_w - 12, 56,
             30, asphalt if i < 2 else white, align="center")
        pf["calibrationChecks"].append(dict(
            label=tier["label"], targetMeters=tier["meters"], measuredOffsetMm=start - line,
            errorMm=round(abs(start - line - tier["meters"] * 1000), 4),
        ))


def compose(pf, asset_path, qr_matrix, qr_pil):
    from . import print_material as pm

    bl = pf["bleedMm"]
    mw, mh = pf["mediaWidthMm"], pf["mediaHeightMm"]
    kind = pf["kind"]
    floor = kind == "floor_sticker"
    scale = (3000 if floor else 1300) / max(mw, mh)
    paper, ink, accent = {
        "editorial": ((26, 44, 43), (255, 248, 228), (239, 190, 113)),
        "promo_bright": ((255, 244, 214), (61, 27, 26), (158, 45, 27)),
        "clean_paper": ((250, 248, 236), (38, 50, 45), (39, 98, 74)),
    }[pf["style"]]
    kit = pf.get("brandKit") or {}
    brand = kit.get("name", "")
    if brand and any(brand in pf[k] for k in ("title", "subtitle", "details")):
        brand = ""
    spot = getrgb(kit["color"]) if kit.get("color") and pf["style"] == "editorial" else None
    display = kind not in PAPER_FORMATS
    if display and pf["style"] == "editorial":
        edition = _EDITION.get(pf["title"])
        if edition:
            paper, ink, accent = map(getrgb, _INKS[edition][:3])
    image = Image.new("RGB", (round(mw * scale), round(mh * scale)), paper)
    draw = ImageDraw.Draw(image)
    ops, xobjects = [], []
    sb = pf["safeBoxMm"]
    x, y = bl + sb["left"], bl + sb["top"]
    sw, sh = sb["width"], sb["height"]

    def rect(left, top, width, height, color):
        pm._pdf_rect(ops, left, mh - top - height, width, height, fill_rgb=color)
        draw.rectangle(
            tuple(round(n * scale) for n in (left, top, left + width, top + height)),
            fill=color,
        )

    types = Typesetter()
    pf["printedText"] = []

    def text(
        words, left, top, width, height, size, color=ink, role="body", align="left"
    ):
        if not words:
            return
        # Keep short price conditions and flavour pairs intact instead of a one-character widow.
        if display and len(words) <= 16 and "\n" not in words:
            size = min(size, width * .94 / sum(.57 if c.isascii() else 1 for c in words))
        types.editable_text = []
        box = tuple(n * scale for n in (left, top, left + width, top + height))
        if floor and (left < x or top < y or left + width > x + sw + .01 or top + height > y + sh + .01):
            raise ValueError("文字超出地贴安全区，请调大尺寸。")
        try:
            types.draw(
                draw, words, box, size * scale, role, color, align=align, vertical="middle"
            )
        except LayoutOverflow as exc:
            raise ValueError("文字无法完整排入，请缩短内容或增大尺寸。") from exc
        placed = "".join(run for runs in types.editable_text for _, run, _, _ in runs)
        if re.sub(r"\s+", "", words) != re.sub(r"\s+", "", placed):
            raise ValueError("文字无法完整排入，请缩短内容或增大尺寸。")
        pf["printedText"].append(words)
        for runs in types.editable_text:
            for (px, baseline), run, font, fill in runs:
                if display and font.size / scale < (12 if floor else 2.45):
                    raise ValueError("文字太小，请缩短文案或换用更大的物料。")
                cmap = pm._ttfont(font.path)[2]
                if any(not c.isspace() and ord(c) not in cmap for c in run):
                    raise ValueError("文字含有无法印刷的字符，请替换后重试。")
                pm._pdf_text_outlined(
                    ops,
                    run,
                    px / scale,
                    mh - baseline / scale,
                    font.size / scale,
                    fill,
                    font.path,
                )

    if floor:
        def polygon(points, color):
            pm._pdf_poly(ops, [(px, mh - py) for px, py in points], fill_rgb=color)
            draw.polygon([(round(px * scale), round(py * scale)) for px, py in points], fill=color)

        _jump_track(pf, rect, polygon, text, brand, spot)
        return image, ops, xobjects

    def bitmap(im, name, left, top, width, height):
        data = io.BytesIO()
        im.convert("RGB").save(data, "JPEG", quality=96)
        xobjects.append((name, im.width, im.height, data.getvalue()))
        ops.append(
            f"q {pm._mm(width):.3f} 0 0 {pm._mm(height):.3f} "
            f"{pm._mm(left):.3f} {pm._mm(mh - top - height):.3f} cm /{name} Do Q"
        )
        image.paste(
            im.resize(
                (max(1, round(width * scale)), max(1, round(height * scale))),
                Image.Resampling.LANCZOS,
            ),
            (round(left * scale), round(top * scale)),
        )

    rect(0, 0, mw, mh, paper)
    if not display or spot:
        rect(0, 0, mw, bl + min(sh * 0.035, 5 if not display else 16), spot or accent)
    long_form = kind in ("menu", "flyer", "insert_card")
    has_photo = asset_path and pf["imageResolutionOk"]
    has_qr = bool(qr_matrix) or qr_pil is not None
    side = min(sw * 0.26, sh * (0.36 if has_photo else 0.62)) if has_qr else 0
    if display:
        side = min(sw * 0.24, sh * 0.19, 120) if has_qr else 0
        if has_qr and side < 18:
            raise ValueError("二维码空间不足，请调大物料尺寸。")
    column = max(
        side, sw * 0.24 if kind == "coupon" or has_photo and not long_form else 0
    )
    body_w = sw if long_form else sw - column - (sw * 0.05 if column else 0)
    if kind == "coupon":
        stub_left = x + body_w + sw * 0.024
        for i in range(14):
            rect(stub_left, y + sh * i / 14, 0.3, sh / 24, accent)
        if not has_photo:
            stub_h = sh - side if has_qr else sh
            text(
                "核销联",
                x + sw - column,
                y,
                column,
                stub_h,
                min(column / 4.5, stub_h / 3, 6),
                accent,
                align="center",
            )
    if has_photo and not display:
        pw, ph = photo_area(sb, kind)
        photo = placed_photo(asset_path, paper)
        factor = min(pw / photo.width, ph / photo.height)
        fw, fh = photo.width * factor, photo.height * factor
        left = x + (sw - fw) / 2 if long_form else x + sw - fw
        top = y + sh * 0.31 if long_form else y
        photo.thumbnail(
            (max(1, round(fw * 300 / 25.4)), max(1, round(fh * 300 / 25.4)))
        )
        bitmap(photo, "Photo", left, top, fw, fh)

    if has_qr:
        qx, qy = x + sw - side, y + sh - side
        rect(qx, qy, side, side, (255, 255, 255))
        if qr_matrix:
            cell = side / (len(qr_matrix) + 4)
            for row, values in enumerate(qr_matrix):
                for col, on in enumerate(values):
                    if on:
                        rect(
                            qx + (col + 2) * cell,
                            qy + (row + 2) * cell,
                            cell + 0.008,
                            cell + 0.008,
                            (16, 24, 20),
                        )
        else:
            bitmap(qr_pil, "QR", qx, qy, side, side)

    name_h = sh * (.075 if display else .08) if brand else 0
    if brand:
        text(brand, x, y, body_w, name_h, min(sw * .065, name_h * .75))
    if display:
        # One complete offer line. No number is detached from its threshold or unit.
        footer = display_footer(sw, sh, pf["details"], has_qr)
        bottom = y + sh - footer
        head_h = (bottom - y) * (.42 if has_photo else .86) - name_h
        title_h = head_h * (.59 if pf["subtitle"] else 1)
        text(pf["title"], x, y + name_h, sw, title_h, min(sw * .205, title_h * .93), role="serif")
        if pf["subtitle"]:
            text(pf["subtitle"], x, y + name_h + title_h, sw, head_h - title_h,
                 min(sw * .135, (head_h - title_h) * .92), accent)
        top = y + name_h + head_h + sh * .025
        _, height = display_photo_area(sw, sh, footer)
        if has_photo:
            photo = placed_photo(asset_path, paper)
            factor = min(sw / photo.width, height / photo.height)
            fw, fh = photo.width * factor, photo.height * factor
            bitmap(photo, "Photo", x + (sw - fw) / 2, top + (height - fh) / 2, fw, fh)
        if pf["details"]:
            width = sw - (side + sw * .05 if has_qr else 0)
            rect(x, bottom, width, max(.25, sh * .002), accent)
            text(pf["details"], x, bottom + sh * .015, width, footer - sh * .015,
                 min(sw * .065, sh * .061))
        return image, ops, xobjects

    title_h = sh * (
        0.18 if long_form or kind == "shelf_tag" and pf["subtitle"] else 0.25
    )
    text(
        pf["title"],
        x,
        y + sh * 0.09,
        body_w,
        title_h,
        min(sw * 0.115, title_h * 0.78),
        role="serif",
    )
    subtitle_y = y + (
        sh * 0.60 if long_form and has_photo else sh * (0.32 if long_form else 0.37)
    )
    subtitle_h = sh * (0.13 if long_form else 0.24)
    if kind == "shelf_tag" and pf["subtitle"]:
        subtitle_y, subtitle_h = y + sh * 0.29, sh * 0.33
    if pf["subtitle"]:
        text(
            pf["subtitle"],
            x,
            subtitle_y,
            body_w,
            subtitle_h,
            min(sw * (0.15 if kind == "shelf_tag" else 0.085), subtitle_h * 0.78),
            accent,
        )
    detail_y = subtitle_y + (subtitle_h if pf["subtitle"] else 0) + sh * 0.035
    detail_w = sw - side - sw * 0.05 if long_form and has_qr else body_w
    rect(x, detail_y, detail_w, max(0.25, min(0.8, sh * 0.004)), accent)
    detail_y += sh * 0.025
    details = pf["details"]
    if kind in ("menu", "insert_card"):
        rows = [p.strip() for p in re.split(r"[；;\n]+", details) if p.strip()]
        if kind == "menu" and rows:
            row_h = min((y + sh - detail_y) / len(rows), sh * 0.11)
            # Customers scan prices down the right edge. Keep descriptive rows at full width.
            for i, row in enumerate(rows):
                price = re.search(r"(?:[¥￥]\s*\d|\d+(?:\.\d+)?\s*元).*$", row)
                top = detail_y + i * row_h
                if price and price.start() > 0:
                    text(row[: price.start()], x, top, detail_w * 0.60, row_h, 7)
                    text(
                        price.group(),
                        x + detail_w * 0.62,
                        top,
                        detail_w * 0.38,
                        row_h,
                        7,
                        accent,
                        align="right",
                    )
                else:
                    text(row, x, top, detail_w, row_h, 7)
                if i + 1 < len(rows):
                    rect(x, top + row_h, detail_w, 0.22, accent)
            return image, ops, xobjects
        details = "\n".join(rows)
    text(
        details,
        x,
        detail_y,
        detail_w,
        max(1, y + sh - detail_y),
        min(sw * 0.055, sh * 0.087, 7 if kind == "menu" else 5.5),
    )
    return image, ops, xobjects
