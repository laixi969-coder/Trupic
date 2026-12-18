"""Evidence from the delivered raster, independent of the vision model's verdict."""

import re

import cv2
import numpy as np
from PIL import Image, ImageColor

from .poster_reflow import brand_background, price_first
from .shot_detail import normalized_box

# Screen proof heuristics. Allow gentle gradients and OCR box jitter across renders.
MAX_BACKGROUND_DELTA = 12
MIN_PRICE_RATIO = 1.2
MIN_RETAINED_HEIGHT = .85


def background_sample(path, color):
    # Sample flat cells along the perimeter. Do not let a small swatch or the center product
    # stand in for the background. Abstain when fewer than a third of edge cells are usable.
    with Image.open(path) as im:
        rgb = np.asarray(im.convert("RGB").resize((160, 160), Image.Resampling.BOX))
    tiles = rgb.reshape(16, 10, 16, 10, 3).transpose(0, 2, 1, 3, 4)
    edges = np.ones((16, 16), dtype=bool)
    edges[2:-2, 2:-2] = False
    cells = tiles[edges].reshape(-1, 100, 3)
    medians = np.median(cells, axis=1)
    flat = np.median(abs(cells - medians[:, None, :]).max(axis=2), axis=1) <= 6
    if flat.mean() < 1 / 3:
        return None
    sample = np.median(medians[flat], axis=0).round().astype(int)
    pair = np.float32([[sample, ImageColor.getrgb(color)]]) / 255
    actual, goal = cv2.cvtColor(pair, cv2.COLOR_RGB2LAB)[0]
    return dict(sample="#%02X%02X%02X" % tuple(sample), target=color,
                deltaE=round(float(np.linalg.norm(actual - goal)), 1))


def inspect_layout(path, plan, copy, report):
    result = {"issues": []}
    if color := brand_background(plan):
        bg = background_sample(path, color)
        if bg:
            result["background"] = bg
            if bg["deltaE"] > MAX_BACKGROUND_DELTA:
                result["issues"].append(f"背景取样 {bg['sample']} 偏离指定 {color}，只校准背景，保留主体原色与光影。")
    if not price_first(plan, copy):
        return result

    def height(region):
        return region.get("lineHeight", region["box"][3] - region["box"][1])

    def line(*words):
        wanted = {re.sub(r"\s", "", word) for word in words if word}
        matches = (r for r in report.get("regions", []) if re.sub(r"\s", "", r["text"]) in wanted)
        return max(matches, key=height, default=None)

    # Avoid guessing which number is the price in multi-buy offers or price ranges.
    amounts = re.findall(r"\d+(?:\.\d+)?", copy["offer"])
    if len(amounts) != 1:
        return result
    price = line(amounts[0], amounts[0] + "元", copy["offer"])
    title = line(copy.get("title"))
    terms = line(copy.get("terms"))
    if price and title and height(title) > 0:
        result["priceHeight"] = round(height(price), 4)
        result["priceToTitle"] = round(height(price) / height(title), 2)
        if result["priceToTitle"] < MIN_PRICE_RATIO:
            result["issues"].append("价格优先但金额字高接近或小于标题，只加强金额字级，条件紧邻，保留其他字组位置。")
    if price and terms:
        # Allow either a stacked label or a shared baseline. Flag only a clear intervening gap.
        price, terms = price["box"], terms["box"]
        gap = max(terms[0] - price[2], price[0] - terms[2], terms[1] - price[3], price[1] - terms[3], 0)
        if gap > .12:
            result["issues"].append("金额与适用条件相隔过远，只把条件移到金额旁边。")
    return result


def erase_duplicate(source, target, box):
    """Remove one isolated OCR line only when a quiet surrounding margin is available."""
    with Image.open(source) as im:
        image = im.convert("RGB")
    w, h = image.size
    x, y, r, b = [round(v * (w if i % 2 == 0 else h)) for i, v in enumerate(box)]
    pad = max(3, round((b-y)*.25))
    if min(x, y, w-r, h-b) < pad or b-y < 6 or (r-x)*(b-y) > .025*w*h:
        return False
    patch = np.asarray(image.crop((x-pad, y-pad, r+pad, b+pad)))
    mask = np.zeros(patch.shape[:2], np.uint8)
    mask[pad:-pad, pad:-pad] = 255
    rim = patch[mask == 0]
    if np.percentile(abs(rim - np.median(rim, axis=0)), 98) > 14:
        return False
    fixed = cv2.inpaint(patch, mask, min(pad, 5), cv2.INPAINT_NS)
    image.paste(Image.fromarray(fixed[pad:-pad, pad:-pad]), (x, y))
    image.save(target, dpi=im.info.get("dpi", (300, 300)))
    return True


def choose(attempts):
    """Require an actual improvement. New damage never counts as a successful repair."""
    def defects(report):
        return (report["status"] != "matched",
                (report.get("appearance") or {}).get("status") in ("repair", "unavailable"),
                len(report["layout"]["issues"]))

    if len(attempts) == 1:
        return 0, "仅首稿"
    first, second = attempts
    a, b = first["layout"], second["layout"]
    if a.get("priceToTitle", 0) >= MIN_PRICE_RATIO and (
        b.get("priceHeight", 0) < a["priceHeight"] * MIN_RETAINED_HEIGHT
        or b.get("priceToTitle", 0) < max(MIN_PRICE_RATIO, a["priceToTitle"] * MIN_RETAINED_HEIGHT)
    ):
        return 0, "返修未保住首稿的价格层级"
    if (a.get("background", {}).get("deltaE", float("inf")) <= MAX_BACKGROUND_DELTA
            < b.get("background", {}).get("deltaE", float("inf"))):
        return 0, "返修未保住首稿的品牌底色"
    old, new = defects(first), defects(second)
    if any(v > u for u, v in zip(old, new)):
        return 0, "返修出现新的复核问题"
    if new < old:
        return 1, "返修解决了原有问题，其他检查没有退步"
    return 0, "没有确认改善，保留首稿"


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def local_box(box, reason=""):
    if not normalized_box(box):
        return False
    # A defect can be local while its remedy moves the entire subject.
    if re.search(r"整体(?:缩|放|移|调)|重新(?:构图|取景)|平移|(?:商品|主体).{0,8}(?:缩小|移位|移动|裁切)", reason):
        return False
    x, y, r, b = box
    return .0001 <= (r-x)*(b-y) <= .25


def keep_outside(before, edited, target, box):
    with Image.open(before) as im, Image.open(edited) as change:
        base = im.convert("RGB")
        roi = tuple(round(v * base.size[i % 2]) for i, v in enumerate(box))
        patch = change.convert("RGB").resize(base.size, Image.Resampling.LANCZOS).crop(roi)
        base.paste(patch, roi)
        base.save(target, dpi=im.info.get("dpi", (300, 300)))
