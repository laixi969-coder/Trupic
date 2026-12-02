"""A reusable description of visible color and spacing, with no source content."""

import numpy as np
from PIL import Image, ImageColor, ImageOps

from .media import layout_features
from .posters import luminance


def color_palette(pixels):
    # Start with RGB bins so thin colored type survives even on an almost
    # neutral page. Median-cut alone can spend all its bins on grey shades.
    bins = (pixels.astype(int) // 32) @ [64, 8, 1]
    histogram = np.bincount(bins, minlength=512)
    occupied = histogram > 0
    counts = histogram[occupied]
    colors = np.column_stack([np.bincount(bins, weights=channel, minlength=512)[occupied] / counts
                              for channel in pixels.T])
    # Keep dominant colors and distinct small accents. Four near-identical
    # shades of paper should not crowd a red accent out of the palette.
    chosen = [int(counts.argmax())]
    chroma = np.ptp(colors, axis=1)
    colorful = chroma >= 48
    if chroma[chosen[0]] < 32 and counts[colorful].sum() >= len(pixels) * .005:
        chosen.append(int(np.argmax(np.where(colorful, counts * chroma, 0))))
    while len(chosen) < 4:
        distances = ((colors[:, None] - colors[chosen]) ** 2).sum(axis=2).min(axis=1)
        weights = np.where(distances >= 45 ** 2, distances * counts, 0)
        if not weights.any():
            break
        chosen.append(int(weights.argmax()))
    groups = ((colors[:, None] - colors[chosen]) ** 2).sum(axis=2).argmin(axis=1)
    totals = np.bincount(groups, weights=counts)
    shares = totals * 1000 / totals.sum()
    tenths = np.floor(shares).astype(int)
    for i in np.argsort(-(shares - tenths), kind="stable")[:1000 - tenths.sum()]:
        tenths[i] += 1
    palette = []
    for i in np.argsort(-totals, kind="stable"):
        if tenths[i]:
            members = groups == i
            rgb = np.average(colors[members], weights=counts[members], axis=0).round().astype(int)
            palette.append({"hex": "#%02X%02X%02X" % tuple(rgb), "percent": int(tenths[i]) / 10})
    return palette


def extract(source):
    with Image.open(source) as photo:
        # Apply phone orientation while the EXIF is available.
        photo.thumbnail((384, 384), Image.Resampling.NEAREST, reducing_gap=None)
        sample = ImageOps.exif_transpose(photo).convert("RGBA")
    alpha = sample.getchannel("A")
    peak = alpha.getextrema()[1]
    if 0 < peak <= 160:
        sample.putalpha(alpha.point(lambda value: round(value * 255 / peak)))
    rgba = np.asarray(sample)
    pixels = rgba[:, :, :3][rgba[:, :, 3] > 160]
    features = layout_features(sample)
    if not pixels.size or not features:
        raise ValueError("参考图缺少可辨认的色块，请换一张清晰的图片。")
    palette = color_palette(pixels)

    def chroma(swatch):
        rgb = ImageColor.getrgb(swatch["hex"])
        return max(rgb) - min(rgb)

    accent = max(palette[1:], key=chroma, default=None)
    return {
        "version": 1,
        "palette": palette,
        "accent": accent["hex"] if accent and chroma(accent) >= 32 else None,
        "brightness": features["brightness"], "tonalRange": features["tonalRange"],
        "calmArea": features["calmArea"], "quietX": features["quietX"], "quietY": features["quietY"],
    }


def from_plan(plan):
    return next((ref["styleProfile"] for ref in plan.get("references", [])
                 if ref.get("role") == "style" and ref.get("styleProfile")), None)


def direction(style):
    swatches = "、".join(f"{swatch['hex']} 约 {swatch['percent']:g}%" for swatch in style["palette"])
    sides = {"left": "左", "right": "右", "top": "上", "bottom": "下"}
    quiet = "、".join(sides[s] for s in (style["quietX"], style["quietY"]) if s)
    text = (f"参考图色板为 {swatches}。低纹理区约占 {style['calmArea']:.0%}，"
            f"亮度中位数 {style['brightness']:g}/255，第 10 至 90 百分位相差 {style['tonalRange']:g} 级。")
    if quiet:
        text += f"参考图的{quiet}侧较安静，可用作字区。"
    if style["accent"]:
        text += f"将 {style['accent']} 用于局部强调。"
    return text + "这些特征用于画面与排版，商品、商标和文字以本次商家素材为准。"


def readable_ink(rgb, candidates):
    """Use the first accessible ink, or the more legible of black and white."""
    light = luminance(rgb)
    for color in candidates:
        if color:
            other = luminance(ImageColor.getrgb(color))
            if (max(light, other) + .05) / (min(light, other) + .05) >= 4.5:
                return color
    return "#000000" if light > .179 else "#FFFFFF"
