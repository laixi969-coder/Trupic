"""Lay out printed pieces once for the PDF and its two previews."""

import io
import re

from PIL import Image, ImageDraw, ImageOps

from .industry_notes import BRIEFS
from .material_formats import PAPER_FORMATS
from .typography import Typesetter


# Abstract spot illustrations only accompany our own draft headlines. A
# custom title never triggers an unrelated product based on partial keywords.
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


def compose(pf, asset_path, qr_matrix, qr_pil):
    from . import print_material as pm

    bl = pf["bleedMm"]
    mw, mh = pf["mediaWidthMm"], pf["mediaHeightMm"]
    scale = 1300 / max(mw, mh)
    kind = pf["kind"]
    paper, ink, accent = {
        "editorial": ((26, 44, 43), (255, 248, 228), (239, 190, 113)),
        "promo_bright": ((255, 244, 214), (61, 27, 26), (158, 45, 27)),
        "clean_paper": ((250, 248, 236), (38, 50, 45), (39, 98, 74)),
    }[pf["style"]]
    display = kind not in PAPER_FORMATS
    if display and pf["style"] == "editorial":
        paper, ink, accent = {
            "tea-editorial": ((245, 242, 222), (22, 59, 45), (126, 65, 26)),
            "food-promo": ((49, 19, 16), (255, 242, 211), (255, 185, 91)),
            "viennoiserie": ((253, 241, 215), (66, 35, 26), (146, 57, 21)),
        }.get(pf["artDirection"], (paper, ink, accent))
    edition = None
    if display and not asset_path and pf["style"] == "editorial" and pf["artDirection"] == "typographic":
        edition = _EDITION.get(pf["title"])
        if edition:
            from PIL.ImageColor import getrgb
            paper, ink, accent, spot = map(getrgb, _INKS[edition])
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
        types.draw(
            draw, words, box, size * scale, role, color, align=align, vertical="middle"
        )
        placed = "".join(run for runs in types.editable_text for _, run, _, _ in runs)
        if re.sub(r"\s+", "", words) != re.sub(r"\s+", "", placed):
            raise ValueError("文字无法完整排入，请缩短内容或增大尺寸。")
        pf["printedText"].append(words)
        for runs in types.editable_text:
            for (px, baseline), run, font, fill in runs:
                if display and font.size / scale < 2.45:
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
    if not display:
        rect(0, 0, mw, bl + min(sh * 0.035, 5), accent)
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
        with Image.open(asset_path) as src:
            photo = ImageOps.exif_transpose(src).convert("RGB")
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

    if display:
        theme, scene = pm.artwork(pf["title"], pf["subtitle"])
        source = asset_path if has_photo else None if asset_path else scene
        tea = theme == "tea-editorial" and not asset_path
        visual = bool(source or tea or edition)
        # One complete offer line. No number is detached from its threshold or unit.
        detail_h = sh * min(.42, .21 + len(pf["details"]) / 1100) if pf["details"] else 0
        footer = max(side, detail_h)
        bottom = y + sh - footer
        head_h = (bottom - y) * (.42 if visual else .86)
        title_h = head_h * (.59 if pf["subtitle"] else 1)
        text(pf["title"], x, y, sw, title_h, min(sw * .205, title_h * .93), role="serif")
        if pf["subtitle"]:
            text(pf["subtitle"], x, y + title_h, sw, head_h - title_h,
                 min(sw * .135, (head_h - title_h) * .92), accent)
        top = y + head_h + sh * .025
        height = bottom - top - sh * .035
        if source:
            with Image.open(source) as src:
                photo = ImageOps.exif_transpose(src).convert("RGB")
            if has_photo:
                factor = min(sw / photo.width, height / photo.height)
                fw, fh = photo.width * factor, photo.height * factor
            else:
                fw, fh = sw, height
                photo = ImageOps.fit(photo, (max(1, round(fw * scale)), max(1, round(fh * scale))),
                                     method=Image.Resampling.LANCZOS)
            bitmap(photo, "Photo", x + (sw - fw) / 2, top + (height - fh) / 2, fw, fh)
        elif tea:
            _teacup(draw, ops, x, top, sw, height, scale, mh)
        elif edition:
            _illustration(draw, ops, x, top, sw, height, scale, mh, edition, paper, ink, accent, spot)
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


def _illustration(draw, ops, x, y, width, height, scale, mh, edition, paper, ink, accent, spot):
    """Use the same flat ink paths at both proof and print resolution."""
    from math import sin, cos, pi, tau
    from . import print_material as pm

    # Work in a 160 × 100 field, centred at the origin, without stretching it.
    unit = min(width / 160, height / 100)
    cx, cy = x + width / 2, y + height / 2

    def shape(color, points):
        xy = [(cx + unit * a, cy + unit * b) for a, b in points]
        draw.polygon([(round(a * scale), round(b * scale)) for a, b in xy], color)
        pm._pdf_poly(ops, [(a, mh - b) for a, b in xy], fill_rgb=color)

    def oval(color, a, b, r, h=None, angle=0):
        u, v = cos(angle), sin(angle)
        shape(color, ((a + i*u - j*v, b + i*v + j*u)
                      for t in range(96)
                      for i, j in [(r*cos(t*tau/96), (h or r)*sin(t*tau/96))]))

    if edition == "cup":
        oval(ink, 32, -6, 20)
        oval(paper, 32, -6, 13)
        oval(spot, -7, -6, 38)
        shape(spot, [(-45,-14),(31,-14),(31,-6),(-45,-6)])
        shape(paper, [(-46,-45),(32,-45),(32,-14),(-46,-14)])
        oval(ink, -7, -14, 38, 5)
        oval(accent, -7, 38, 54, 3)
        for k in (-1,0,1):
            oval(ink, k*14-7, -32, 2, 10, .3)
    elif edition == "steam":
        for i in range(3):
            oval(spot, -38 + 38*i, 0, 19, 41, .47)
            oval(paper, -40 + 38*i, -4, 3, 25, .47)
    elif edition == "lines":
        for i in range(6):
            shift = 17*i
            shape(spot if i<3 else accent, [(-69+shift,33),(-26+shift,-33),
                                           (-16+shift,-33),(-59+shift,33)])
    elif edition == "rings":
        for i in range(3):
            oval((ink,accent,spot)[i], 33*(i-1), 0, 36)
            oval(paper, 33*(i-1), 0, 28)
    elif edition == "table":
        for r, color in [(45, spot), (38, paper), (36, spot), (29, paper)]:
            oval(color, -12, 0, r)
        for shift in (0, 8):
            shape(ink, [(shift+34, 44), (shift+49,-44), (shift+53,-44), (shift+36,44)])
    elif edition == "leaf":
        oval(spot, 0, 12, 33)
        oval(ink, -19, -29, 25, 9, .48)
        oval(accent, 16, -30, 21, 8, -.67)
        oval(paper, -15, 0, 10, 3, -.85)
    elif edition == "fold":
        shape(ink, [(-62,-29),(-16,-44),(20,30),(-25,44)])
        shape(spot, [(-26,-31),(22,-45),(59,29),(10,44)])
        shape(accent, [(-26,-31),(-16,-34),(16,32),(10,44)])
        oval(paper, 16, -21, 10)
    elif edition == "flower":
        for i in range(10):
            t = i*pi/5
            oval(spot if i % 2 else accent, 23*cos(t), 23*sin(t), 23, 7, t)
        oval(paper, 0, 0, 11)
        oval(ink, 0, 0, 6)
    elif edition == "landscape":
        oval(spot, 25,-19,24)
        shape(accent,[(-76,36),(-16,-35),(37,36)])
        shape(ink,[(-35,36),(32,-19),(76,36)])
        shape(paper,[(-27,-21),(-16,-34),(-6,-21),(-16,-25)])
    elif edition == "book":
        oval(spot, 0, -19, 25)
        for side in (-1,1):
            for y0, color in [(0,ink),(-7,paper),(-10,accent)]:
                shape(color, [(2*side, 41+y0),(60*side,22+y0),(60*side,-13+y0),(2*side,6+y0)])
    elif edition == "arch":
        for r, color in [(46,spot),(36,paper),(32,accent),(22,paper)]:
            oval(color, -10, 1, r)
            shape(color, [(-10-r,1),(r-10,1),(r-10,43),(-10-r,43)])
        oval(ink, 38, 23, 20)
    elif edition == "wave":
        for i in range(11):
            oval(accent if i < 6 else spot, (i-5)*12, 12*sin(i*.72), 4, 15+16*sin(i*pi/10))


def _teacup(draw, ops, x, y, width, height, scale, mh):
    """An overhead ceramic cup in flat inks. The same curves go to screen and press."""
    from math import cos, sin, tau
    from . import print_material as pm

    def shape(points, color):
        draw.polygon([(round(a * scale), round(b * scale)) for a, b in points], color)
        pm._pdf_poly(ops, [(a, mh - b) for a, b in points], fill_rgb=color)

    r = min(width * .29, height * .465)
    cx, cy = x + width * .56, y + height / 2
    for k, offset, color in [(1, -.43, (199, 193, 157)), (1, 0, (208, 202, 170)),
                             (.97, 0, (255, 254, 243)), (.81, 0, (193, 169, 70)),
                             (.74, .015, (216, 198, 106)), (.59, .075, (234, 217, 128))]:
        shape([(cx + r * (offset + k * cos(tau * i / 120)), cy + r * k * sin(tau * i / 120))
               for i in range(120)], color)
    for a, b, angle in [(-.15, .12, .8), (.09, -.13, -.55), (-.10, -.24, .35)]:
        def leaf(t):
            u, v = .32 * cos(t), .055 * sin(t) ** 3 + .04 * cos(t) ** 2
            return cx + r * (a + u*cos(angle) - v*sin(angle)), cy + r * (b + u*sin(angle) + v*cos(angle))
        shape([leaf(tau * i / 36) for i in range(36)], (63, 89, 38))
