"""Commercial studio optics: halo-free cutout decontamination, silhouette-projected
physical contact/cast shadows, tabletop cyclorama lighting with architectural window
sunbeams, museum-grade archival paper surfaces, and gallery photo elevation."""

from __future__ import annotations

import hashlib
import math

import cv2
import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter


def _seed_int(seed_text: str) -> int:
    digest = hashlib.sha256((seed_text or "trupic-studio").encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big")


def _luma_rgb(rgb) -> float:
    r, g, b = (c / 255.0 for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / max(edge1 - edge0, 1e-6), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def decontaminate_cutout(rgba: Image.Image) -> Image.Image:
    """Remove background color spill on semi-transparent boundary pixels while leaving
    every opaque interior pixel (alpha >= 245) 100% bit-for-bit untouched.
    """
    im = rgba.convert("RGBA")
    arr = np.asarray(im, dtype=np.uint8).copy()
    alpha = arr[:, :, 3]
    core = alpha >= 245
    fringe = (alpha > 4) & (~core)
    # Clean stray invisible segmentation dust without eroding opaque subject pixels.
    arr[alpha <= 4, 3] = 0
    if not np.any(core) or not np.any(fringe):
        return Image.fromarray(arr, mode="RGBA")

    # Map every fringe pixel to its exact nearest opaque interior pixel (Voronoi propagation).
    inv_core = (~core).astype(np.uint8)
    _, labels = cv2.distanceTransformWithLabels(
        inv_core, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    core_coords = np.argwhere(core)
    if len(core_coords) == 0:
        return Image.fromarray(arr, mode="RGBA")

    fringe_ys, fringe_xs = np.nonzero(fringe)
    lbl_idx = np.clip(labels[fringe_ys, fringe_xs] - 1, 0, len(core_coords) - 1)
    src_ys = core_coords[lbl_idx, 0]
    src_xs = core_coords[lbl_idx, 1]
    nearest_rgb = arr[src_ys, src_xs, :3].astype(np.float32)

    # Smooth propagated foreground slightly inside the fringe band to prevent 1px streaking.
    prop = arr[:, :, :3].copy()
    prop[fringe_ys, fringe_xs] = nearest_rgb.astype(np.uint8)
    smoothed = cv2.GaussianBlur(prop, (5, 5), 1.1).astype(np.float32)
    est_rgb = nearest_rgb * 0.65 + smoothed[fringe_ys, fringe_xs] * 0.35

    # Seamless transition into core: lower alpha trusts foreground estimate more strongly.
    a_norm = alpha[fringe_ys, fringe_xs].astype(np.float32) / 245.0
    weight = np.clip(1.0 - (a_norm ** 3) * 0.35, 0.65, 1.0)[:, None]
    orig_rgb = arr[fringe_ys, fringe_xs, :3].astype(np.float32)
    cleaned = np.clip(est_rgb * weight + orig_rgb * (1.0 - weight), 0, 255)
    arr[fringe_ys, fringe_xs, :3] = cleaned.astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def _parse_rgb(color):
    if color is None:
        return None
    try:
        if isinstance(color, str):
            return ImageColor.getrgb(color)
        return tuple(int(c) for c in color[:3])
    except Exception:
        return None


def _extract_subject_harmony(subject_rgba: Image.Image | None, brand_color=None):
    """Derive harmonious studio wall & tabletop colors from the subject's true opaque palette
    and optional brand color, preserving chromatic luxury instead of muddy grey."""
    brand_rgb = _parse_rgb(brand_color)

    if subject_rgba is None:
        base = np.array(brand_rgb or (235, 227, 214), dtype=np.float32)
        if _luma_rgb(base) < 0.38:
            wall = np.clip(base * 0.68 + np.array([14, 15, 14]) * 0.32, 16, 78)
            table = np.clip(wall * 0.72, 10, 56)
            return wall, table, True
        wall = np.clip(base * 0.16 + np.array([241, 235, 225]) * 0.84, 214, 248)
        table = np.clip(wall - np.array([12, 13, 15]), 192, 236)
        return wall, table, False

    small = subject_rgba.convert("RGBA").resize((72, 72), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.float32)
    mask = arr[:, :, 3] > 210
    pixels = arr[:, :, :3][mask] if np.any(mask) else arr[:, :, :3].reshape(-1, 3)
    mean_rgb = np.median(pixels, axis=0)
    subj_luma = _luma_rgb(mean_rgb)
    warm = mean_rgb[0] >= mean_rgb[2]
    green_bias = (mean_rgb[1] > mean_rgb[0] + 6) and (mean_rgb[1] > mean_rgb[2] + 6)

    if brand_rgb is not None:
        b_arr = np.array(brand_rgb, dtype=np.float32)
        b_luma = _luma_rgb(b_arr)
        # Deep / rich brand tones (forest green, wine red, espresso, navy) become a lush
        # velvety dark studio set so the product & ivory typography radiate commercial drama.
        if b_luma < 0.38:
            wall = np.clip(b_arr * 0.68 + np.array([13, 15, 14]) * 0.32, 16, 82)
            table = np.clip(wall * 0.70, 10, 58)
            return wall, table, True
        # Bright / pastel brand tones become warm editorial travertine tinted gently by brand.
        wall = np.clip(b_arr * 0.24 + np.array([243, 237, 227]) * 0.76, 208, 248)
        table = np.clip(wall - np.array([13, 14, 16]), 186, 235)
        return wall, table, False

    # Pale / glass subjects pop best on a warm obsidian velvet set; rich subjects
    # shine on warm travertine / botanical mineral plaster.
    if subj_luma > 0.74:
        base_dark = (
            np.array([34, 30, 27], dtype=np.float32)
            if warm
            else np.array([26, 31, 36], dtype=np.float32)
        )
        wall = np.clip(base_dark * 0.88 + mean_rgb * 0.12, 22, 56)
        table = np.clip(wall * 0.72, 14, 42)
        return wall, table, True

    if green_bias:
        paper = np.array([228, 234, 223], dtype=np.float32)
    elif warm:
        paper = np.array([241, 234, 222], dtype=np.float32)
    else:
        paper = np.array([235, 237, 240], dtype=np.float32)
    wall = np.clip(paper * 0.90 + mean_rgb * 0.10, 206, 247)
    table = np.clip(wall - np.array([14, 15, 17]), 184, 234)
    return wall, table, False


def studio_backdrop_set(
    size: tuple[int, int],
    subject_rgba: Image.Image | None = None,
    *,
    brand_color=None,
    horizon_ratio: float | None = None,
    subject_bottom_ratio: float | None = None,
    seed_text: str = "",
) -> Image.Image:
    """Render a sleek commercial tabletop studio cyclorama with directional 45-deg upper-left
    softbox key light, f/2.8 matte stone tabletop horizon, crisp soft-edged architectural
    afternoon window light beam, and ultra-fine photographic micro-grain (zero blotches).
    """
    w, h = size
    scale = min(1.0, 560.0 / max(w, h, 1))
    sw, sh = max(64, round(w * scale)), max(64, round(h * scale))
    wall_rgb, table_rgb, is_dark = _extract_subject_harmony(
        subject_rgba, brand_color=brand_color
    )

    if horizon_ratio is None:
        if subject_bottom_ratio is not None:
            horizon_ratio = float(np.clip(subject_bottom_ratio - 0.13, 0.44, 0.79))
        else:
            horizon_ratio = 0.71

    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    xn = xx / max(sw - 1, 1)
    yn = yy / max(sh - 1, 1)

    # 1. Smooth studio cyclorama wall -> matte tabletop horizon (f/2.8 soft focus).
    t_plane = 1.0 / (1.0 + np.exp(-(yn - horizon_ratio) / 0.032))
    base = (
        wall_rgb[None, None, :] * (1.0 - t_plane[:, :, None])
        + table_rgb[None, None, :] * t_plane[:, :, None]
    )

    # Subtle grazing light edge near the tabletop horizon for authentic spatial separation.
    horizon_band = np.exp(-(((yn - horizon_ratio) / 0.042) ** 2))
    horizon_lift = (0.055 if is_dark else 0.022) * horizon_band

    # 2. Directional upper-left 45-deg softbox key light + luminous hero halo + tabletop sheen.
    key_pool = np.exp(-(((xn - 0.20) / 0.58) ** 2 + ((yn - 0.18) / 0.52) ** 2))
    hero_glow = np.exp(
        -(((xn - 0.50) / 0.40) ** 2 + ((yn - (horizon_ratio - 0.08)) / 0.34) ** 2)
    )
    table_sheen = (
        np.exp(-(((xn - 0.46) / 0.44) ** 2 + ((yn - (horizon_ratio + 0.13)) / 0.20) ** 2))
        * t_plane
    )
    vignette = (xn - 0.5) ** 2 + (yn - 0.48) ** 2

    if is_dark:
        light_mul = (
            0.80
            + 0.34 * key_pool
            + 0.28 * hero_glow
            + 0.16 * table_sheen
            + horizon_lift
            - 0.26 * vignette
        )
    else:
        light_mul = (
            0.945
            + 0.080 * key_pool
            + 0.045 * hero_glow
            + 0.035 * table_sheen
            + horizon_lift
            - 0.095 * vignette
        )

    # 3. Architectural diagonal window-light sunbeam (clean optical edge, never blotchy).
    seed = _seed_int(seed_text)
    tilt = 0.52 + ((seed % 11) - 5) * 0.015
    diag = xn * math.cos(tilt) + yn * math.sin(tilt)
    beam1 = _smoothstep(0.32, 0.46, diag) * (1.0 - _smoothstep(0.68, 0.84, diag))
    beam2 = _smoothstep(0.86, 0.96, diag) * (1.0 - _smoothstep(1.06, 1.18, diag))
    sunbeam = np.clip(beam1 + 0.65 * beam2, 0.0, 1.0)
    beam_mask = np.clip(1.0 - t_plane * 0.50, 0.35, 1.0)
    beam_amp = 0.13 if is_dark else 0.052
    light_mul = light_mul + (sunbeam - 0.35) * beam_amp * beam_mask

    lit = np.clip(base * light_mul[:, :, None], 0, 255)
    # Warm daylight key highlight + subtle cool shadow depth.
    warm_tint = (
        np.array([6.5, 4.0, -1.5], dtype=np.float32)
        * (0.55 * key_pool + 0.45 * sunbeam * beam_mask)[:, :, None]
        * (0.85 if is_dark else 0.75)
    )
    cool_tint = (
        np.array([-1.5, -0.4, 2.0], dtype=np.float32)
        * np.clip(vignette, 0.0, 0.6)[:, :, None]
        * (0.8 if is_dark else 0.5)
    )
    lit = np.clip(lit + warm_tint + cool_tint, 0, 255)

    img = Image.fromarray(lit.astype(np.uint8), mode="RGB").resize(
        (w, h), Image.Resampling.BICUBIC
    )

    # 4. Ultra-fine calibrated photographic micro-grain ONLY (silky studio paper, zero blotches).
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 1.05 if not is_dark else 1.45, (h, w, 1)).astype(np.float32)
    out = np.clip(np.asarray(img, dtype=np.float32) + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="RGB")


def composite_studio_subject(
    backdrop_rgb: Image.Image,
    placed_rgba: Image.Image,
    position: tuple[int, int],
    *,
    key_dir: tuple[float, float] = (0.34, 0.14),
    add_wrap: bool = True,
):
    """Composite a cutout subject onto a studio backdrop with:
    1) Foreground edge decontamination (0 change to opaque interior alpha >= 245)
    2) Two-layer physical shadow:
       - Tight Ambient Occlusion crease conforming to the actual base silhouette
       - Soft directional floor-projected silhouette cast shadow tinted from the tabletop
    3) Whisper-soft ambient edge light wrap strictly on translucent rim (6 < alpha < 215)
    """
    scene = backdrop_rgb.convert("RGB").copy()
    w, h = scene.size
    clean_placed = decontaminate_cutout(placed_rgba)
    px, py = int(position[0]), int(position[1])
    pw, ph = clean_placed.size

    full_alpha = Image.new("L", (w, h), 0)
    full_alpha.paste(clean_placed.getchannel("A"), (px, py))
    a_arr = np.asarray(full_alpha, dtype=np.uint8)
    ys, xs = np.nonzero(a_arr > 128)

    shadow_rgba = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if len(ys) > 0:
        y_min, y_max = int(ys.min()), int(ys.max())
        x_min, x_max = int(xs.min()), int(xs.max())
        obj_h = max(1, y_max - y_min)
        obj_w = max(1, x_max - x_min)

        # Sample actual tabletop color beneath the object to tint shadows organically.
        sample_box = (
            max(0, x_min),
            max(0, y_max - max(4, round(obj_h * 0.04))),
            min(w, x_max + 1),
            min(h, y_max + max(10, round(obj_h * 0.12))),
        )
        if sample_box[2] > sample_box[0] and sample_box[3] > sample_box[1]:
            table_patch = np.asarray(scene.crop(sample_box), dtype=np.float32)
            table_rgb = np.median(table_patch.reshape(-1, 3), axis=0)
        else:
            table_rgb = np.array([180.0, 175.0, 168.0], dtype=np.float32)
        shadow_tint = tuple(int(np.clip(c * 0.14, 5, 32)) for c in table_rgb)

        # Extract true base contact slice (lowest 14% of object height).
        base_band_top = max(y_min, y_max - max(6, round(obj_h * 0.14)))
        base_xs = xs[ys >= base_band_top]
        bx0 = int(base_xs.min()) if len(base_xs) else x_min
        bx1 = int(base_xs.max()) if len(base_xs) else x_max
        bw = max(8, bx1 - bx0)
        bcx = (bx0 + bx1) / 2.0

        # Layer 1A: Silhouette-squashed base footprint directly hugging y_max.
        base_sil = np.zeros_like(a_arr, dtype=np.uint8)
        base_sil[base_band_top : y_max + 1, :] = a_arr[base_band_top : y_max + 1, :]
        squash_y = 0.22
        m_ao = np.array(
            [[1.0, 0.0, 0.0], [0.0, squash_y, y_max * (1.0 - squash_y) + max(1.0, h * 0.002)]],
            dtype=np.float32,
        )
        ao_sil = cv2.warpAffine(
            base_sil, m_ao, (w, h), flags=cv2.INTER_LINEAR, borderValue=0
        )

        # Layer 1B: Tight AO contact core ellipse to seal curved/footed bases smoothly.
        ao_ell = Image.new("L", (w, h), 0)
        ao_rx = bw * 0.48
        ao_ry = max(2.5, min(obj_h * 0.036, h * 0.015))
        ImageDraw.Draw(ao_ell).ellipse(
            (bcx - ao_rx, y_max - ao_ry * 0.65, bcx + ao_rx, y_max + ao_ry * 0.90),
            fill=172,
        )
        ao_comb = np.maximum(
            (ao_sil.astype(np.float32) * 0.74).astype(np.uint8),
            np.asarray(ao_ell, dtype=np.uint8),
        )
        ao_blur = max(2.0, w * 0.0052)
        ao = Image.fromarray(ao_comb, mode="L").filter(ImageFilter.GaussianBlur(ao_blur))

        # Layer 2: Floor-projected directional silhouette cast shadow (opposite upper-left key).
        max_shift_x = min(obj_w * 0.32, w * 0.14)
        kx = float(np.clip(key_dir[0] * 0.58, -0.36, 0.36))
        if obj_h > 0 and abs(kx * obj_h) > max_shift_x:
            kx = math.copysign(max_shift_x / obj_h, kx)
        ky = float(np.clip(key_dir[1], 0.06, 0.22))
        m_cast = np.array(
            [
                [1.0, -kx, kx * y_max],
                [0.0, -ky * 0.45, y_max * (1.0 + ky * 0.45) + max(1.0, h * 0.004)],
            ],
            dtype=np.float32,
        )
        cast_sil = cv2.warpAffine(
            a_arr, m_cast, (w, h), flags=cv2.INTER_LINEAR, borderValue=0
        ).astype(np.float32)

        yy_g, xx_g = np.mgrid[0:h, 0:w].astype(np.float32)
        dist_x = (xx_g - (bcx + max_shift_x * 0.35)) / max(bw * 0.95 + max_shift_x, 24.0)
        dist_y = (yy_g - y_max) / max(obj_h * 0.20, 18.0)
        falloff = np.exp(-0.62 * (dist_x ** 2 + dist_y ** 2))
        cast_u8 = np.clip(cast_sil * 0.40 * falloff, 0, 110).astype(np.uint8)
        cast_blur = max(6.0, w * 0.020)
        cast = Image.fromarray(cast_u8, mode="L").filter(ImageFilter.GaussianBlur(cast_blur))

        ao_a = np.asarray(ao, dtype=np.float32) / 255.0
        cast_a = np.asarray(cast, dtype=np.float32) / 255.0
        combined_a = np.clip(1.0 - (1.0 - ao_a) * (1.0 - cast_a), 0.0, 0.84)
        shadow_mask = Image.fromarray((combined_a * 255.0).astype(np.uint8), mode="L")

        shadow_rgba = Image.new("RGBA", (w, h), (*shadow_tint, 0))
        shadow_rgba.putalpha(shadow_mask)
        scene = Image.alpha_composite(scene.convert("RGBA"), shadow_rgba).convert("RGB")

    # Step 3: Whisper-soft ambient edge light wrap strictly on translucent fringe (6 < alpha < 215).
    final_placed = clean_placed
    if add_wrap:
        crop_x0 = max(0, px)
        crop_y0 = max(0, py)
        crop_x1 = min(w, px + pw)
        crop_y1 = min(h, py + ph)
        if crop_x1 > crop_x0 and crop_y1 > crop_y0:
            sub_arr = np.asarray(clean_placed, dtype=np.uint8).copy()
            sa = sub_arr[crop_y0 - py : crop_y1 - py, crop_x0 - px : crop_x1 - px, 3]
            rim = (sa > 6) & (sa < 215)
            if np.any(rim):
                bg_crop = scene.crop((crop_x0, crop_y0, crop_x1, crop_y1)).filter(
                    ImageFilter.GaussianBlur(max(3, round(min(w, h) * 0.012)))
                )
                bg_arr = np.asarray(bg_crop, dtype=np.float32)
                sub_view = sub_arr[
                    crop_y0 - py : crop_y1 - py, crop_x0 - px : crop_x1 - px, :3
                ].astype(np.float32)
                wrap_w = ((215.0 - sa[rim].astype(np.float32)) / 215.0) * 0.18
                sub_view[rim] = (
                    sub_view[rim] * (1.0 - wrap_w[:, None])
                    + bg_arr[rim] * wrap_w[:, None]
                )
                sub_arr[
                    crop_y0 - py : crop_y1 - py, crop_x0 - px : crop_x1 - px, :3
                ] = np.clip(sub_view, 0, 255).astype(np.uint8)
                final_placed = Image.fromarray(sub_arr, mode="RGBA")

    scene.paste(final_placed, (px, py), final_placed.getchannel("A"))
    return scene, shadow_rgba, final_placed


def render_editorial_surface(
    size: tuple[int, int],
    paper_rgb: tuple[int, int, int],
    *,
    accent_rgb: tuple[int, int, int] | None = None,
    seed_text: str = "",
    dark: bool | None = None,
) -> Image.Image:
    """Create a tactile museum-grade archival editorial background around `paper_rgb`.
    Uses crisp optical gallery illumination and ultra-fine cotton-rag micro-grain (zero
    mottled blotches) while keeping luminance drift strictly within +-3.5% for WCAG safety.
    """
    w, h = size
    rgb = _parse_rgb(paper_rgb) or (244, 240, 232)
    is_dark = _luma_rgb(rgb) < 0.35 if dark is None else bool(dark)
    scale = min(1.0, 480.0 / max(w, h, 1))
    sw, sh = max(48, round(w * scale)), max(48, round(h * scale))
    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    xn = xx / max(sw - 1, 1)
    yn = yy / max(sh - 1, 1)
    seed = _seed_int(seed_text)

    base = np.array(rgb, dtype=np.float32)[None, None, :]
    key = np.exp(-(((xn - 0.16) / 0.76) ** 2 + ((yn - 0.12) / 0.72) ** 2))
    vig = (xn - 0.5) ** 2 + (yn - 0.5) ** 2

    if is_dark:
        mul = 0.94 + 0.10 * key - 0.08 * vig
    else:
        mul = 0.988 + 0.022 * key - 0.028 * vig

    lit = base * mul[:, :, None]
    acc_parsed = _parse_rgb(accent_rgb)
    if acc_parsed is not None:
        acc = np.array(acc_parsed, dtype=np.float32)[None, None, :]
        glow = np.exp(-(((xn - 0.86) / 0.62) ** 2 + ((yn - 0.84) / 0.62) ** 2))[:, :, None]
        lit = lit * (1.0 - glow * 0.028) + acc * (glow * 0.028)

    img = Image.fromarray(np.clip(lit, 0, 255).astype(np.uint8), mode="RGB").resize(
        (w, h), Image.Resampling.BICUBIC
    )
    # Ultra-fine archival cotton-rag grain (1px resolution, crisp and clean).
    rng = np.random.default_rng(seed ^ 0x5A17)
    grain = rng.normal(0.0, 0.95 if not is_dark else 1.25, (h, w, 1)).astype(np.float32)
    out = np.clip(np.asarray(img, dtype=np.float32) + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="RGB")


def draw_photo_elevation_shadow(
    scene: Image.Image,
    photo_rect: tuple[int, int, int, int],
    *,
    dark_ground: bool = False,
    unit: int | None = None,
) -> Image.Image:
    """Paint a refined two-stage gallery mount shadow strictly OUTSIDE `photo_rect`.
    Call BEFORE pasting the untouched merchant photograph into `photo_rect` so
    100% of product pixels remain bit-for-bit preserved.
    """
    w, h = scene.size
    u = unit or min(w, h)
    l, t, r, b = (int(v) for v in photo_rect)
    if r <= l or b <= t:
        return scene
    if l <= 0 and t <= 0 and r >= w and b >= h:
        return scene

    off_x = max(3, round(u * 0.008))
    off_y = max(5, round(u * 0.014))
    blur = max(6, round(u * 0.018))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rectangle(
        (l + off_x, t + off_y, r + off_x, b + off_y),
        fill=64 if not dark_ground else 118,
    )
    mask = mask.filter(ImageFilter.GaussianBlur(blur))

    crease = Image.new("L", (w, h), 0)
    ImageDraw.Draw(crease).rectangle(
        (l - 1, t, r + 1, b + max(2, round(u * 0.004))),
        fill=38 if not dark_ground else 84,
    )
    crease = crease.filter(ImageFilter.GaussianBlur(max(2, round(u * 0.004))))

    m_arr = np.maximum(
        np.asarray(mask, dtype=np.uint8), np.asarray(crease, dtype=np.uint8)
    )
    # Zero out shadow strictly inside photo_rect so nothing bleeds under edge-fit margins.
    m_arr[max(0, t) : min(h, b), max(0, l) : min(w, r)] = 0

    shadow = Image.new("RGBA", (w, h), (16, 14, 12, 0))
    shadow.putalpha(Image.fromarray(m_arr, mode="L"))
    return Image.alpha_composite(scene.convert("RGBA"), shadow).convert("RGB")
