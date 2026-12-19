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
MIN_TEXT_CONTRAST = 2.5
MIN_LOCAL_CONTRAST = 2.2
SAFE_CONTRAST_BASELINE = 3.0

_LINEAR_LUT = np.array(
    [i / 255 / 12.92 if i / 255 <= 0.04045 else ((i / 255 + 0.055) / 1.055) ** 2.4 for i in range(256)],
    dtype=np.float64,
)


def luminance(rgb):
    return float(
        0.2126 * _LINEAR_LUT[int(rgb[0])]
        + 0.7152 * _LINEAR_LUT[int(rgb[1])]
        + 0.0722 * _LINEAR_LUT[int(rgb[2])]
    )


def _luminance_array(rgb_arr):
    return (
        0.2126 * _LINEAR_LUT[rgb_arr[..., 0]]
        + 0.7152 * _LINEAR_LUT[rgb_arr[..., 1]]
        + 0.0722 * _LINEAR_LUT[rgb_arr[..., 2]]
    )


def contrast_ratio(a, b):
    hi, lo = (a, b) if a >= b else (b, a)
    return (hi + 0.05) / (lo + 0.05)


def p10_contrast(patch, color):
    """Low-10th-percentile WCAG contrast of `color` over sampled pixels in `patch`."""
    rgb_img = patch.convert("RGB")
    w, h = rgb_img.size
    if w < 1 or h < 1:
        return 0.0
    if max(w, h) > 40:
        scale = 40 / max(w, h)
        rgb_img = rgb_img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.NEAREST)
    arr = np.asarray(rgb_img, dtype=np.uint8)
    lums = _luminance_array(arr).ravel()
    fg = luminance(ImageColor.getrgb(color) if isinstance(color, str) else color)
    hi = np.maximum(lums, fg)
    lo = np.minimum(lums, fg)
    ratios = (hi + 0.05) / (lo + 0.05)
    return float(np.percentile(ratios, 10))


def best_p10_ink(patch, candidates, threshold=4.5):
    """Pick the first candidate with P10 contrast >= threshold, else the highest P10 contrast."""
    clean = list(dict.fromkeys(c for c in candidates if c))
    if not clean:
        return "#000000"
    if patch.width < 1 or patch.height < 1:
        return clean[0]
    scored = [(p10_contrast(patch, color), color) for color in clean]
    for score, color in scored:
        if score >= threshold:
            return color
    return max(scored, key=lambda item: item[0])[1]


def _channel_span(crop):
    return float((np.percentile(crop, 98, axis=(0, 1)) - np.percentile(crop, 2, axis=(0, 1))).max())


def inspect_text_contrast(path, copy, report):
    """Check key OCR text regions for isoluminant failure or local highlight washout."""
    regions = report.get("regions") or []
    if not regions or not copy:
        return None, []

    def norm(value):
        return re.sub(r"\s+", "", value or "")

    targets = []
    if title := norm(copy.get("title")):
        targets.append(("主标题", {title}))
    if offer := norm(copy.get("offer")):
        offer_set = {offer}
        amounts = re.findall(r"\d+(?:\.\d+)?", offer)
        if len(amounts) == 1:
            amt = amounts[0]
            offer_set.update({amt, amt + "元", "¥" + amt, "￥" + amt})
        targets.append(("价格", offer_set))
    if terms := norm(copy.get("terms")):
        targets.append(("适用条件", {terms}))
    if not targets:
        return None, []

    matched = []
    for label, wanted in targets:
        hit = max(
            (r for r in regions if norm(r.get("text")) in wanted and normalized_box(r.get("box"))),
            key=lambda r: (r["box"][2] - r["box"][0]) * (r["box"][3] - r["box"][1]),
            default=None,
        )
        if hit:
            matched.append((label, hit["box"]))
    if not matched:
        return None, []

    with Image.open(path) as im:
        arr = np.asarray(im.convert("RGB"), dtype=np.uint8)
    h, w = arr.shape[:2]
    issues = []
    worst = None
    for label, box in matched:
        x0 = max(0, min(w, round(box[0] * w)))
        y0 = max(0, min(h, round(box[1] * h)))
        x1 = max(0, min(w, round(box[2] * w)))
        y1 = max(0, min(h, round(box[3] * h)))
        cw, ch = x1 - x0, y1 - y0
        if cw < 12 or ch < 12:
            continue
        crop = arr[y0:y1, x0:x1]
        if _channel_span(crop) < 12.0:
            # Uniform flat patch (e.g. mocked blank canvas or empty OCR box): no visible strokes to score.
            continue
        lum = _luminance_array(crop)
        full_ratio = contrast_ratio(float(np.percentile(lum, 3)), float(np.percentile(lum, 97)))
        region_ratio = full_ratio
        if full_ratio < MIN_TEXT_CONTRAST:
            issues.append(
                f"{label}在灰度下明暗对比不足（约 {full_ratio:.1f}:1，存在等明度或灰糊风险），"
                "拉大字色与底面明暗差或增加干净承字底，保留原文与位置关系。"
            )
        elif cw >= ch * 2.5:
            seg_w = max(12, min(cw // 3, int(ch * 1.5)))
            end_ratios = []
            for seg in (crop[:, :seg_w], crop[:, cw - seg_w:]):
                if _channel_span(seg) >= 12.0:
                    seg_lum = _luminance_array(seg)
                    end_ratios.append(contrast_ratio(float(np.percentile(seg_lum, 3)), float(np.percentile(seg_lum, 97))))
            if end_ratios:
                local_min = min(end_ratios)
                region_ratio = min(region_ratio, local_min)
                if local_min < MIN_LOCAL_CONTRAST:
                    issues.append(
                        f"{label}局部笔画落入背景亮暗杂纹导致对比不足（约 {local_min:.1f}:1），"
                        "移至连续干净字区或调整局部字底明暗，保留原文不变。"
                    )
        if worst is None or region_ratio < worst[0]:
            worst = (region_ratio, label)
    summary = {"minRatio": round(worst[0], 2), "label": worst[1]} if worst else None
    return summary, issues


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
    contrast_summary, contrast_issues = inspect_text_contrast(path, copy, report)
    if contrast_summary:
        result["contrast"] = contrast_summary
    result["issues"].extend(contrast_issues)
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
    price = line(amounts[0], amounts[0] + "元", "¥" + amounts[0], "￥" + amounts[0], copy["offer"])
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
    first, second = attempts[0], attempts[-1]
    a, b = first["layout"], second["layout"]
    if a.get("priceToTitle", 0) >= MIN_PRICE_RATIO and (
        b.get("priceHeight", 0) < a["priceHeight"] * MIN_RETAINED_HEIGHT
        or b.get("priceToTitle", 0) < max(MIN_PRICE_RATIO, a["priceToTitle"] * MIN_RETAINED_HEIGHT)
    ):
        return 0, "返修未保住首稿的价格层级"
    if (a.get("background", {}).get("deltaE", float("inf")) <= MAX_BACKGROUND_DELTA
            < b.get("background", {}).get("deltaE", float("inf"))):
        return 0, "返修未保住首稿的品牌底色"
    if (a.get("contrast", {}).get("minRatio", 0) >= SAFE_CONTRAST_BASELINE
            and b.get("contrast", {}).get("minRatio", SAFE_CONTRAST_BASELINE) < MIN_TEXT_CONTRAST):
        return 0, "返修降低了首稿的文字明暗对比度"
    old, new = defects(first), defects(second)
    if any(v > u for u, v in zip(old, new)):
        return 0, "返修出现新的复核问题"
    if new < old:
        return len(attempts) - 1, "返修解决了原有问题，其他检查没有退步"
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
