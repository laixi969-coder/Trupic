"""Commercial adaptations of editorial print, portrait lighting and three-shot direction."""

import re

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from .design import visual_requests

DIRECTIONS = {
    "pixel-paper": "以白色浅点阵纸为底，保留主体的真实材质与原色。在留白处放一枚与商品或活动有关的阶梯边像素贴纸，标题和署名各有独立读区。",
    "zine": "以暖纸、单一物件、取自实物的一块强调色编排。让短标题贴在照片一条边上，保留呼吸空间，行动句在手机尺寸也清晰。",
    "duotone": "从原物提炼轮廓、材质和局部节奏。用纸色与一种墨色编排各格，另留一张原色实物作辨识依据。每格改变观察内容。",
    "portrait": "保留原照中的人、手势、衣服、店内陈设与正在做的事。根据已有窗光轻提暗部，让人物从背景分开，保留真实肤色、发丝和招牌。",
}


def requested(brief):
    text = visual_requests(brief)
    for key, pattern in (
        ("pixel-paper", r"像素(?:纸艺|纸张|纸感)?拼贴|pixel[- ]paper"),
        ("zine", r"极简小志|小志(?:风|海报|排版)|\bzine\b"),
        ("duotone", r"解构双色|双色解构|双色(?:四格|版画)"),
        ("portrait", r"人像氛围|氛围人像|门店人像|人像氛围升级|生命感人像"),
    ):
        if re.search(pattern, text, re.IGNORECASE):
            return key


def prepare(plan, asset):
    mode = requested(plan["original"])
    if not mode:
        return
    plan["posterStudy"] = mode
    if (asset or mode == "pixel-paper") and not plan.get("posterRecipe"):
        from .poster_recipes import RECIPES

        source = RECIPES["style-editorial"]
        plan["posterRecipe"] = {
            k: source[k]
            for k in ("id", "titleFace", "titleInk", "typesetting", "style")
        }
        names = {"pixel-paper": "像素拼贴", "zine": "极简小志", "duotone": "双色解构", "portrait": "门店人像"}
        plan["posterRecipe"].update(
            name=names[mode], prompt=DIRECTIONS[mode], layout=DIRECTIONS[mode]
        )


def portrait_light(image):
    # Lift existing shadows without modifying facial geometry, highlights or skin texture.
    alpha = image.getchannel("A") if "A" in image.getbands() else None
    rgb = image.convert("RGB")
    light = ImageOps.grayscale(rgb)
    shadow = light.point(lambda y: round(110 * (1 - y / 255) ** 2))
    result = Image.composite(ImageEnhance.Brightness(rgb).enhance(1.18), rgb, shadow)
    if alpha is not None:
        result.putalpha(alpha)
    return result


def print_layout(mode, photo, size, surface, brand_color):
    from .gallery_layout import place_photo

    paper = "#f5f0e5"
    scene = Image.new("RGB", size, paper)
    if mode == "zine":
        box = place_photo(scene, photo, (35, 10, 87, 55))
        # The accent continues a color present in the photograph.
        thumb = photo.convert("RGB").resize((12, 12), Image.Resampling.BOX)
        colors = (
            thumb.getpixel((x, y))
            for y in range(thumb.height)
            for x in range(thumb.width)
        )
        accent = brand_color or max(colors, key=lambda c: max(c) - min(c))
        edge = max(2, min(size) // 62)
        ImageDraw.Draw(scene).rectangle(
            (box[0] - edge, box[1], box[0] - 1, box[3] - 1), fill=accent
        )
        title = [[7, 56, 68, 68, 99, "left"], [15, 68, 93, 81, 118, "right"]]
    else:
        # Retain the hero in original color. Three other square cells derive their
        # contour, texture and negative space from different parts of that same photo.
        w, h = size
        side = min(int(w * 0.39), int(h * 0.29))
        gap = max(2, round(min(size) * 0.012))
        left, top = (w - 2 * side - gap) // 2, round(h * 0.045)
        ink = brand_color or "#294f55"
        rgb = photo.convert("RGB")
        points = (
            (surface or {}).get("first", [0.35, 0.35]),
            (surface or {}).get("second", [0.65, 0.65]),
        )
        box = place_photo(
            scene,
            photo,
            (
                100 * left / w,
                100 * top / h,
                100 * (left + side) / w,
                100 * (top + side) / h,
            ),
        )
        for i, (x, y) in enumerate((*points, (0.5, 0.5))):
            edge = max(
                1,
                round(min(photo.size) * (0.32 if i == 0 else 0.55 if i == 1 else 0.86)),
            )
            l = max(0, min(rgb.width - edge, round(x * rgb.width - edge / 2)))
            t = max(0, min(rgb.height - edge, round(y * rgb.height - edge / 2)))
            crop = ImageOps.grayscale(rgb.crop((l, t, l + edge, t + edge))).resize(
                (side, side), Image.Resampling.LANCZOS
            )
            tone = ImageOps.autocontrast(
                crop.filter(ImageFilter.GaussianBlur(max(1, side / 95)))
            )
            mask = tone.point(lambda v: 255 if v > 134 else 0)
            tile = ImageOps.colorize(
                ImageOps.invert(mask) if i == 2 else mask, ink, paper
            )
            col, row = (i + 1) % 2, (i + 1) // 2
            scene.paste(tile, (left + col * (side + gap), top + row * (side + gap)))
        title = [[6, 65, 69, 74, 87, "left"], [22, 74, 95, 84, 103, "right"]]
    return (
        scene,
        {
            "title": title,
            "body": [6, 85, 46, 97, 37, "left"],
            "closing": [49, 85, 94, 97, 40, "right"],
        },
        box,
    )
