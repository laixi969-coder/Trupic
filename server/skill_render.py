"""Local creative layouts with source-pixel geometry retained for export checks."""

import re

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps
from .product_feature import draw_feature, located_feature
from .poster_composition import pixel_box
from .posters import luminance
from . import reference_style


def brand_logo(asset, kit, *, assets_dir=None):
    root = asset.parent.parent if asset else assets_dir
    if root and isinstance(kit.get("logo"), str) and re.fullmatch(r"[\da-f]{32}", kit["logo"]):
        folder = root / kit["logo"]
        return next((path for path in (folder / "subject.png", folder / "original.png") if path.is_file()), None)
    return None


def render_product(plan, cp, asset, dims, ts, background=None):
    role = plan["bundleRole"]
    w, h = dims
    unit = min(dims)
    kit = plan.get("brandKit", {})
    color = kit.get("color") or "#315744"
    ink, paper = "#202c25", "#f4f1e9"
    brand_ink = color if (luminance(ImageColor.getrgb(paper)) + .05) / (luminance(ImageColor.getrgb(color)) + .05) >= 4.5 else ink
    style = reference_style.from_plan(plan)
    if style:
        palette = [s["hex"] for s in style["palette"]]
        paper = palette[0]
        ink = reference_style.readable_ink(ImageColor.getrgb(paper), palette)
        color = kit.get("color") or style["accent"] or ink
        brand_ink = reference_style.readable_ink(ImageColor.getrgb(paper), [color, ink])
    image = Image.new("RGB", dims, paper)
    with Image.open(asset) as source:
        photo = source.convert("RGBA")
    if background:
        with Image.open(background) as scene:
            image = ImageOps.fit(scene.convert("RGB"),dims)
        if role not in ("scene", "livebackground"):
            image = Image.blend(image, Image.new("RGB",dims,paper), .72)
    draw = ImageDraw.Draw(image)

    def rect(box, fill, radius=0):
        box = tuple(round(v * dims[i % 2]) for i, v in enumerate(box))
        if radius:
            draw.rounded_rectangle(box, radius=round(radius * unit), fill=fill)
        else:
            draw.rectangle(box, fill=fill)

    def text(value, box, size=0.04, fill=ink, face="sans", align="left"):
        ts.draw(
            draw,
            value,
            tuple(v * dims[i % 2] for i, v in enumerate(box)),
            unit * size,
            face,
            brand_ink if style and fill == color else fill,
            align,
        )

    def place(source, box, shadow=False, align="center"):
        # Fit the visible alpha bounds, not the transparent margins. Return the
        # transform of the entire original canvas so pixel auditing stays exact.
        alpha = source.getchannel("A")
        bounds = alpha.getbbox() or (0, 0, *source.size)
        l, t, r, b = bounds
        x0, y0, x1, y1 = (v * dims[i % 2] for i, v in enumerate(box))
        scale = min((x1 - x0) / (r - l), (y1 - y0) / (b - t))
        visible = source.crop(bounds)
        vw, vh = (
            max(1, round(visible.width * scale)),
            max(1, round(visible.height * scale)),
        )
        visible = visible.resize((vw, vh), Image.Resampling.LANCZOS)
        x = round(x0 if align == "left" else (x0 + x1 - vw) / 2)
        y = round((y0 + y1 - vh) / 2)
        if shadow and alpha.getextrema()[0] < 240:
            shade = Image.new("RGBA", dims)
            ImageDraw.Draw(shade).ellipse(
                (
                    x - vw * 0.06,
                    y + vh - vh * 0.025,
                    x + vw * 1.06,
                    y + vh + vh * 0.035,
                ),
                fill=(18, 36, 24, 45),
            )
            shade = shade.filter(ImageFilter.GaussianBlur(unit * 0.014))
            image.paste(shade, (0, 0), shade)
        image.paste(visible, (x, y), visible)
        sx, sy = vw / (r - l), vh / (b - t)
        return (
            x - l * sx,
            y - t * sy,
            x + (source.width - l) * sx,
            y + (source.height - t) * sy,
        )

    def brand():
        if path := brand_logo(asset, kit):
            with Image.open(path) as logo:
                place(logo.convert("RGBA"), (0.81, 0.035, 0.94, 0.105))
        text(
            kit.get("name") or plan.get("profile", {}).get("name") or "",
            (0.06, 0.035, 0.72, 0.09),
            0.025,
            brand_ink,
        )

    def facts(box, size=0.037):
        text(cp["body"], box, size)

    def show_detail(detail, box):
        region = detail["region"]
        mapping = draw_feature(image, photo, region, pixel_box(box, dims))
        ts.feature_proof = (mapping, region)

    if role == "longpage":
        # Work in screen coordinates so the real glyph positions and the source
        # transform remain valid for the final, single PNG and its export review.
        def screen(index, box):
            l, t, r, b = box
            return (l, (index + t) / 3, r, (index + b) / 3)

        confirmed = plan.get("productFacts") or []
        text(kit.get("name"), screen(0, (.07, .035, .90, .095)), .032, brand_ink)
        text(cp["title"], screen(0, (.07, .115, .93, .34)), .085, brand_ink, "serif")
        primary = place(photo, screen(0, (.08, .38, .92, .96)), shadow=True)
        rect(screen(1, (0, 0, 1, 1)), paper if style else "#ffffff")
        detail = located_feature(plan, asset)
        text(detail["label"] if detail else "商品介绍", screen(1, (.07, .08, .93, .20)), .065, brand_ink, "serif")
        description = cp.get("posterDeck") or cp.get("body") or ""
        text(description, screen(1, (.07, .23, .92, .46 if detail else .82)), .045)
        if detail:
            show_detail(detail, screen(1, (.07, .49, .93, .91)))
        rect(screen(2, (.07, .08, .93, .086)), color)
        text("选购信息", screen(2, (.07, .12, .93, .25)), .065, brand_ink, "serif")
        lines = list(dict.fromkeys([*confirmed, *(v for v in (cp.get("offer"), cp.get("terms")) if v)]))
        text("\n".join(lines), screen(2, (.07, .29, .93, .80)), .046)
        text(cp.get("cta"), screen(2, (.07, .84, .93, .94)), .035, brand_ink)
        return image, primary

    if role == "listing_info":
        brand()
        text(cp["title"], (.07, .12, .93, .28), .073, brand_ink, "serif")
        text("\n".join(plan.get("productFacts") or [cp["body"]]), (.07, .33, .49, .79), .047)
        text(" ".join(filter(None, (cp.get("offer"), cp.get("terms")))), (.07, .82, .93, .95), .033)
        return image, place(photo, (.54, .32, .93, .79), shadow=True)

    if role == "overlay":
        image = Image.new("RGBA", dims)
        draw = ImageDraw.Draw(image)
        rect((0.04, 0.72, 0.96, 0.96), color, 0.025)
        rgb = tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))
        light = sum(v for v in rgb) / 3 > 150
        label_ink = reference_style.readable_ink(rgb, palette) if style else ink if light else "white"
        text(cp["title"], (0.08, 0.74, 0.92, 0.81), 0.060, label_ink)
        text(cp["body"], (0.08, 0.82, 0.92, 0.94), 0.037, label_ink)
        return image, None

    if role in ("white", "listing_main", "front", "side", "back"):
        image.paste("white", (0, 0, w, h))
        return image, place(photo, (0.12, 0.10, 0.88, 0.90))

    if role in ("scene", "livebackground"):
        if background:
            return image, place(photo, (0.16, 0.12, 0.84, 0.88), shadow=True)
        # A local studio stage when no image provider is selected.
        top, floor = (237, 240, 225), (193, 207, 175)
        if style:
            top = ImageColor.getrgb(paper)
            floor = tuple(round(.8 * a + .2 * b) for a, b in zip(top, ImageColor.getrgb(color)))
        for y in range(h):
            shade = y / h
            draw.line(
                (0, y, w, y),
                fill=tuple(
                    round(a + (b - a) * shade)
                    for a, b in zip(top, floor)
                ),
            )
        rect((0, 0.78, 1, 1), floor if style else "#dce3cc")
        if role == "livebackground":
            box = place(photo, (0.64, 0.60, 0.93, 0.89), shadow=True)
            return image, box
        return image, place(photo, (0.16, 0.12, 0.84, 0.88), shadow=True)

    if role in ("box", "bag", "card"):
        if role == "card":
            rect((0.09, 0.30, 0.91, 0.74), "white", 0.015)
            rect((0.09, 0.72, 0.91, 0.74), color)
            box = place(photo, (0.28, 0.39, 0.72, 0.61))
        else:
            if role == "box":
                draw.polygon(
                    [
                        (w * 0.18, h * 0.30),
                        (w * 0.30, h * 0.20),
                        (w * 0.90, h * 0.20),
                        (w * 0.78, h * 0.30),
                    ],
                    fill="#ded9cc",
                )
                draw.polygon(
                    [
                        (w * 0.78, h * 0.30),
                        (w * 0.90, h * 0.20),
                        (w * 0.90, h * 0.74),
                        (w * 0.78, h * 0.84),
                    ],
                    fill="#c9c8b7",
                )
            else:
                draw.arc(
                    (w * 0.33, h * 0.13, w * 0.67, h * 0.43),
                    180,
                    360,
                    fill=color,
                    width=max(2, round(unit * 0.018)),
                )
            rect((0.18, 0.30, 0.78 if role == "box" else 0.82, 0.84), "#fffdf7")
            rect((0.18, 0.77, 0.78 if role == "box" else 0.82, 0.84), color)
            box = place(photo, (0.29, 0.43, 0.68, 0.63))
        return image, box

    if role == "guideline":
        if path := brand_logo(asset, kit):
            with Image.open(path) as logo:
                place(logo.convert("RGBA"), (.06, .06, .32, .16), align="left")
        text(cp["title"], (.06, .20, .49, .43), .065, brand_ink, "serif")
        box = place(photo, (.54, .19, .94, .45))
        rect((0.06, 0.49, 0.48, 0.65), color, 0.01)
        rect((0.51, 0.49, 0.94, 0.65), "#e3e6d9", 0.01)
        # The same brand data is visible, with swatches and a type specimen.
        text(cp["body"], (0.06, 0.69, 0.94, 0.88), 0.032)
        text(kit.get("name", "") + " / Aa 0123", (0.06, 0.90, 0.94, 0.96), 0.030)
        return image, box

    if role in ("brandcard", "brandbanner"):
        if path := brand_logo(asset, kit):
            with Image.open(path) as logo:
                place(logo.convert("RGBA"), (.06, .06, .32, .16), align="left")
        else:
            text(kit.get("name"), (.06, .06, .67, .16), .035, brand_ink)
        rect((.06, .91, .94, .92), color)
        if w > h:
            text(cp["title"], (.06, .23, .47, .53), .081, brand_ink, "serif")
            facts((.06, .57, .47, .85), .040)
            return image, place(photo, (.54, .15, .94, .85))
        text(cp["title"], (.06, .20, .94, .32), .067, brand_ink, "serif")
        box = place(photo, (.06, .37, .94, .72), align="left")
        facts((.06, .75, .94, .87), .039)
        return image, box

    if role in ("campaign", "promotion", "price", "banner") and cp.get("offer") and cp.get("terms"):
        from .photo_grid import grid_layout
        logo_path = brand_logo(asset, kit)
        area, entries = grid_layout(dims, ts, kit.get("name", ""), cp, "", "framed",
                                    "offer" if role == "price" else "title", body=cp["body"],
                                    logo=bool(logo_path), group_offer=True)
        for value, face, points, bounds in entries:
            if face == "logo":
                with Image.open(logo_path) as logo:
                    place(logo.convert("RGBA"), tuple(v / dims[i % 2] for i, v in enumerate(bounds)), align="left")
            else:
                ts.draw(draw, value, bounds, points, face, brand_ink if face != "body" else ink)
        ts.offer_group = (cp["offer"], cp["terms"])
        return image, place(photo, tuple(v / dims[i % 2] for i, v in enumerate(area)))

    brand()
    if w > h and role not in ("benefit", "detail"):
        # Banners have a separate horizontal composition and retain readable terms.
        text(cp["title"], (0.06, 0.16, 0.56, 0.40), 0.072, color, "serif")
        facts((0.06, 0.43, 0.54, 0.66), 0.036)
        text(cp.get("terms"), (0.06, 0.73, 0.55, 0.92), 0.027)
        return image, place(photo, (0.61, 0.17, 0.94, 0.90), shadow=True)

    if role in ("announcement", "livecover"):
        text(cp["title"], (0.06, 0.13, 0.94, 0.26), 0.075, color, "serif")
        facts((0.06, 0.29, 0.94, 0.44), 0.047)
        rect((0, 0.80, 1, 1), "#e0e5d2")
        return image, place(photo, (0.19, 0.48, 0.81, 0.91), shadow=True)

    if role in ("benefit", "detail"):
        text(cp["title"], (0.06, 0.13, 0.94, 0.27), 0.074, brand_ink, "serif")
        detail = located_feature(plan, asset)
        if detail:
            primary = place(photo, (.06, .34, .46, .85), shadow=True)
            text(detail["label"], (.52, .30, .94, .39), .034, brand_ink)
            show_detail(detail, (.52, .42, .94, .69))
            facts((.52, .72, .94, .94), .038)
            return image, primary
        clauses = [c.strip() for c in re.split(r"[；;·\n]", cp["body"]) if c.strip()]
        # Keep all supplied facts; use separate rows only for explicit separators.
        if 1 < len(clauses) <= 4:
            for i, line in enumerate(clauses):
                top = 0.35 + i * 0.14
                rect((0.06, top, 0.11, top + 0.005), color)
                text(line, (0.06, top + 0.02, 0.43, top + 0.115), 0.037)
        else:
            facts((0.06, 0.35, 0.43, 0.83), 0.038)
        return image, place(photo, (0.48, 0.34, 0.94, 0.90), shadow=True)

    if role in ("campaign", "promotion", "price"):
        title = (
            cp["title"].replace(" · ", " ·\n", 1) if role == "campaign" else cp["title"]
        )
        text(
            title,
            (0.06, 0.13, 0.94, 0.32),
            0.12 if role == "price" else 0.075,
            color,
            "numeric" if role == "price" else "serif",
        )
        facts((0.06, 0.36, 0.44, 0.73), 0.038)
        box = place(photo, (0.50, 0.35, 0.94, 0.80), shadow=True)
        rect((0.06, 0.86, 0.94, 0.862), "#bfc9b3")
        text(cp.get("terms"), (0.06, 0.88, 0.94, 0.96), 0.028)
        return image, box

    # Main image / social cover / closing page: complete product and copy.
    text(cp["title"], (0.06, 0.13, 0.94, 0.29), 0.082, color, "serif")
    area = (0.17, 0.33, 0.83, 0.79)
    if role == "closing":
        area = (0.29, 0.37, 0.71, 0.73)
    box = place(photo, area, shadow=True)
    rect((0.06, 0.84, 0.94, 0.842), "#bfc9b3")
    facts((0.06, 0.86, 0.94, 0.96), 0.033)
    return image, box
