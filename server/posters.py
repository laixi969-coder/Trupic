"""Typeset merchant copy directly over a full-bleed photographic or printed scene."""

import re
from pathlib import Path
import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps, ImageStat

from .design import DIRECTIONS, choose_style, visual_sector
from .media import PALETTES, picture
from .campaign import poster_footer, public_facts
from .poster_quality import best_p10_ink
from .typography import Typesetter
from .lettering import apply_lettering
from . import studio_optics

SCENES = Path(__file__).with_name("scenes")


def extend_edges(photo, size, box):
    """Continue the edge light into the margin while keeping the whole original photograph."""
    x, y, r, b = box
    image = photo.resize((r - x, b - y), Image.Resampling.LANCZOS)
    w, h = size
    # Build the extension at low resolution. Only the original photo needs full detail.
    proxy = image.resize((96, 96), Image.Resampling.BILINEAR)
    px, py, pr, pb = (
        round(n * 224 / (w if i % 2 == 0 else h)) for i, n in enumerate(box)
    )
    patch = proxy.resize((max(1, pr - px), max(1, pb - py)))
    arr = np.pad(
        np.asarray(patch), ((py, 224 - pb), (px, 224 - pr), (0, 0)), mode="edge"
    )
    stage = (
        Image.fromarray(arr)
        .filter(ImageFilter.GaussianBlur(2))
        .resize(size, Image.Resampling.BILINEAR)
    )
    stage.paste(image, (x, y))
    return stage


def order_slip(size, art):
    """Illustrate a crossed-off menu row without inventing any items, names or prices."""
    w, h = size
    side = min(w, h)
    ink, paper, accent = art["ink"], art["paper"], art["accent"]
    # The illustration lives between the headline and caption, or to the right on landscape.
    x, y = (.76 * w, .52 * h) if w > h else (.5 * w, .585 * h)
    scale = min(.55 * side, .41 * h, .36 * w if w > h else .55 * w)
    tile = Image.new("RGBA", (1080, 980))
    p = ImageDraw.Draw(tile)
    p.rounded_rectangle((205, 94, 812, 921), 18, fill=accent)
    p.rounded_rectangle((176, 63, 784, 893), 18, fill=paper)
    for i in range(10):
        p.ellipse((196 + i * 59, 34, 233 + i * 59, 91), fill=ink)
        p.ellipse((196 + i * 59, 872, 233 + i * 59, 922), fill=accent)
    # Two place settings above the list.
    for cx in (307, 447):
        p.chord((cx-52, 122, cx+52, 215), 0, 180, fill=ink)
        p.line((cx-23, 220, cx+23, 220), fill=ink, width=8)
        for dx in (-6, 6):
            p.line((cx+dx, 184, cx+dx+35, 127), fill=ink, width=7)
    p.line((232, 268, 722, 268), fill=ink, width=6)
    for row, length in enumerate((232, 175, 279, 206, 244)):
        top = 334 + row * 108
        p.rounded_rectangle((238, top, 273, top+35), 4, outline=ink, width=6)
        p.rounded_rectangle((311, top+9, 311+length, top+26), 8, fill=ink)
        p.rounded_rectangle((662, top+7, 722, top+28), 8, fill=ink)
    p.line((189, 598, 770, 542, 253, 570), fill=ink, width=30)
    p.line((189, 598, 770, 542, 253, 570), fill=accent, width=17)
    p.polygon([(748, 547), (772, 442), (881, 519)], fill=ink)
    p.polygon([(772, 442), (953, 198), (1060, 277), (881, 519)], fill=accent, outline=ink, width=8)
    tile = tile.rotate(9, resample=Image.Resampling.BICUBIC, expand=True)
    tile.thumbnail((round(scale * 1.16), round(scale * 1.16)), Image.Resampling.LANCZOS)
    sheet = Image.new("RGB", size, ink)
    sheet.paste(tile, (round(x-tile.width/2), round(y-tile.height/2)), tile)
    return sheet


def backdrop(
    plan, asset, size, style, variant, scene, background, art, graphic_type=None, photo_box=None
):
    w, h = size
    path = asset or background
    if not path:
        if plan.get("profile", {}).get("shopVisual") == "order_slip":
            return order_slip(size, art)
        return picture(
            plan, None, size, variant, scene, None, art["ink"], art["accent"]
        )
    with Image.open(path) as source:
        cutout = asset and "A" in source.getbands() and source.getextrema()[-1][0] < 240
        if cutout:
            area = (round(w * 0.49), round(h * 0.82)) if w > h else (w, round(h * 0.51))
            photo = picture(
                plan, asset, area, variant, scene, background, art["ink"], art["accent"]
            )
        else:
            photo = ImageOps.exif_transpose(source).convert("RGB")
    if cutout:
        x, y = (w - photo.width, round(h * 0.10)) if w > h else (0, round(h * 0.31))
        return extend_edges(photo, size, (x, y, x + photo.width, y + photo.height))
    if asset and photo_box:
        left, top, right, bottom = photo_box
        paper_rgb = ImageColor.getrgb(art["paper"])
        mounted = studio_optics.render_editorial_surface(
            size,
            paper_rgb,
            accent_rgb=ImageColor.getrgb(art["accent"]),
            seed_text=f"{plan.get('subject', '')}|{variant}|mount",
        )
        mounted = studio_optics.draw_photo_elevation_shadow(
            mounted,
            (left, top, right, bottom),
            dark_ground=luminance(paper_rgb) < 0.35,
        )
        mounted.paste(photo.resize((right - left, bottom - top), Image.Resampling.LANCZOS), (left, top))
        return mounted
    if not asset and background:
        scale = min(w / photo.width, h / photo.height)
        pw, ph = round(photo.width * scale), round(photo.height * scale)
        x, y = w - pw, h - ph
        return extend_edges(photo, size, (x, y, w, h))
    # Use a clean mount to retain the full frame and legible packaging.
    wide = w > h
    scale = min(w * (.49 if wide else .90) / photo.width,
                h * (.82 if wide else .505) / photo.height)
    pw, ph = max(1, round(photo.width * scale)), max(1, round(photo.height * scale))
    x = w - pw if wide else (w - pw) // 2
    y = (h - ph) // 2 if wide else round(.565 * h - ph / 2)
    paper_rgb = ImageColor.getrgb(art["paper"])
    paper = studio_optics.render_editorial_surface(
        size,
        paper_rgb,
        accent_rgb=ImageColor.getrgb(art["accent"]),
        seed_text=f"{plan.get('subject', '')}|{variant}|paper",
    )
    paper = studio_optics.draw_photo_elevation_shadow(
        paper,
        (x, y, x + pw, y + ph),
        dark_ground=luminance(paper_rgb) < 0.35,
    )
    paper.paste(photo.resize((pw, ph), Image.Resampling.LANCZOS), (x, y))
    return paper


def screen_ink(image, art):
    """Small repeating threshold matrix simulates separate screen-print ink densities."""
    levels = np.asarray(ImageOps.grayscale(image), dtype=np.uint16) * 4
    matrix = (
        np.array(
            [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]],
            dtype=np.uint16,
        )
        * 16
    )
    dots = np.tile(matrix, (image.height // 4 + 1, image.width // 4 + 1))[
        : image.height, : image.width
    ]
    values = np.uint8(np.minimum(levels // 255 + (levels % 255 > dots), 4) * 63)
    return ImageOps.colorize(
        Image.fromarray(values), art["ink"], art["paper"], mid=art["accent"]
    )


def luminance(rgb):
    channels = [v / 255 for v in rgb]
    linear = [
        v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels
    ]
    return sum(c * k for c, k in zip(linear, (0.2126, 0.7152, 0.0722)))


def poster(
    plan,
    copy,
    asset_path,
    size,
    variant=0,
    scene=0,
    dense=False,
    background=None,
    typesetter=None,
    photo_box=None,
):
    w, h = size
    wide = w > h
    unit = min(w, h) / 1080
    style = (plan.get("design") or choose_style(plan))["id"]
    key = visual_sector(plan)
    art = DIRECTIONS.get(key, DIRECTIONS["general"])
    if key == "general" and plan["subject"] in PALETTES:
        dark, paper, accent = PALETTES[plan["subject"]]
        art = {**art, "ink": dark, "paper": paper, "accent": accent}
    if style == "screenprint":
        art = {**art, "ink": "#202a30", "accent": "#e98a57", "paper": "#ffedc0"}
    ts = typesetter or Typesetter()
    img = backdrop(plan, asset_path, size, style, variant, scene, background, art, ts, photo_box)
    if plan.get("lettering", "auto") != "auto" or not asset_path:
        img = apply_lettering(
            img,
            plan,
            ts,
            art,
            style,
            margin=bool(asset_path or background),
        )
    if style == "screenprint" and not asset_path:
        img = screen_ink(img, art)
    paint = ImageDraw.Draw(img)
    recipe = plan.get("posterRecipe") or {}
    brand = plan["profile"].get("name") or ""
    subject = (
        plan.get("promptBrief", {}).get("reading", {}).get("product")
        or plan["profile"].get("product")
        or plan["subject"]
    )
    title = (copy["title"], plan["shot"], copy["cta"])[scene % 3]
    sentence_pair = re.fullmatch(r"(.{3,11}?[。？！])(.{3,11})", title)
    if not wide and sentence_pair:
        title = "\n".join(sentence_pair.groups())
    elif not wide and 6 <= len(title) <= 20 and len(title.split("，", 1)[0]) >= 3:
        if "，" in title:
            title = title.replace("，", "，\n", 1)
        else:
            title = re.sub(r"^(「[^」]{2,5}」)(?=.{4,}$)", r"\1\n", title)
    offer = copy.get("offer", "")
    lead = public_facts(plan.get("facts") or plan["profile"].get("facts", ""))
    headings = copy.get("writingSkill", {}).get("posterHeadings")
    if dense or headings:
        lead = copy["body"]
    elif not lead and not offer:
        sentences = copy["body"].split("。")
        if (
            len(sentences) > 1
            and sentences[0].strip() in (subject, brand)
            and sentences[1].strip()
        ):
            sentences = sentences[1:]
        lead = sentences[0].strip()
        if lead:
            lead += "。"
    terms = copy.get("terms", "")
    if not headings and terms and terms not in lead:
        lead = "。".join(filter(None, (lead.rstrip("。"), terms.rstrip("。")))) + "。"
    if lead.strip("。") == offer:
        lead = ""
    cta = copy["cta"] if scene != 2 else brand
    if headings:
        cta = poster_footer(copy, terms)

    def rect(box):
        return tuple(round(v * (w if i % 2 == 0 else h)) for i, v in enumerate(box))

    def foreground(box, accent=False, title_ink=None):
        patch = img.crop(box)
        if title_ink:
            return best_p10_ink(patch, [title_ink, art["ink"], art["paper"], "#000000", "#FFFFFF"])
        candidates = (
            [art["accent"], art["paper"], art["ink"]]
            if accent
            else [art["paper"], art["ink"]]
        )
        return best_p10_ink(patch, candidates)

    def text(
        value, box, fs, role="body", align="left", vertical="middle", accent=False
    ):
        if asset_path and wide and box[1] >= 0.09:
            box = (box[0], box[1], min(box[2], 0.50), box[3])
        is_title = bool(recipe) and value == title
        ts.draw(
            paint,
            value,
            rect(box),
            fs * unit,
            recipe.get("titleFace", role) if is_title else role,
            lambda bounds: foreground(bounds, accent, recipe.get("titleInk") if is_title else None),
            align,
            vertical,
        )

    text(brand, (0.05, 0.033, 0.64, 0.078), 35, "display")
    if subject and subject != brand and subject not in title and not recipe:
        text(subject, (0.68, 0.035, 0.95, 0.076), 22, align="right")
    if dense and not asset_path:
        # The merchant requested a text-led first version. Keep every transaction condition.
        paint.rectangle(rect((0.025, 0.092, 0.975, 0.977)), fill=art["paper"])
        text(title, (0.055, 0.11, 0.945, 0.41), 185, "display")
        body = lead if not offer or offer in lead else offer + "。" + lead
        text(body, (0.055, 0.43, 0.945, 0.81), 96)
        text(cta, (0.055, 0.83, 0.945, 0.95), 68, "display", accent=True)
        return img
    custom_photo = bool(asset_path) or not background
    if custom_photo and not wide and offer:
        # All text above the complete source photograph. The footer carries conditions.
        headline_first = style != "swiss"
        upper, lower = (title, offer) if headline_first else (offer, title)
        text(
            upper,
            (0.05, 0.092, 0.94, 0.227),
            163,
            ("serif" if style == "editorial" else "display")
            if headline_first
            else "numeric",
            vertical="bottom",
        )
        text(
            lower,
            (0.052, 0.232, 0.94, 0.302),
            76,
            "numeric" if headline_first else "display",
            vertical="top",
        )
    elif style == "editorial":
        # Short Chinese titles form a vertical spine; Latin words keep their reading direction.
        vertical_title = (
            not wide
            and not custom_photo
            and key != "beauty"
            and bool(re.fullmatch(r"[\u3400-\u9fff]{2,6}", title))
        )
        if vertical_title:
            text(
                "\n".join(title),
                (0.054, 0.11, 0.255, 0.67),
                148,
                "serif",
                vertical="top",
            )
            text(offer, (0.30, 0.14, 0.93, 0.22), 61, "numeric")
        else:
            text(
                title,
                (0.05, 0.12, 0.60 if wide else 0.95, 0.58 if wide else 0.31),
                158,
                "serif",
                vertical="top",
            )
            text(
                offer,
                (
                    0.052,
                    0.615 if wide else 0.32,
                    0.49 if wide else 0.7,
                    0.72 if wide else 0.395,
                ),
                56,
                "numeric",
            )
    elif style == "swiss" and offer:
        single = re.fullmatch(
            r"([^，/／]+?)\s*[/／]\s*(杯|份|位|人|件|套|瓶|单)", offer
        )
        price, measure = single.groups() if single else (offer, "")
        text(
            price,
            (0.043, 0.112, 0.49 if wide else 0.84, 0.45 if wide else 0.287),
            235,
            "numeric",
            vertical="bottom",
            accent=True,
        )
        caption = " · ".join(filter(None, ("每" + measure if measure else "", terms)))
        text(
            caption,
            (
                0.05,
                0.455 if wide else 0.29,
                0.48 if wide else 0.82,
                0.53 if wide else 0.343,
            ),
            35,
        )
        if headings:
            cta = copy["cta"]
        if terms:
            lead = lead.replace(terms.rstrip("。"), "").strip(" ，。")
        text(
            title,
            (
                0.049,
                0.54 if wide else 0.355,
                0.51 if wide else (0.95 if custom_photo else 0.58),
                0.72 if wide else (0.45 if custom_photo else 0.485),
            ),
            88,
            "display",
            vertical="top",
        )
    elif style == "swiss":
        text(
            title,
            (0.047, 0.11, 0.54 if wide else 0.95, 0.59 if wide else 0.305),
            188,
            "display",
            vertical="top",
        )
    elif style == "screenprint":
        text(
            title,
            (0.043, 0.10, 0.57 if wide else 0.96, 0.56 if wide else 0.30),
            183,
            "display",
            vertical="bottom",
            accent=True,
        )
        text(
            offer,
            (
                0.048,
                0.60 if wide else 0.313,
                0.48 if wide else 0.73,
                0.74 if wide else 0.397,
            ),
            80,
            "numeric",
        )
    elif not wide and not custom_photo and key in {"auto", "clean", "commerce"}:
        if key == "commerce":
            if re.fullmatch(
                r"[\u3400-\u9fff]{4}|[\u3400-\u9fff]{6}|[\u3400-\u9fff]{8}", title
            ):
                split = len(title) // 2
                title = title[:split] + "\n" + title[split:]
            text(title, (0.047, 0.118, 0.60, 0.472), 164, "display", vertical="top")
            text(offer, (0.051, 0.49, 0.55, 0.59), 71, "numeric")
        elif key == "auto":
            text(
                title,
                (0.045, 0.145, 0.955, 0.349),
                227,
                "display",
                align="center",
                vertical="bottom",
            )
            text(offer, (0.055, 0.365, 0.94, 0.423), 64, "numeric", align="center")
        else:
            text(title, (0.11, 0.099, 0.89, 0.269), 174, "display", align="center")
            text(offer, (0.13, 0.279, 0.87, 0.355), 72, "numeric", align="center")
    else:
        text(
            title,
            (0.045, 0.106, 0.55 if wide else 0.95, 0.54 if wide else 0.293),
            164,
            art["type"],
            vertical="bottom",
        )
        text(
            offer,
            (
                0.05,
                0.57 if wide else 0.313,
                0.46 if wide else 0.73,
                0.72 if wide else 0.399,
            ),
            82,
            "numeric",
            accent=True,
        )
    # A stage and its photographic edge extension provide clean local areas for the supporting copy.
    text(
        lead,
        (
            0.052,
            0.766 if wide else 0.829,
            0.50 if wide else 0.76,
            0.856 if wide else 0.902,
        ),
        40 if headings else 29,
        vertical="bottom",
    )
    text(
        cta,
        (0.052, 0.87 if wide else 0.916, 0.60 if wide else 0.76, 0.96),
        42 if recipe or not headings else 30,
        "body" if headings else "display",
    )
    if not recipe and not asset_path and background:
        text("创意场景示意", (0.758, 0.93, 0.953, 0.969), 18, "body", align="right")
    return img
