"""Reverse-engineer a reference poster image into a declarative PosterTemplateJSON v1 spec."""
import copy

import numpy as np
from PIL import Image, ImageColor, ImageOps

from . import portrait_templates, reference_style


def _chroma(hex_color):
    r, g, b = ImageColor.getrgb(hex_color)
    return max(r, g, b) - min(r, g, b)


def _luma(hex_color):
    r, g, b = ImageColor.getrgb(hex_color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _border_chroma(source):
    with Image.open(source) as raw:
        im = ImageOps.exif_transpose(raw).convert("RGB")
        im.thumbnail((180, 240), Image.Resampling.BILINEAR)
        arr = np.asarray(im, dtype=np.int16)
    h, w, _ = arr.shape
    band = max(2, min(h, w) // 24)
    edges = np.concatenate([
        arr[:band, :, :].reshape(-1, 3),
        arr[-band:, :, :].reshape(-1, 3),
        arr[:, :band, :].reshape(-1, 3),
        arr[:, -band:, :].reshape(-1, 3),
    ], axis=0)
    chroma = edges.max(axis=1) - edges.min(axis=1)
    return float(chroma.mean())


def _pick_archetype(profile, border_sat):
    palette = profile["palette"]
    dominant = palette[0]["hex"]
    dom_luma = _luma(dominant)
    dom_chroma = _chroma(dominant)
    accent = profile.get("accent")

    if border_sat >= 75 and accent:
        return "neon-exhibit", "荧光边框展讯流派"
    if dom_luma < 115 or (dom_chroma >= 90 and palette[0]["percent"] >= 35):
        return "duotone-story", "双色调撞色人物志"
    if accent and _chroma(accent) >= 110 and profile["calmArea"] >= 0.42:
        if profile.get("quietY") == "top":
            return "editorial-frame", "潮牌撞色上新卡"
        return "duck-release", "解构粗黑贴纸报"
    if dom_luma >= 205 and profile["calmArea"] >= 0.35:
        return "swiss-spec", "瑞士极简工业刊"
    return "editorial-frame", "潮牌撞色上新卡"


def reverse_poster(source):
    """Extract color, contrast and layout cues from a reference poster and return a runnable JSON spec."""
    profile = reference_style.extract(source)
    border_sat = _border_chroma(source)
    base_id, style_name = _pick_archetype(profile, border_sat)

    base = copy.deepcopy(portrait_templates.CATALOG[base_id])
    palette_hexes = [s["hex"] for s in profile["palette"]]
    dominant = palette_hexes[0]
    accent = profile.get("accent") or (palette_hexes[1] if len(palette_hexes) > 1 else base["tokens"].get("accent", "#111113"))

    tokens = dict(base.get("tokens") or {})
    if base_id == "duotone-story":
        dark_hex = min(palette_hexes, key=_luma)
        if _luma(dark_hex) > 140:
            dark_hex = accent
        tokens["duotone_dark"] = dark_hex
        tokens["accent"] = accent
        r, g, b = ImageColor.getrgb(dark_hex)
        tokens["duotone_light"] = "#%02X%02X%02X" % (
            min(255, round(r * 0.35 + 165)),
            min(255, round(g * 0.35 + 165)),
            min(255, round(b * 0.35 + 165)),
        )
        tokens["ink"] = reference_style.readable_ink(ImageColor.getrgb(dark_hex), ["#FFFFFF", "#111113"])
    else:
        bg_hex = max(palette_hexes, key=_luma) if _luma(dominant) < 170 else dominant
        if _luma(bg_hex) < 195:
            bg_hex = tokens.get("bg", "#F7F7F5")
        ink_hex = reference_style.readable_ink(ImageColor.getrgb(bg_hex), ["#111113", "#FFFFFF"])
        tokens["bg"] = bg_hex
        tokens["ink"] = ink_hex
        tokens["accent"] = accent
        if "lime" in tokens:
            tokens["lime"] = accent
        if "panel" in tokens:
            panel_hex = min(palette_hexes, key=_luma)
            if _luma(panel_hex) > 120:
                panel_hex = "#121315"
            tokens["panel"] = panel_hex
            tokens["panel_ink"] = reference_style.readable_ink(ImageColor.getrgb(panel_hex), ["#FFFFFF", "#111113"])

    base["id"] = f"reverse-{base_id}"
    base["name"] = f"反推 · {style_name}"
    base["tokens"] = tokens

    return {
        "baseId": base_id,
        "styleName": style_name,
        "tokens": tokens,
        "analysis": {
            "palette": profile["palette"],
            "accent": accent,
            "brightness": round(profile["brightness"], 1),
            "calmArea": round(profile["calmArea"], 2),
            "borderChroma": round(border_sat, 1),
        },
        "template": base,
    }
