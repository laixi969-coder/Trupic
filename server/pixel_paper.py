"""Printable pixel-paper collage using original pixel motifs and the source photo."""

import re

from PIL import Image, ImageDraw

from .gallery_layout import mounted_layout, pixels, place_photo
from .reference_style import from_plan

# A tiny indexed drawing leaves the steps crisp at print and thumbnail sizes.
MOTIFS = (
    (r"饮|奶|茶|咖啡|果汁", (
        "     oo     ", "    oo      ", "  oooooooo  ", "  oooooooo  ",
        "   o++++o   ", "   o++++o   ", "   o+oo+o   ", "   o++++o   ",
        "    o++o    ", "    oooo    ")),
    (r"火锅|小吃|餐|美食", (
        "    +   +   ", "   +   +    ", "    +   +   ", "            ",
        " oooooooooo ", "  o++++++o  ", "  o++oo++o  ", "   o++++o   ",
        "    oooo    ", "   oooooo   ")),
    (r"鞋|穿搭|工装", (
        "            ", "   oo       ", "  o++o o    ", "  o++oo+o   ",
        "  o+++o++o  ", "  o+++++++o ", "  o++++++++o", "  oooooooooo")),
)
TICKET = ("  ooooooooo ", " oo+++++++oo", " o+++o+o+++o", "  o++o+o++o ",
          "  o++o+o++o ", " o+++o+o+++o", " oo+++++++oo", "  ooooooooo ")


def compose(size, plan, photo, position):
    text = plan.get("original", "") + (plan.get("subject") or "")
    pattern = next((rows for terms, rows in MOTIFS if re.search(terms, text)), TICKET)
    style = from_plan(plan) or {}
    accent = (plan.get("brandKit") or {}).get("color") or style.get("accent") or "#ee6954"
    sticker = Image.new("RGBA", (max(map(len, pattern)), len(pattern)))
    pen = ImageDraw.Draw(sticker)
    for y, row in enumerate(pattern):
        for x, mark in enumerate(row):
            if mark != " ":
                pen.point((x, y), fill="#26333a" if mark == "o" else accent)
    scene = Image.new("RGB", size, "#fffefa")
    step = max(8, min(size) // 50)
    tile = Image.new("RGB", (step, step), scene.getpixel((0, 0)))
    radius = max(1, step // 12)
    ImageDraw.Draw(tile).ellipse((1, 1, 1 + radius, 1 + radius), fill="#d9deda")
    for x in range(0, size[0], step):
        for y in range(0, size[1], step):
            scene.paste(tile, (x, y))
    picture, zones = mounted_layout(position or ("right" if size[0] >= size[1] else "bottom"), False)
    left, top, right, bottom = pixels(picture, size)
    unit = max(1, min(size) // 105) if photo else max(1, min((right-left)//18, (bottom-top)//15))
    icon = sticker.resize((sticker.width * unit, sticker.height * unit), Image.Resampling.NEAREST)
    box = None
    if photo:
        # Keep a strip of dotted paper free for the sticker, outside the photo and type.
        inset = (icon.height + unit) * 100 / size[1]
        bounds = (*picture[:3], picture[3] - inset)
        box = place_photo(scene, photo, bounds)
        # A stepped paper seam joins the sticker to the lower photo edge.
        edge = max(1, unit // 2)
        draw = ImageDraw.Draw(scene)
        bx, by = box[2], box[3] + edge
        draw.line([(bx - 9*unit, by), (bx - 4*unit, by), (bx - 4*unit, by + edge),
                   (bx - unit, by + edge), (bx - unit, by + 2*edge), (bx, by + 2*edge)],
                  fill=accent, width=edge)
        x, y = bx - icon.width, by + 3*edge
    else:
        x, y = (left + right - icon.width)//2, (top + bottom - icon.height)//2
    scene.paste(icon, (x, y), icon)
    return scene, zones, box
