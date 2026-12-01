"""Lay out hand-held print pieces once for the PDF and its two previews."""

import io
import re

from PIL import Image, ImageDraw, ImageOps

from .material_formats import PAPER_FORMATS
from .typography import Typesetter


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

    def text(
        words, left, top, width, height, size, color=ink, role="body", align="left"
    ):
        if not words:
            return
        types.editable_text = []
        box = tuple(n * scale for n in (left, top, left + width, top + height))
        types.draw(
            draw, words, box, size * scale, role, color, align=align, vertical="middle"
        )
        for runs in types.editable_text:
            for (px, baseline), run, font, fill in runs:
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
    rect(0, 0, mw, bl + min(sh * 0.035, 5), accent)
    long_form = kind in ("menu", "flyer", "insert_card")
    has_photo = asset_path and pf["imageResolutionOk"]
    has_qr = bool(qr_matrix) or qr_pil is not None
    side = min(sw * 0.26, sh * (0.36 if has_photo else 0.62)) if has_qr else 0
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
    if has_photo:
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

    label = PAPER_FORMATS[kind][0].split(" / ")[0]
    text(label, x, y, body_w, sh * 0.09, min(4.5, sh * 0.07), accent)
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
