"""Declarative JSON-driven portrait poster engine with theme tokens and visual filters."""
import copy
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from .typography import Typesetter

ROOT = Path(__file__).parent
CATALOG = json.loads((ROOT / "data/portrait_templates.json").read_text())
SIZE = (900, 1200)
APPETITE_RE = re.compile(
    r"面包|烘焙|黄油|麦香|牛角|可颂|蛋糕|甜品|咖啡|拿铁|冷萃|奶茶|鲜果|鲜榨|水果|生鲜|猪肉|猪排|牛肉|火锅|烤肉|烧烤|寿司|料理|小吃|餐饮|美食|bakery|coffee|latte|cake|bread|food|tea|citrus|pear|butcher",
    re.I,
)


def _rgb(value):
    return ImageColor.getrgb(value)


def _resolve_color(value, tokens):
    if isinstance(value, str) and value.startswith("$"):
        return tokens.get(value[1:], "#111113")
    return value or tokens.get("ink", "#111113")


def _apply_filter(image, mode, tokens):
    if not mode or mode == "none":
        return image
    if mode == "bw_contrast":
        gray = ImageOps.grayscale(image)
        gray = ImageOps.autocontrast(gray, cutoff=2)
        gray = ImageEnhance.Contrast(gray).enhance(1.38)
        return gray.convert("RGB")
    if mode == "duotone":
        gray = ImageOps.autocontrast(ImageOps.grayscale(image), cutoff=2)
        gray = ImageEnhance.Contrast(gray).enhance(1.28)
        dark = np.array(_rgb(tokens.get("duotone_dark", tokens.get("accent", "#1916D8"))), dtype=np.float32)
        light = np.array(_rgb(tokens.get("duotone_light", tokens.get("paper", "#F5F7FF"))), dtype=np.float32)
        t = (np.asarray(gray, dtype=np.float32) / 255.0)[..., None]
        rgb = np.clip(dark * (1.0 - t) + light * t, 0, 255).astype(np.uint8)
        return Image.fromarray(rgb, mode="RGB")
    if mode == "halftone":
        gray = ImageOps.autocontrast(ImageOps.grayscale(image), cutoff=2)
        gray = ImageEnhance.Contrast(gray).enhance(1.22)
        arr = np.asarray(gray, dtype=np.float32)
        h, w = arr.shape
        yy, xx = np.mgrid[0:h, 0:w]
        dots = (np.sin(xx * np.pi / 4.0) * np.sin(yy * np.pi / 4.0)) * 28.0
        toned = np.clip(arr + dots, 0, 255).astype(np.uint8)
        return Image.fromarray(toned, mode="L").convert("RGB")
    if mode == "warm_fresh":
        out = ImageEnhance.Color(image).enhance(1.16)
        out = ImageEnhance.Contrast(out).enhance(1.06)
        arr = np.asarray(out, dtype=np.float32)
        arr[:, :, 0] = np.clip(arr[:, :, 0] * 1.04, 0, 255)
        arr[:, :, 2] = np.clip(arr[:, :, 2] * 0.96, 0, 255)
        return Image.fromarray(arr.astype(np.uint8), mode="RGB")
    if mode == "darken":
        return ImageEnhance.Brightness(image).enhance(0.76)
    return image


def _round_mask(size, radius):
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def _has_transparency(image):
    if "A" not in image.getbands():
        return False
    lo, hi = image.getchannel("A").getextrema()
    return lo < 220 and hi > 40


def _trim_alpha(image):
    bbox = image.getchannel("A").getbbox()
    return image.crop(bbox) if bbox else image


def _paste_cutout(canvas_img, cutout_rgba, box, pad=18):
    l, t, r, b = box
    w, h = max(1, r - l - pad * 2), max(1, b - t - pad * 2)
    trimmed = _trim_alpha(cutout_rgba)
    fitted = ImageOps.contain(trimmed, (w, h), method=Image.Resampling.LANCZOS)
    x = l + (r - l - fitted.width) // 2
    y = t + (b - t - fitted.height) // 2
    # Soft grounded shadow underneath the cutout subject
    shadow = Image.new("RGBA", canvas_img.size, (0, 0, 0, 0))
    sh_w = max(20, int(fitted.width * 0.72))
    sh_h = max(10, int(fitted.height * 0.055))
    sx = x + (fitted.width - sh_w) // 2
    sy = min(canvas_img.height - sh_h - 4, y + fitted.height - sh_h // 2)
    ImageDraw.Draw(shadow).ellipse((sx, sy, sx + sh_w, sy + sh_h), fill=(15, 22, 24, 58))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    canvas_img.paste(shadow, (0, 0), shadow)
    canvas_img.paste(fitted, (x, y), fitted.getchannel("A"))


class PosterCanvas:
    def __init__(self, image, source, fields, tokens, photo_filter=None):
        self.image = image
        self.source = source
        self.fields = fields
        self.tokens = tokens
        self.photo_filter = photo_filter
        self.draw = ImageDraw.Draw(self.image)
        self.types = Typesetter()

    def color(self, value):
        return _resolve_color(value, self.tokens)

    def content(self, layer):
        if "field" in layer:
            text = self.fields.get(layer["field"], "")
        else:
            text = layer.get("text", "")
        prefix = layer.get("prefix", "")
        suffix = layer.get("suffix", "")
        return f"{prefix}{text}{suffix}" if text else ""

    def render_layer(self, layer):
        kind = layer["type"]
        if kind == "rect":
            fill = self.color(layer["fill"]) if layer.get("fill") else None
            outline = self.color(layer["outline"]) if layer.get("outline") else None
            self.draw.rectangle(tuple(layer["box"]), fill=fill, outline=outline, width=layer.get("width", 1))
        elif kind == "rounded_rect":
            fill = self.color(layer["fill"]) if layer.get("fill") else None
            outline = self.color(layer["outline"]) if layer.get("outline") else None
            self.draw.rounded_rectangle(
                tuple(layer["box"]),
                radius=layer.get("radius", 24),
                fill=fill,
                outline=outline,
                width=layer.get("width", 1),
            )
        elif kind == "border_frame":
            t = layer.get("thickness", 20)
            w, h = self.image.size
            c = self.color(layer.get("color", "$accent"))
            self.draw.rectangle((0, 0, w - 1, t - 1), fill=c)
            self.draw.rectangle((0, h - t, w - 1, h - 1), fill=c)
            self.draw.rectangle((0, 0, t - 1, h - 1), fill=c)
            self.draw.rectangle((w - t, 0, w - 1, h - 1), fill=c)
        elif kind == "line":
            self.draw.line(tuple(layer["points"]), fill=self.color(layer.get("color", "$ink")), width=layer.get("width", 3))
        elif kind == "dashed_line":
            x1, y1, x2, y2 = layer["points"]
            c = self.color(layer.get("color", "$ink"))
            w = layer.get("width", 3)
            dash = layer.get("dash", 16)
            gap = layer.get("gap", 12)
            dx, dy = x2 - x1, y2 - y1
            length = max(1.0, (dx * dx + dy * dy) ** 0.5)
            ux, uy = dx / length, dy / length
            pos = 0.0
            while pos < length:
                end = min(length, pos + dash)
                self.draw.line((x1 + ux * pos, y1 + uy * pos, x1 + ux * end, y1 + uy * end), fill=c, width=w)
                pos += dash + gap
        elif kind == "corner_marks":
            l, t, r, b = layer["box"]
            arm = layer.get("arm", 32)
            w = layer.get("width", 8)
            c = self.color(layer.get("color", "$accent"))
            for pts in (
                (l, t, l + arm, t), (l, t, l, t + arm),
                (r - arm, t, r, t), (r, t, r, t + arm),
                (l, b, l + arm, b), (l, b - arm, l, b),
                (r - arm, b, r, b), (r, b - arm, r, b),
            ):
                self.draw.line(pts, fill=c, width=w)
        elif kind == "photo":
            l, t, r, b = layer["box"]
            w, h = max(1, r - l), max(1, b - t)
            active_filter = self.photo_filter if self.photo_filter is not None else layer.get("filter")
            src = self.source
            if cb := layer.get("crop_box"):
                sw, sh = src.size
                src = src.crop((int(sw * cb[0]), int(sh * cb[1]), max(1, int(sw * cb[2])), max(1, int(sh * cb[3]))))
            if _has_transparency(src):
                bg_fill = self.color(layer.get("stage_fill", "$paper"))
                radius = layer.get("radius", 0)
                if layer.get("stage_fill", True) is not False:
                    if radius > 0:
                        self.draw.rounded_rectangle((l, t, r, b), radius=radius, fill=bg_fill)
                    else:
                        self.draw.rectangle((l, t, r, b), fill=bg_fill)
                rgb = _apply_filter(src.convert("RGB"), active_filter, self.tokens)
                rgba = rgb.convert("RGBA")
                rgba.putalpha(src.getchannel("A"))
                _paste_cutout(self.image, rgba, (l, t, r, b), pad=layer.get("pad", 22))
            else:
                fitted = ImageOps.fit(src.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS)
                fitted = _apply_filter(fitted, active_filter, self.tokens)
                radius = layer.get("radius", 0)
                if radius > 0:
                    self.image.paste(fitted, (l, t), _round_mask((w, h), radius))
                else:
                    self.image.paste(fitted, (l, t))
            if layer.get("outline"):
                radius = layer.get("radius", 0)
                if radius > 0:
                    self.draw.rounded_rectangle((l, t, r, b), radius=radius, outline=self.color(layer["outline"]), width=layer.get("width", 3))
                else:
                    self.draw.rectangle((l, t, r, b), outline=self.color(layer["outline"]), width=layer.get("width", 3))
        elif kind == "text":
            text = self.content(layer)
            if text:
                self.types.draw(
                    self.draw,
                    text,
                    tuple(layer["box"]),
                    layer["size"],
                    layer.get("role", "hunter-narrow-cn"),
                    self.color(layer.get("color", "$ink")),
                    layer.get("align", "left"),
                )
        elif kind == "outlined_text":
            text = self.content(layer)
            if text:
                x, y, w, h = layer["canvas_box"]
                pad = layer.get("pad", 14)
                mask = Image.new("L", (w, h), 0)
                self.types.draw(
                    ImageDraw.Draw(mask),
                    text,
                    (pad, pad, w - pad, h - pad),
                    layer["size"],
                    layer.get("role", "hunter-narrow-cn"),
                    255,
                    layer.get("align", "center"),
                )
                stroke = layer.get("stroke", 17)
                if stroke % 2 == 0:
                    stroke += 1
                self.image.paste(self.color(layer.get("outline", "#ffffff")), (x, y), mask.filter(ImageFilter.MaxFilter(stroke)))
                self.image.paste(self.color(layer.get("color", "$ink")), (x, y), mask)
        elif kind == "vertical_text":
            text = self.content(layer)
            if text:
                w, h = layer["tile_size"]
                tile = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                self.types.draw(
                    ImageDraw.Draw(tile),
                    text,
                    (2, 2, w - 2, h - 2),
                    layer["size"],
                    layer.get("role", "display"),
                    self.color(layer.get("color", "$ink")),
                    layer.get("align", "left"),
                )
                direction = layer.get("rotate", 270)
                transpose = Image.Transpose.ROTATE_90 if direction == 90 else Image.Transpose.ROTATE_270
                rotated = tile.transpose(transpose)
                self.image.paste(rotated, tuple(layer["pos"]), rotated)
        elif kind == "strip":
            text = self.content(layer)
            if text:
                w, h = layer["width"], layer["height"]
                tile = Image.new("RGBA", (w, h), self.color(layer.get("fill", "$accent")))
                pad_x = layer.get("pad_x", 17)
                self.types.draw(
                    ImageDraw.Draw(tile),
                    text,
                    (pad_x, 4, w - pad_x, h - 4),
                    layer.get("size", round(h * 0.85)),
                    layer.get("role", "hunter-narrow-cn"),
                    self.color(layer.get("color", "$ink")),
                    layer.get("align", "left"),
                )
                if layer.get("angle", 0):
                    tile = tile.rotate(layer["angle"], Image.Resampling.BICUBIC, expand=True)
                self.image.paste(tile, (layer["x"], layer["y"]), tile)
        elif kind == "highlight":
            text = self.content(layer)
            if text:
                l, t, r, b = layer["box"]
                fill = self.color(layer.get("fill", "$accent"))
                outline = self.color(layer["outline"]) if layer.get("outline") else None
                radius = layer.get("radius", 0)
                if radius > 0:
                    self.draw.rounded_rectangle((l, t, r, b), radius=radius, fill=fill, outline=outline, width=layer.get("width", 2))
                else:
                    self.draw.rectangle((l, t, r, b), fill=fill, outline=outline, width=layer.get("width", 2))
                px = layer.get("pad_x", 16)
                py = layer.get("pad_y", 8)
                self.types.draw(
                    self.draw,
                    text,
                    (l + px, t + py, r - px, b - py),
                    layer["size"],
                    layer.get("role", "hunter-narrow-cn"),
                    self.color(layer.get("color", "$ink")),
                    layer.get("align", "center"),
                )
        elif kind == "pill":
            text = self.content(layer)
            if text:
                l, t, r, b = layer["box"]
                rad = layer.get("radius", (b - t) // 2)
                fill = self.color(layer.get("fill", "$accent"))
                outline = self.color(layer["outline"]) if layer.get("outline") else None
                self.draw.rounded_rectangle((l, t, r, b), radius=rad, fill=fill, outline=outline, width=layer.get("width", 2))
                px = layer.get("pad_x", 24)
                py = layer.get("pad_y", 10)
                self.types.draw(
                    self.draw,
                    text,
                    (l + px, t + py, r - px, b - py),
                    layer["size"],
                    layer.get("role", "book-song"),
                    self.color(layer.get("color", "$ink")),
                    layer.get("align", "center"),
                )
        elif kind == "badge":
            text = self.content(layer)
            if text:
                l, t, r, b = layer["box"]
                fill = self.color(layer["fill"]) if layer.get("fill") else None
                outline = self.color(layer["outline"]) if layer.get("outline") else None
                self.draw.ellipse((l, t, r, b), fill=fill, outline=outline, width=layer.get("width", 3))
                pad = layer.get("pad", 18)
                self.types.draw(
                    self.draw,
                    text,
                    (l + pad, t + pad, r - pad, b - pad),
                    layer["size"],
                    layer.get("role", "hunter-narrow-cn"),
                    self.color(layer.get("color", "$ink")),
                    "center",
                )
        elif kind == "barcode":
            l, t, r, b = layer["box"]
            c = self.color(layer.get("color", "$ink"))
            pattern = [3, 2, 6, 2, 2, 4, 5, 2, 3, 2, 7, 3, 2, 4, 2, 5, 3, 2, 6, 2, 3, 4]
            x = l
            i = 0
            while x < r:
                w = pattern[i % len(pattern)]
                if i % 2 == 0:
                    self.draw.rectangle((x, t, min(r, x + w - 1), b), fill=c)
                x += w + 2
                i += 1


def _validate_fields(template, values):
    fields = {}
    for field, label, limit in template["fields"]:
        value = values.get(field, template.get(field, ""))
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"{label}最多可用 {limit} 个字符。")
        fields[field] = value.strip()
    if not fields.get("title"):
        raise ValueError("请填写主标题。")
    return fields


def _merge_tokens(template, theme=None, overrides=None):
    tokens = dict(template.get("tokens") or {})
    theme_filter = None
    if theme:
        for item in template.get("themes") or ():
            if item.get("id") == theme:
                tokens.update(item.get("tokens") or {})
                if "photo_filter" in item:
                    theme_filter = item["photo_filter"]
                break
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if isinstance(k, str) and isinstance(v, str) and v.startswith("#") and len(v) in (4, 7):
                tokens[k] = v
    return tokens, theme_filter


def _protect_appetite(filter_name, fields, explicit_filter):
    if explicit_filter not in (None, "", "auto"):
        return explicit_filter
    if filter_name in ("bw_contrast", "halftone", "duotone"):
        joined = " ".join(v for v in fields.values() if isinstance(v, str))
        if APPETITE_RE.search(joined):
            return "warm_fresh"
    return filter_name


def render_spec(template, values, photo=None, *, theme=None, tokens_override=None, photo_filter=None):
    """Render any declarative PosterTemplateJSON v1 specification to a PIL Image."""
    fields = _validate_fields(template, values or {})
    tokens, theme_filter = _merge_tokens(template, theme=theme, overrides=tokens_override)
    explicit = photo_filter if photo_filter not in (None, "", "auto") else None
    effective_filter = explicit if explicit is not None else theme_filter
    size = tuple(template.get("canvas") or SIZE)

    scene_name = template.get("scene")
    photo_path = photo or (ROOT / "scenes" / f"{scene_name}.webp" if scene_name else None)
    if photo_path and Path(photo_path).is_file():
        with Image.open(photo_path) as raw:
            transposed = ImageOps.exif_transpose(raw)
            source = transposed.convert("RGBA") if _has_transparency(transposed) else transposed.convert("RGB")
    else:
        source = Image.new("RGB", size, _resolve_color("$bg", tokens))

    surface = template.get("surface") or {"mode": "full_bleed"}
    mode = surface.get("mode", "full_bleed")
    if mode == "solid":
        plate = Image.new("RGB", size, _resolve_color(surface.get("color", "$bg"), tokens))
    elif _has_transparency(source):
        plate = Image.new("RGB", size, _resolve_color(surface.get("color", "$paper"), tokens))
        if surface.get("split_fill"):
            split_y = int(size[1] * surface.get("split_ratio", 0.72))
            ImageDraw.Draw(plate).rectangle((0, split_y, size[0], size[1]), fill=_resolve_color(surface["split_fill"], tokens))
        _paste_cutout(plate, source, surface.get("subject_box", [140, 210, 760, 1080]), pad=10)
    else:
        plate = ImageOps.fit(source, size, method=Image.Resampling.LANCZOS)
        base_surf = effective_filter if effective_filter is not None else surface.get("filter")
        surf_filter = _protect_appetite(base_surf, fields, explicit)
        plate = _apply_filter(plate, surf_filter, tokens)

    # Protect food/beverage subjects from accidental greyscale de-saturation unless explicitly requested
    layer_filter = effective_filter
    if layer_filter is None and explicit is None:
        if any(l.get("type") == "photo" and l.get("filter") in ("bw_contrast", "halftone", "duotone") for l in (template.get("layers") or ())):
            guarded = _protect_appetite("bw_contrast", fields, explicit)
            if guarded != "bw_contrast":
                layer_filter = guarded

    canvas = PosterCanvas(plate, source, fields, tokens, photo_filter=layer_filter)
    for layer in template.get("layers") or ():
        canvas.render_layer(layer)
    return canvas.image


def render(key, values, photo=None):
    if key not in CATALOG:
        raise ValueError("找不到该竖版模板。")
    template = CATALOG[key]
    values = values or {}
    return render_spec(
        template,
        values,
        photo=photo,
        theme=values.get("theme"),
        tokens_override=values.get("tokens"),
        photo_filter=values.get("photoFilter"),
    )


def public_catalog():
    """Return client-facing catalog metadata including schema tokens & theme presets."""
    out = {}
    for key, t in CATALOG.items():
        item = {
            "id": key,
            "name": t["name"],
            "group": t.get("group", "品牌画报"),
            "category": t.get("category", "商业竖版"),
            "tag": t.get("tag", ""),
            "fields": t["fields"],
            "tokens": t.get("tokens", {}),
            "themes": t.get("themes", []),
            "schema": {
                "version": t.get("version", 1),
                "canvas": t.get("canvas", list(SIZE)),
                "tokens": copy.deepcopy(t.get("tokens", {})),
                "surface": copy.deepcopy(t.get("surface", {})),
                "layers": copy.deepcopy(t.get("layers", [])),
            },
        }
        for field, _, _ in t["fields"]:
            item[field] = t.get(field, "")
        out[key] = item
    return out
