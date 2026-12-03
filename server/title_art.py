"""Generate a reusable title in ink on a separate plane, then verify it on the photograph."""

import unicodedata
from pathlib import Path

from PIL import Image, ImageColor, ImageFilter, ImageOps

from . import haibao
from .gallery_layout import pixels
from .poster_faces import paired_lead, type_guidance


def prompt(parts, face, direction, lead=None):
    rows = []
    for index, (words, zone) in enumerate(parts, 1):
        axis = "从上往下单列竖排" if zone[5] == "column" else "从左到右排成一行"
        rows.append(f"第{index}个等高横带的中央，{axis}，精确写「{words.strip()}」。")
    return (
        f"为商业海报单独绘制中文标题字稿。正方形黑纸，纯白实心笔画。{haibao.TITLE_DRAWING}"
        "字形清楚，禁止画商品、色块、图标、边框或小字。"
        f"画布从上到下分成{len(parts)}个等高横带，各组居中，四边留黑，横带之间留足黑色间距。"
        + type_guidance(face, lead if len(parts) == 2 else None).split("。")[0]
        + "。构图意图仅指导笔形："
        + direction.rstrip("。")
        + "。仅排印："
        + "".join(rows)
    )


def normalize(value):
    return "".join(unicodedata.normalize("NFKC", value).split())


class TitleArt:
    def __init__(self, folder, plan):
        self.folder = Path(folder)
        self.plan = plan
        self.layer = None
        self.receipt = {}
        self.samples = []

    def paint(self, scene, parts, face, ink, *, repair=False):
        from . import model_poster

        direction = (
            self.plan.get("sourceReview", {}).get("surface", {}).get("relation")
            or (self.plan["posterRecipe"].get("surface") or {}).get("relation")
            or self.plan["posterRecipe"].get("layout", "")
        )
        instruction = prompt(parts, face, direction, paired_lead(self.plan, face))
        self.instruction = instruction
        draft = self.folder / "title-draft"
        model_poster.render_draft(
            draft,
            self.plan["artTitleModel"],
            instruction,
            None,
            {"width": 1024, "height": 1024, "dpi": 96},
        )
        with Image.open(draft / "model-poster.png") as im:
            sheet = im.convert("L")
        layer = Image.new("RGBA", scene.size)
        review_tiles = []
        readback = []
        for i, (words, zone) in enumerate(parts):
            band = sheet.crop(
                (
                    0,
                    i * sheet.height // len(parts),
                    sheet.width,
                    (i + 1) * sheet.height // len(parts),
                )
            )
            mask = band.point(
                lambda p: 0 if p < 42 else min(255, round((p - 42) * 255 / 195))
            )
            shape = mask.getbbox()
            if not shape:
                self.receipt = {
                    "status": "typeset",
                    "reason": "模型字稿存在空白，已用字体文件回排。",
                }
                return
            l, t, r, b = bounds = pixels(zone, scene.size)
            cap = round(zone[4] * min(scene.size) / 1080)
            limit = (
                (min(r - l, cap), b - t)
                if zone[5] == "column"
                else (r - l, min(b - t, cap))
            )
            mark = ImageOps.contain(mask.crop(shape), limit, Image.Resampling.LANCZOS)
            x = r - mark.width if zone[5] == "right" else l
            y = t + (b - t - mark.height) // 2
            actual_bounds = (x, y, x + mark.width, y + mark.height)
            color = ink(actual_bounds)
            if repair:
                # When a photographic gradient swallows thin strokes, keep the letterform
                # and give only its perimeter a contrasting outline at export resolution.
                from .reference_style import luminance

                radius = max(1, round(min(scene.size) / 540))
                framed = ImageOps.expand(mark, border=radius)
                outline = framed.filter(ImageFilter.MaxFilter(2 * radius + 1))
                rim = (
                    "#282119"
                    if luminance(ImageColor.getrgb(color)) > 0.4
                    else "#fff6e9"
                )
                edge = Image.new("RGBA", framed.size, rim)
                edge.putalpha(outline.point(lambda a: round(a * 0.85)))
                layer.alpha_composite(edge, (x - radius, y - radius))
            glyph = Image.new("RGBA", mark.size, color)
            glyph.putalpha(mark)
            layer.alpha_composite(glyph, (x, y))
            self.samples.append(
                (
                    actual_bounds,
                    mark,
                    min(mark.height, mark.width),
                    words,
                )
            )
            review_tiles.append((words, bounds))
        composite = scene.convert("RGBA")
        composite.alpha_composite(layer)
        for i, (words, bounds) in enumerate(review_tiles):
            tile = draft / f"readback-{i}.png"
            sample = composite.crop(bounds).convert("RGB")
            sample.thumbnail((450, 450), Image.Resampling.LANCZOS)
            # OCR detectors need page context around isolated, tightly fitted letterforms.
            page = Image.new("RGB", (600, 600), sample.getpixel((0, 0)))
            page.paste(sample, ((600 - sample.width) // 2, (600 - sample.height) // 2))
            page.save(tile)
            report = model_poster.review_words(tile, None, [words])
            read = "".join(report.get("readback", []))
            if report["status"] != "matched" or normalize(read) != normalize(words):
                self.receipt = {
                    "status": "typeset",
                    "reason": "成图标题未能完整读回，已用字体文件回排。",
                }
                return
            readback.append(read)
        self.layer = layer
        self.receipt = {
            "status": "matched",
            "reason": "已从合成图逐段读回定稿标题。",
            "model": self.plan["artTitleModel"]["model"],
            "readback": readback,
        }
        return layer
