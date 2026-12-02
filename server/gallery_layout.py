"""Set a gallery poster against its photographic edges with the approved words."""

import re
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw, ImageOps, ImageStat

from .campaign import poster_footer
from .posters import SCENES, extend_edges, screen_ink
from .reference_style import readable_ink


def pixels(zone, size):
    return tuple(round(percent * size[i % 2] / 100) for i, percent in enumerate(zone[:4]))


def mounted_layout(direction, wide):
    # Text stays entirely on paper when the incoming photograph is unknown.
    if wide or direction in ("letter", "left", "right"):
        right = wide or direction in ("letter", "right")
        left, end = (5, 45) if right else (56, 95)
        picture = (49, 5, 97, 95) if right else (3, 5, 51, 95)
        align = "left" if right else "right"
        return picture, {
            "title": [[left, 10, end, 25, 106, align], [left, 27, end, 53, 145, align]],
            "body": [left, 55, end, 70, 40, align],
            "closing": [left, 74, end, 92, 45, align],
        }
    if direction == "top":
        return (4, 4, 96, 56), {
            "title": [[5, 59, 75, 69, 100, "left"], [18, 69, 95, 81, 125, "right"]],
            "body": [5, 83, 47, 96, 37, "left"],
            "closing": [51, 83, 95, 96, 42, "right"],
        }
    return (4, 32, 96, 78), {
        "title": [[6, 5, 89, 15, 96, "left"], [12, 16, 94, 29, 136, "right"]],
        "body": [6, 81, 49, 95, 38, "left"],
        "closing": [52, 81, 94, 95, 43, "right"],
    }


def place_photo(scene, photo, bounds):
    l, t, r, b = pixels(bounds, scene.size)
    placed = ImageOps.contain(photo, (r - l, b - t), Image.Resampling.LANCZOS)
    x, y = (l + r - placed.width) // 2, (t + b - placed.height) // 2
    scene.paste(placed, (x, y), placed.getchannel("A") if placed.mode == "RGBA" else None)
    return (x, y, x + placed.width, y + placed.height)


def split_heading(title, zones):
    if len(zones) == 2:
        parts = re.fullmatch(r"(.{1,28}?[，。！？、：,!?]|[^\n]+\n)(.+)", title, re.DOTALL)
        if parts and all(part.strip() for part in parts.groups()):
            return list(zip(parts.groups(), zones))
    # Keep a new unpunctuated title together in a single reading area.
    return [(title, max(zones, key=lambda zone: (zone[2] - zone[0]) * (zone[3] - zone[1])))]


def compose(size, plan, copy, asset, background, types):
    recipe = plan["posterRecipe"]
    layout = recipe["typesetting"]
    face = plan.get("design", {}).get("titleFace") or recipe["titleFace"]
    position = recipe.get("typePosition")
    direction = position or layout["mount"]
    photo_path = asset or background or SCENES / (plan["scenePhoto"] + ".webp")
    with Image.open(photo_path) as source:
        photo = ImageOps.exif_transpose(source).convert("RGBA" if "A" in source.getbands() else "RGB")
    stock = not asset and not background and plan.get("scenePhoto") == "gallery/" + recipe["id"]
    # A gallery plate is framed for 3:4. A different product or aspect ratio gets a
    # separate photo region so that the attested original remains fully visible.
    portrait = 0.69 <= size[0] / size[1] <= 0.84
    unsuitable_column = any(
        zone[5] == "column" and not re.fullmatch(r"[\u3400-\u9fff，。！？、：]{1,17}", phrase)
        for phrase, zone in split_heading(copy["title"], layout["title"])
    )
    ample_copy = len(copy.get("body", "")) + len(copy.get("terms", "")) > 115 or len(copy["title"]) > 35
    mounted = bool(position) or not stock or not portrait or unsuitable_column or ample_copy
    box = None
    if not mounted and (frame := layout.get("photoFrame")):
        scene = Image.new("RGB", size, frame["paper"])
        l, t, r, b = pixels(frame["box"], size)
        inset = ImageOps.fit(
            photo.convert("RGB"), (r - l, b - t), Image.Resampling.LANCZOS, centering=frame["center"]
        )
        scene.paste(inset, (l, t))
    elif mounted:
        picture, adapted = mounted_layout(direction, size[0] > size[1] and not position)
        if direction == "letter" and size[0] <= size[1] and not ample_copy:
            picture = (43, 30, 99, 93)
        else:
            layout = adapted
        sample = photo.convert("RGB").resize((1, 1), Image.Resampling.BOX)
        paper = Image.blend(Image.new("RGB", (1, 1), "#faf5e9"), sample, 0.10).getpixel((0, 0))
        if direction == "letter":
            paper = photo.getpixel((0, 0)) if photo.mode == "RGB" else (255, 255, 255)
        scene = Image.new("RGB", size, paper)
        box = place_photo(scene, photo, picture)
    else:
        fitted = ImageOps.contain(photo.convert("RGB"), size, Image.Resampling.LANCZOS)
        x, y = (size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2
        scene = extend_edges(fitted, size, (x, y, x + fitted.width, y + fitted.height))
        if recipe["style"] in ("screenprint", "riso"):
            tones = (
                {"ink": "#20274b", "paper": "#ffe6c3", "accent": "#e48a53"}
                if recipe["style"] == "screenprint"
                else {"ink": "#2a4696", "paper": "#fbefdd", "accent": "#ed6341"}
            )
            scene = screen_ink(scene, tones)

    overlay = Image.new("RGBA", size)
    draw = ImageDraw.Draw(overlay)
    preference = recipe["titleInk"]

    def ink(bounds):
        sample = scene.crop(bounds).resize((16, 16), Image.Resampling.BOX)
        return readable_ink(ImageStat.Stat(sample).median, [preference, "#20221e", "#fff8ec"])

    def draw_text(value, zone, role):
        if not value:
            return
        x, y, r, b = pixels(zone, size)
        size_px = zone[4] * min(size) / 1080
        align = zone[5]
        if align == "column":
            # Latin words, model names and prices always keep their reading direction.
            if re.fullmatch(r"[\u3400-\u9fff，。！？、：]{1,17}", value):
                return types.draw_upright(draw, value, (x, y, r, b), size_px, role, ink)
            align = "left"
        types.draw(draw, value, (x, y, r, b), size_px, role, ink, align, "top")

    for phrase, zone in split_heading(copy["title"], layout["title"]):
        draw_text(phrase, zone, face)
    body = copy.get("body", "")
    name = plan.get("brandKit", {}).get("name") or plan.get("profile", {}).get("name", "")
    body_text = "\n".join(dict.fromkeys(filter(None, (name, body))))
    draw_text(body_text, layout["body"], "body")
    foot = poster_footer(copy, copy.get("offer"), copy.get("terms"))
    action = poster_footer(copy)
    if copy.get("offer") and action and foot != action and foot.endswith(" · " + action):
        deal = foot[: -(len(action) + 3)]
        x, y, r, b, size_pt, align = layout["closing"]
        split = y + (b - y) * 0.52
        draw_text(deal, [x, y, r, split, size_pt * 1.12, align], "numeric")
        draw_text(action, [x, split + 0.4, r, b, size_pt, align], "body")
    else:
        draw_text(foot, layout["closing"], "body")
    return scene, overlay, box


@lru_cache(maxsize=72)
def sample_preview(recipe_id, face):
    from .poster_recipes import RECIPES
    from .typography import Typesetter

    recipe = RECIPES[recipe_id]
    plan = {"posterRecipe": recipe, "scenePhoto": "gallery/" + recipe_id, "design": {"titleFace": face}}
    copy = {"title": recipe["sampleTitle"], "body": "", "cta": recipe["sampleClosing"]}
    asset = SCENES / "gallery" / (recipe_id + ".webp") if recipe["style"] == "ipscene" else None
    plate, overlay, _ = compose((540, 720), plan, copy, asset, None, Typesetter())
    plate.paste(overlay, mask=overlay.getchannel("A"))
    out = BytesIO()
    plate.save(out, format="WEBP", quality=89)
    return out.getvalue()
