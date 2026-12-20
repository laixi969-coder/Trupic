"""Commercial cinematic product ad presets, I2V director prompts, and local optical sweep."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np
from PIL import Image

SKILL_ID = "trupic-cinematic-ad"
REFS_PATH = (
    Path(__file__).resolve().parents[1]
    / ".agents/skills/trupic-cinematic-ad/references/cinema_presets.json"
)
DATA = json.loads(REFS_PATH.read_text(encoding="utf-8"))
TRIGGER_RE = re.compile(DATA["triggerPattern"], re.I)
NEGATION_RE = re.compile(DATA["negationPattern"], re.I)
PRESETS = tuple(DATA["presets"])
BY_ID = {item["id"]: item for item in PRESETS}


DISABLE_RE = re.compile(
    r"(?:不要|取消|关闭|不用|别用|无需|不需要|去掉|换回)(?:使用)?(?:商业)?(?:广告)?(?:大片感?|电影感|电影级|3D\s*运镜|环绕运镜|扫光|液体流动)"
    r"|(?:改用|换成|换回|切回|只要|就用)(?:普通|本地)?(?:商品实拍)?(?:轻动效|普通运镜)",
    re.I,
)


def _rejected_clauses(text: str) -> list[str]:
    return [m.strip() for m in NEGATION_RE.findall(text or "") if m.strip()]


def explicitly_disabled(text: str) -> bool:
    """Return True when the user explicitly opts out of cinematic ad styling."""
    return bool(DISABLE_RE.search(text or ""))


def matches(plan: dict, kind: str = "video") -> bool:
    """Return True when a video plan explicitly selects or affirmatively asks for cinematic ad craft."""
    if kind != "video" or plan.get("knowledgeVisual"):
        return False
    if plan.get("videoMotion") == "cinematic":
        return True
    if plan.get("videoMotion") in ("local", "economy"):
        return False
    original = plan.get("original") or ""
    if not original:
        return False
    if explicitly_disabled(original):
        return False
    cleaned = NEGATION_RE.sub("", original)
    return bool(TRIGGER_RE.search(cleaned))


def select_preset(plan: dict) -> dict:
    """Pick the best-matching commercial cinema preset from brief, product, and sector."""
    original = plan.get("original") or ""
    rejected = _rejected_clauses(original)
    cleaned = NEGATION_RE.sub("", original)
    profile = plan.get("profile") or {}
    context = " ".join(
        filter(
            None,
            [
                cleaned,
                plan.get("promotedItem"),
                (plan.get("coordination") or {}).get("product"),
                profile.get("product"),
                profile.get("industry"),
                plan.get("subject"),
            ],
        )
    )
    sector = (plan.get("sector") or "").lower()

    best = None
    best_score = (-1, -1)
    for preset in PRESETS:
        pattern = preset.get("match", "")
        if pattern and any(re.search(pattern, clause, re.I) for clause in rejected):
            continue
        direct_hits = re.findall(pattern, cleaned, re.I) if pattern else []
        context_hits = re.findall(pattern, context, re.I) if pattern else []
        sector_bonus = 2 if sector and sector in preset.get("sectors", []) else 0
        score = (len(direct_hits) * 3 + len(context_hits) + sector_bonus, len("".join(context_hits)))
        if score > best_score and score[0] > 0:
            best = preset
            best_score = score
    return best or BY_ID["orbit_hero"]


def director_summary(preset: dict) -> str:
    i2v = preset["i2v"]
    return (
        f"采用「{preset['label']}」商业大片导演方法："
        f"{i2v['camera']}；{i2v['motion']}；{i2v['lighting']}。"
        f"首帧锁定商家商品实拍，末镜回归原图定版与精确促销信息；{i2v['antiSlop']}。"
    )


def build_i2v_prompt(plan: dict, copy: dict, preset: dict | None = None) -> str:
    """Build a structured 5-aspect commercial I2V prompt for Seedance / Wan / Kling."""
    preset = preset or select_preset(plan)
    i2v = preset["i2v"]
    coord = plan.get("coordination") or {}
    product = (
        coord.get("product")
        or plan.get("promotedItem")
        or (plan.get("profile") or {}).get("product")
        or "商家实拍商品"
    )
    concept = coord.get("concept") or ""
    shots = copy.get("storyboard") or []
    shot_lines = "；".join(
        f"第{idx}镜：{s.get('camera', '')} {s.get('line', '')}".strip()
        for idx, s in enumerate(shots[:2], 1)
        if s.get("line") or s.get("camera")
    )
    parts = [
        f"基于提供的首帧商品实拍图制作高端商业广告片，主角严格锁定为首帧中的「{product}」，保持商品外形、比例、颜色、盖口与原有包装标识完全一致。",
        f"【物理动作与光影事件】{i2v['motion']}。",
        f"【摄影机与运镜】{i2v['camera']}。",
        f"【布光与材质】{i2v['lighting']}。",
    ]
    if concept:
        parts.append(f"【创意氛围】{concept}。")
    if shot_lines:
        parts.append(f"【镜头节奏参考】{shot_lines}。")
    if direction := (plan.get("promptBrief") or {}).get("prompts", {}).get("video"):
        parts.append(f"【导演补充】{direction[:240]}")
    parts.append(f"【严格约束】{i2v['antiSlop']}。")
    return "".join(parts)


def apply_light_sweep(
    frame: Image.Image,
    progress: float,
    *,
    angle: float = 30.0,
    width: float = 0.24,
    strength: float = 0.20,
    tint: tuple[int, int, int] = (255, 248, 232),
    protect_box: tuple[float, float, float, float] | None = None,
) -> Image.Image:
    """Apply a smooth diagonal specular light sweep across an RGB frame while preserving SKU colors."""
    if strength <= 0 or progress <= 0.02 or progress >= 0.98:
        return frame
    # Soft fade-in / fade-out envelope so shot boundaries never flash.
    envelope = math.sin(math.pi * max(0.0, min(1.0, progress))) ** 0.75
    peak = strength * envelope
    if peak < 0.005:
        return frame

    arr = np.asarray(frame, dtype=np.float32)
    h, w = arr.shape[:2]
    rad = math.radians(angle)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    # Normalized rotated coordinate along the sweep travel axis.
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    proj = xs * cos_a + ys * sin_a
    # Map progress [0, 1] across the full diagonal span with clean entry/exit.
    span = abs(cos_a) + abs(sin_a)
    center = -width + progress * (span + 2.0 * width)
    dist = (proj - center) / max(width * 0.5, 0.04)
    # Soft Gaussian core + subtle wider halo for commercial softbox feel.
    band = np.exp(-0.5 * dist * dist) * 0.82 + np.exp(-0.14 * dist * dist) * 0.18
    # Keep full cinematic sweep on environment/edges while restraining specular lift inside the SKU box
    # so photographed colors and printed labels never wash out.
    if protect_box is not None:
        l, t, r, b = (float(v) for v in protect_box)
        px = np.arange(w, dtype=np.float32)[None, :]
        py = np.arange(h, dtype=np.float32)[:, None]
        feather = max(12.0, min(w, h) * 0.04)
        dx = np.maximum(0.0, np.maximum(l - px, px - r))
        dy = np.maximum(0.0, np.maximum(t - py, py - b))
        outside = np.clip(np.hypot(dx, dy) / feather, 0.0, 1.0)
        band = band * (0.20 + 0.80 * outside)
    # Modulate slightly by underlying luminance so specular catches bright edges naturally.
    luma = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]) / 255.0
    specular = (band * peak * (0.65 + 0.45 * luma))[:, :, None]
    tint_arr = np.asarray(tint, dtype=np.float32)[None, None, :]
    # Screen-like lift: brightens cleanly without clipping rich colors into flat white.
    out = arr + (tint_arr - arr * 0.35) * specular
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB")


def blend_frames(first: Image.Image, second: Image.Image, alpha: float) -> Image.Image:
    """Smoothly cross-dissolve two RGB frames of identical dimensions."""
    a = max(0.0, min(1.0, float(alpha)))
    if a <= 0.0:
        return first
    if a >= 1.0:
        return second
    return Image.blend(first, second, a)


def apply_readability_scrim(
    frame: Image.Image,
    text_boxes: list[tuple[int, int, int, int]],
    overlay: Image.Image | None = None,
) -> Image.Image:
    """Apply a soft per-box polarity-aware gradient behind text zones on I2V hero shots."""
    if not text_boxes:
        return frame
    arr = np.asarray(frame, dtype=np.float32)
    h, w = arr.shape[:2]
    ov = np.asarray(overlay.convert("RGBA"), dtype=np.float32) if overlay is not None else None
    ys = np.arange(h, dtype=np.float32)[:, None]
    xs = np.arange(w, dtype=np.float32)[None, :]
    pad_x = max(16.0, w * 0.055)
    pad_y = max(16.0, h * 0.04)
    dark_mask = np.zeros((h, w), dtype=np.float32)
    light_mask = np.zeros((h, w), dtype=np.float32)
    for box in text_boxes:
        l, t, r, b = (float(v) for v in box)
        light_ink = True
        if ov is not None:
            ix0, iy0 = max(0, int(l)), max(0, int(t))
            ix1, iy1 = min(w, int(math.ceil(r))), min(h, int(math.ceil(b)))
            patch = ov[iy0:iy1, ix0:ix1]
            ink = patch[:, :, 3] > 128
            if ink.any():
                ink_luma = (0.299 * patch[:, :, 0][ink] + 0.587 * patch[:, :, 1][ink] + 0.114 * patch[:, :, 2][ink]).mean()
                light_ink = ink_luma >= 128.0
        dx = np.maximum(0.0, np.maximum(l - xs, xs - r))
        dy = np.maximum(0.0, np.maximum(t - ys, ys - b))
        dist = np.hypot(dx / pad_x, dy / pad_y)
        local = np.clip(1.0 - dist, 0.0, 1.0)
        local = local * local * (3.0 - 2.0 * local)
        np.maximum(dark_mask if light_ink else light_mask, local, out=dark_mask if light_ink else light_mask)
    out = arr
    if dark_mask.any():
        w_dark = (0.88 * dark_mask)[:, :, None]
        out = out * (1.0 - w_dark) + np.array([16.0, 16.0, 18.0], dtype=np.float32)[None, None, :] * w_dark
    if light_mask.any():
        w_light = (0.88 * light_mask)[:, :, None]
        out = out * (1.0 - w_light) + np.array([248.0, 245.0, 238.0], dtype=np.float32)[None, None, :] * w_light
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB")
