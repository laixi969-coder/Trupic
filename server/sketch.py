"""A 2x anti-aliased editorial & comic drawing surface shared by PNG, SVG layers,
and Excalidraw exports — backed by tactile archival watercolor paper and automatic
factual-number highlighting for instant mobile scannability."""

import json
import math
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from fontTools.pens.basePen import BasePen
from fontTools.svgLib.path import parse_path
from PIL import Image, ImageColor, ImageDraw

from . import studio_optics
from .typography import Typesetter

INK = "#24352f"
HIGHLIGHT_TOKEN_RE = re.compile(
    r"(?:[¥￥$]?\d+(?:[.,:\-–~]\d+)*(?:\s*(?:%|％|℃|°C|°F|元|折|ml|mL|L|kg|g|cm|mm|分钟|小时|秒|天|周|个月|年|倍|步|种|格|成|斤|两|杯|份|位|人|次)(?:/[^\s，。；！？、]+)?)?)|(?:「[^」]{2,10}」)|(?:《[^》]{2,10}》)"
)


class _Contours(BasePen):
    """Flatten the authored Béziers into the same strokes in all three exports."""

    def __init__(self):
        super().__init__(None)
        self.paths = []

    def _moveTo(self, point):
        self.paths.append([point])

    def _lineTo(self, point):
        self.paths[-1].append(point)

    def _curveToOne(self, b, c, d):
        a = self.paths[-1][-1]
        for i in range(1, 13):
            t = i / 12
            self._lineTo(
                tuple(
                    (1 - t) ** 3 * a[j]
                    + 3 * t * (1 - t) ** 2 * b[j]
                    + 3 * t * t * (1 - t) * c[j]
                    + t**3 * d[j]
                    for j in (0, 1)
                )
            )

    def _closePath(self):
        self._lineTo(self.paths[-1][0])

    def _endPath(self):
        pass


@lru_cache(maxsize=1)
def illustrations():
    groups = {}
    for group in ET.parse(
        Path(__file__).parent / "illustrations/knowledge.svg"
    ).getroot():
        shapes = []
        for path in group:
            pen = _Contours()
            parse_path(path.attrib["d"], pen)
            shapes.extend((points, path.attrib["fill"]) for points in pen.paths)
        groups[group.attrib["id"]] = shapes
    return groups


def _rgba(color, alpha=255):
    if color is None or color == "none":
        return None
    if isinstance(color, tuple):
        return (*color[:3], color[3] if len(color) > 3 else alpha)
    rgb = ImageColor.getrgb(color)
    return (*rgb, alpha)


def _blend_hex(hex_a, hex_b, ratio):
    ra, ga, ba = ImageColor.getrgb(hex_a)
    rb, gb, bb = ImageColor.getrgb(hex_b)
    r = round(ra * (1 - ratio) + rb * ratio)
    g = round(ga * (1 - ratio) + gb * ratio)
    b = round(ba * (1 - ratio) + bb * ratio)
    return f"#{r:02x}{g:02x}{b:02x}"


class Sketch:
    """2x supersampled vector renderer for crisp anti-aliased hand-drawn curves,
    organic comic speech bubbles, tactile archival paper grain, and exact SVG/Excalidraw sync."""

    _SS = 2

    def __init__(self, size, paper, types=None, *, seed_text="", dark=None):
        self.size = size
        self.paper = paper
        w, h = size
        rgb = ImageColor.getrgb(paper)
        self.dark = (studio_optics._luma_rgb(rgb) < 0.35) if dark is None else bool(dark)
        self._canvas = studio_optics.render_editorial_surface(
            size,
            rgb,
            seed_text=seed_text or f"sketch-{paper}-{w}x{h}",
            dark=self.dark,
        )
        self._vec = Image.new("RGBA", (w * self._SS, h * self._SS), (0, 0, 0, 0))
        self._vdraw = ImageDraw.Draw(self._vec)
        self._vec_dirty = False
        self.draw = ImageDraw.Draw(self._canvas)
        self.types = types or Typesetter()
        self.types.editable_text = []
        self.types.audit_text = []
        self.elements = []
        self.svg = ET.Element(
            "svg",
            xmlns="http://www.w3.org/2000/svg",
            width=str(w),
            height=str(h),
            viewBox=f"0 0 {w} {h}",
        )
        self.group = self.svg
        ET.SubElement(self.svg, "rect", width="100%", height="100%", fill=paper)

    def _flush(self):
        if not self._vec_dirty:
            return
        down = self._vec.resize(self.size, Image.Resampling.LANCZOS)
        self._canvas = Image.alpha_composite(
            self._canvas.convert("RGBA"), down
        ).convert("RGB")
        self.draw = ImageDraw.Draw(self._canvas)
        self._vec = Image.new(
            "RGBA", (self.size[0] * self._SS, self.size[1] * self._SS), (0, 0, 0, 0)
        )
        self._vdraw = ImageDraw.Draw(self._vec)
        self._vec_dirty = False

    @property
    def image(self):
        self._flush()
        return self._canvas

    def layer(self, name):
        self.group = ET.SubElement(self.svg, "g", id=name)

    def _element(self, kind, x, y, w, h, fill, stroke, weight, **extra):
        n = len(self.elements) + 1
        self.elements.append(
            dict(
                id=f"sketch-{n}",
                type=kind,
                x=x,
                y=y,
                width=w,
                height=h,
                strokeColor=stroke,
                backgroundColor=fill if fill != "none" else "transparent",
                angle=0,
                fillStyle="solid",
                strokeWidth=weight,
                strokeStyle="solid",
                roughness=0,
                opacity=100,
                groupIds=[self.group.get("id", "page")],
                seed=n,
                version=1,
                versionNonce=n,
                isDeleted=False,
                boundElements=[],
                updated=1,
                link=None,
                locked=False,
                **extra,
            )
        )

    def rect(self, x, y, w, h, fill, stroke=None, weight=2):
        ss = self._SS
        pil_fill = _rgba(fill)
        pil_stroke = _rgba(stroke)
        svg_fill = "none" if pil_fill is None else fill
        color = stroke or (fill if pil_fill is not None else INK)
        self._vdraw.rectangle(
            (x * ss, y * ss, (x + w) * ss, (y + h) * ss),
            fill=pil_fill,
            outline=pil_stroke,
            width=max(1, round(weight * ss)) if pil_stroke else 0,
        )
        self._vec_dirty = True
        ET.SubElement(
            self.group,
            "rect",
            x=str(round(x, 2)),
            y=str(round(y, 2)),
            width=str(round(w, 2)),
            height=str(round(h, 2)),
            fill=svg_fill,
            stroke=stroke or "none",
            **{"stroke-width": str(weight)},
        )
        self._element("rectangle", x, y, w, h, svg_fill, color, weight if stroke else 0)

    def rounded_rect(
        self,
        x,
        y,
        w,
        h,
        fill,
        stroke=None,
        weight=2,
        radius=18,
        *,
        shadow=False,
        shadow_offset=(5, 7),
        shadow_alpha=34,
    ):
        ss = self._SS
        r = min(radius, w / 2, h / 2)
        if shadow:
            ox, oy = shadow_offset
            sh_base = "#090d14" if self.dark else INK
            sh_alpha = max(shadow_alpha, 90) if self.dark else shadow_alpha
            sh_col = _rgba(sh_base, sh_alpha)
            self._vdraw.rounded_rectangle(
                ((x + ox) * ss, (y + oy) * ss, (x + ox + w) * ss, (y + oy + h) * ss),
                radius=round(r * ss),
                fill=sh_col,
            )
            ET.SubElement(
                self.group,
                "rect",
                x=str(round(x + ox, 2)),
                y=str(round(y + oy, 2)),
                width=str(round(w, 2)),
                height=str(round(h, 2)),
                rx=str(round(r, 2)),
                ry=str(round(r, 2)),
                fill=sh_base,
                **{"fill-opacity": f"{sh_alpha / 255:.2f}", "stroke": "none"},
            )
        pil_fill = _rgba(fill)
        pil_stroke = _rgba(stroke)
        svg_fill = "none" if pil_fill is None else fill
        color = stroke or (fill if pil_fill is not None else INK)
        self._vdraw.rounded_rectangle(
            (x * ss, y * ss, (x + w) * ss, (y + h) * ss),
            radius=round(r * ss),
            fill=pil_fill,
            outline=pil_stroke,
            width=max(1, round(weight * ss)) if pil_stroke else 0,
        )
        self._vec_dirty = True
        ET.SubElement(
            self.group,
            "rect",
            x=str(round(x, 2)),
            y=str(round(y, 2)),
            width=str(round(w, 2)),
            height=str(round(h, 2)),
            rx=str(round(r, 2)),
            ry=str(round(r, 2)),
            fill=svg_fill,
            stroke=stroke or "none",
            **{"stroke-width": str(weight)},
        )
        self._element(
            "rectangle",
            x,
            y,
            w,
            h,
            svg_fill,
            color,
            weight if stroke else 0,
            roundness={"type": 3},
        )

    def circle(self, cx, cy, r, fill, stroke=None, weight=2, *, alpha=255):
        ss = self._SS
        pil_fill = _rgba(fill, alpha)
        pil_stroke = _rgba(stroke)
        svg_fill = "none" if pil_fill is None else fill
        self._vdraw.ellipse(
            ((cx - r) * ss, (cy - r) * ss, (cx + r) * ss, (cy + r) * ss),
            fill=pil_fill,
            outline=pil_stroke,
            width=max(1, round(weight * ss)) if pil_stroke else 0,
        )
        self._vec_dirty = True
        attrs = {
            "cx": str(round(cx, 2)),
            "cy": str(round(cy, 2)),
            "r": str(round(r, 2)),
            "fill": svg_fill,
            "stroke": stroke or "none",
            "stroke-width": str(weight),
        }
        if alpha < 255 and pil_fill is not None:
            attrs["fill-opacity"] = f"{alpha / 255:.2f}"
        ET.SubElement(self.group, "circle", **attrs)
        self._element(
            "ellipse",
            cx - r,
            cy - r,
            r * 2,
            r * 2,
            svg_fill,
            stroke or (fill if pil_fill else INK),
            weight if stroke else 0,
        )

    def bubble(
        self,
        x,
        y,
        w,
        h,
        fill,
        stroke=INK,
        weight=2.2,
        radius=20,
        *,
        tail_x=None,
        tail_y=None,
        tail_dir="bottom",
        tail_size=18,
        shadow=True,
    ):
        """Draw an organic rounded comic speech bubble with a smooth tapered speaker tail."""
        ss = self._SS
        r = min(radius, w / 2 - 4, h / 2 - 4)
        # Build smooth outline polygon/path including rounded corners + tapered tail.
        if tail_dir == "bottom":
            tx = tail_x if tail_x is not None else x + w * 0.28
            tx = max(x + r + 16, min(x + w - r - 16, tx))
            tip = (tx - 6 if tx < x + w / 2 else tx + 6, y + h + tail_size)
            tail_base = [(tx + 12, y + h), tip, (tx - 10, y + h)]
        elif tail_dir == "top":
            tx = tail_x if tail_x is not None else x + w * 0.28
            tx = max(x + r + 16, min(x + w - r - 16, tx))
            tip = (tx - 5 if tx < x + w / 2 else tx + 5, y - tail_size)
            tail_base = [(tx - 10, y), tip, (tx + 12, y)]
        else:
            tail_base = []

        if shadow:
            ox, oy = 4, 6
            sh_col = _rgba(INK, 30)
            self._vdraw.rounded_rectangle(
                ((x + ox) * ss, (y + oy) * ss, (x + ox + w) * ss, (y + oy + h) * ss),
                radius=round(r * ss),
                fill=sh_col,
            )
            if tail_base:
                self._vdraw.polygon(
                    [((px + ox) * ss, (py + oy) * ss) for px, py in tail_base],
                    fill=sh_col,
                )

        # Draw main filled rounded body + tail seamlessly, then crisp border + tail edges.
        pil_fill = _rgba(fill)
        pil_stroke = _rgba(stroke)
        sw = max(1, round(weight * ss))
        self._vdraw.rounded_rectangle(
            (x * ss, y * ss, (x + w) * ss, (y + h) * ss),
            radius=round(r * ss),
            fill=pil_fill,
            outline=pil_stroke,
            width=sw if pil_stroke else 0,
        )
        if tail_base:
            t_pts = [(px * ss, py * ss) for px, py in tail_base]
            # Slightly inset base into bubble so fill covers the inner stroke cleanly.
            dy = -max(2, round(weight * 1.4)) if tail_dir == "bottom" else max(2, round(weight * 1.4))
            cover_pts = [
                (t_pts[0][0], t_pts[0][1] + dy * ss),
                t_pts[1],
                (t_pts[2][0], t_pts[2][1] + dy * ss),
            ]
            self._vdraw.polygon(cover_pts, fill=pil_fill)
            if pil_stroke:
                self._vdraw.line([t_pts[0], t_pts[1], t_pts[2]], fill=pil_stroke, width=sw, joint="curve")
        self._vec_dirty = True

        # Emit clean SVG rounded rect + tail path.
        ET.SubElement(
            self.group,
            "rect",
            x=str(round(x, 2)),
            y=str(round(y, 2)),
            width=str(round(w, 2)),
            height=str(round(h, 2)),
            rx=str(round(r, 2)),
            ry=str(round(r, 2)),
            fill=fill,
            stroke=stroke or "none",
            **{"stroke-width": str(weight)},
        )
        if tail_base:
            d_tail = (
                f"M {tail_base[0][0]:.1f} {tail_base[0][1]:.1f} "
                f"L {tail_base[1][0]:.1f} {tail_base[1][1]:.1f} "
                f"L {tail_base[2][0]:.1f} {tail_base[2][1]:.1f}"
            )
            ET.SubElement(
                self.group,
                "path",
                d=d_tail,
                fill=fill,
                stroke=stroke or "none",
                **{
                    "stroke-width": str(weight),
                    "stroke-linejoin": "round",
                    "stroke-linecap": "round",
                },
            )
        self._element(
            "rectangle",
            x,
            y,
            w,
            h,
            fill,
            stroke or INK,
            weight if stroke else 0,
            roundness={"type": 3},
        )

    def dashed_rule(self, x, y, w, color, *, dash=8, gap=6, weight=2):
        ss = self._SS
        col = _rgba(color)
        cx = x
        while cx < x + w:
            x2 = min(x + w, cx + dash)
            self._vdraw.line(
                [(cx * ss, y * ss), (x2 * ss, y * ss)],
                fill=col,
                width=max(1, round(weight * ss)),
            )
            cx += dash + gap
        self._vec_dirty = True
        ET.SubElement(
            self.group,
            "line",
            x1=str(round(x, 2)),
            y1=str(round(y, 2)),
            x2=str(round(x + w, 2)),
            y2=str(round(y, 2)),
            stroke=color,
            **{"stroke-width": str(weight), "stroke-dasharray": f"{dash} {gap}"},
        )

    def spark(self, cx, cy, r, color):
        """Hand-drawn four-point editorial sparkle accent (aha-moment visual cue)."""
        ss = self._SS
        pts = [
            (cx, cy - r),
            (cx + r * 0.28, cy - r * 0.28),
            (cx + r, cy),
            (cx + r * 0.28, cy + r * 0.28),
            (cx, cy + r),
            (cx - r * 0.28, cy + r * 0.28),
            (cx - r, cy),
            (cx - r * 0.28, cy - r * 0.28),
        ]
        self._vdraw.polygon([(px * ss, py * ss) for px, py in pts], fill=_rgba(color))
        self._vec_dirty = True
        coords = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        ET.SubElement(self.group, "polygon", points=coords, fill=color)

    def chevron_down(self, cx, cy, r, fill_bg, arrow_color):
        """Compact circular downward turning-point badge connecting Before -> After."""
        self.circle(cx, cy, r, fill_bg, stroke=self.paper, weight=3)
        ss = self._SS
        col = _rgba(arrow_color)
        w = max(2, round(2.8 * ss))
        self._vdraw.line(
            [(cx * ss, (cy - r * 0.36) * ss), (cx * ss, (cy + r * 0.32) * ss)],
            fill=col,
            width=w,
        )
        self._vdraw.line(
            [
                ((cx - r * 0.32) * ss, (cy + r * 0.04) * ss),
                (cx * ss, (cy + r * 0.36) * ss),
                ((cx + r * 0.32) * ss, (cy + r * 0.04) * ss),
            ],
            fill=col,
            width=w,
            joint="curve",
        )
        self._vec_dirty = True
        ET.SubElement(
            self.group,
            "path",
            d=(
                f"M {cx:.1f} {cy - r * 0.36:.1f} L {cx:.1f} {cy + r * 0.34:.1f} "
                f"M {cx - r * 0.32:.1f} {cy + r * 0.04:.1f} L {cx:.1f} {cy + r * 0.36:.1f} "
                f"L {cx + r * 0.32:.1f} {cy + r * 0.04:.1f}"
            ),
            fill="none",
            stroke=arrow_color,
            **{"stroke-width": "2.8", "stroke-linecap": "round", "stroke-linejoin": "round"},
        )

    def path(self, points, fill="none", stroke=INK, weight=3):
        ss = self._SS
        spts = [(px * ss, py * ss) for px, py in points]
        if fill != "none":
            self._vdraw.polygon(spts, fill=_rgba(fill))
        self._vdraw.line(
            spts, fill=_rgba(stroke), width=max(1, round(weight * ss)), joint="curve"
        )
        self._vec_dirty = True
        coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        ET.SubElement(
            self.group,
            "polyline",
            points=coords,
            fill=fill,
            stroke=stroke,
            **{
                "stroke-width": str(weight),
                "stroke-linecap": "round",
                "stroke-linejoin": "round",
            },
        )
        x, y = points[0]
        xs, ys = zip(*points)
        self._element(
            "line",
            x,
            y,
            max(xs) - min(xs),
            max(ys) - min(ys),
            fill,
            stroke,
            weight,
            points=[[round(a - x, 2), round(b - y, 2)] for a, b in points],
            startArrowhead=None,
            endArrowhead=None,
        )

    def art(self, subject, box):
        left, top, w, h = box
        scale = min(w / 200, h / 150)
        x, y = left + (w - scale * 200) / 2, top + (h - scale * 150) / 2
        parent = self.group
        self.group = ET.SubElement(parent, "g", {"data-illustration": subject})
        for points, fill in illustrations()[subject]:
            self.path(
                [(x + a * scale, y + b * scale) for a, b in points],
                fill,
                weight=max(1.5, 2.25 * scale),
            )

        self.group = parent

    def pill(self, x, y, w, h, words, fill, text_color, size=23, role="display"):
        """Draw a crisp rounded editorial pill badge with centered legible text."""
        self.rounded_rect(x, y, w, h, fill, radius=h / 2)
        self.text(words, (x + 6, y + 2, x + w - 6, y + h - 2), size, text_color, role=role, align="center")

    def badge_circle(self, cx, cy, r, label, fill, text_color, size=24):
        """Hand-crafted circular step stamp (01 / 02 / 03)."""
        self.circle(cx + 2, cy + 3, r, INK, alpha=28)
        self.circle(cx, cy, r, fill)
        self.text(
            label,
            (cx - r, cy - r, cx + r, cy + r),
            size,
            text_color,
            role="numeric",
            align="center",
        )

    def _paint_highlights(self, runs, highlight_color):
        """Paint warm translucent marker swipes behind factual numbers, units, and quoted phrases
        already present in the rendered text runs — zero words added or altered."""
        if not highlight_color or not runs:
            return
        # Group runs that share a baseline into visual lines so multi-font numbers like "88-90℃" highlight cleanly.
        lines = []
        for pos, run, font, fill in runs:
            if not lines or abs(pos[1] - lines[-1]["y"]) > 2:
                lines.append({"y": pos[1], "items": []})
            lines[-1]["items"].append((pos[0], run, font))

        hl_alpha = 115 if self.dark else 138
        hl_rgba = _rgba(highlight_color, hl_alpha)
        overlay = Image.new("RGBA", self.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        found = False
        for line in lines:
            full = "".join(r for _, r, _ in line["items"])
            matches = [m.span() for m in HIGHLIGHT_TOKEN_RE.finditer(full) if m.group(0).strip()]
            if not matches:
                continue
            # Build cumulative character offsets for each run on this baseline.
            spans = []
            offset = 0
            for rx, rtxt, rfont in line["items"]:
                spans.append((offset, offset + len(rtxt), rx, rtxt, rfont))
                offset += len(rtxt)
            for s0, s1 in matches:
                x0 = x1 = None
                f_size = 24
                for a, b, rx, rtxt, rfont in spans:
                    lo, hi = max(a, s0), min(b, s1)
                    if lo >= hi:
                        continue
                    px0 = rx + rfont.getlength(rtxt[: lo - a])
                    px1 = rx + rfont.getlength(rtxt[: hi - a])
                    x0 = px0 if x0 is None else min(x0, px0)
                    x1 = px1 if x1 is None else max(x1, px1)
                    f_size = max(f_size, rfont.size)
                if x0 is not None and x1 is not None and x1 - x0 >= 10:
                    by = line["y"]
                    h_top = round(by - f_size * 0.52)
                    h_bot = round(by + f_size * 0.16)
                    pad = max(3, round(f_size * 0.10))
                    od.rounded_rectangle(
                        (x0 - pad, h_top, x1 + pad, h_bot),
                        radius=max(3, round((h_bot - h_top) * 0.35)),
                        fill=hl_rgba,
                    )
                    ET.SubElement(
                        self.group,
                        "rect",
                        x=str(round(x0 - pad, 1)),
                        y=str(h_top),
                        width=str(round((x1 - x0) + 2 * pad, 1)),
                        height=str(h_bot - h_top),
                        rx=str(max(3, round((h_bot - h_top) * 0.35))),
                        fill=highlight_color,
                        **{"fill-opacity": "0.54"},
                    )
                    found = True
        if found:
            self._canvas = Image.alpha_composite(
                self._canvas.convert("RGBA"), overlay
            ).convert("RGB")
            self.draw = ImageDraw.Draw(self._canvas)

    def text(
        self,
        words,
        box,
        size,
        color=INK,
        role="body",
        align="left",
        vertical="middle",
        *,
        highlight=None,
    ):
        if not words:
            return
        self._flush()
        if role == "serif" and "\n" not in words:
            # Break long headlines at a natural pause instead of isolating a final character.
            width = box[2] - box[0]
            lines = self.types.wrap(words, round(size), role, width)
            if len(lines) == 2 and len(lines[1]) <= 4:
                breaks = [
                    i
                    for i, ch in enumerate(words, 1)
                    if ch in "，：、？。！"
                    and min(i, len(words) - i) >= 3
                    and self.types.width(words[i:], round(size), role) <= width
                ]
                if breaks:
                    at = min(breaks, key=lambda i: abs(2 * i - len(words)))
                    words = words[:at] + "\n" + words[at:]
        if highlight:
            # Dry-measure exact glyph positions on a scratch RGBA layer, paint highlights underneath,
            # then draw crisp final text directly onto self._canvas.
            scratch = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
            saved_edit = len(self.types.editable_text)
            saved_audit = len(self.types.audit_text)
            self.types.draw(
                scratch, words, box, size, role, color, align=align, vertical=vertical
            )
            preview_runs = self.types.editable_text[-1]
            del self.types.editable_text[saved_edit:]
            del self.types.audit_text[saved_audit:]
            self._paint_highlights(preview_runs, highlight)

        self.types.draw(
            self.draw, words, box, size, role, color, align=align, vertical=vertical
        )
        runs = self.types.editable_text[-1]
        if any(font.size < min(self.size) * 0.022 for _, _, font, _ in runs):
            raise ValueError("小屏上文字太小，请精简文字或拆分成多张图。")
        for (x, baseline), run, font, _ in runs:
            ascent, descent = font.getmetrics()
            family = font.getname()[0]
            ET.SubElement(
                self.group,
                "text",
                x=str(x),
                y=str(baseline),
                fill=color,
                **{"font-family": f"{family}, sans-serif", "font-size": str(font.size)},
            ).text = run
            self._element(
                "text",
                x,
                baseline - ascent,
                math.ceil(font.getlength(run)),
                ascent + descent,
                "none",
                color,
                1,
                text=run,
                originalText=run,
                fontSize=font.size,
                fontFamily=2,
                textAlign="left",
                verticalAlign="top",
                containerId=None,
                autoResize=True,
                lineHeight=(ascent + descent) / font.size,
            )

    def svg_bytes(self):
        return ET.tostring(self.svg, encoding="utf-8", xml_declaration=True)

    def excalidraw(self):
        return json.dumps(
            {
                "type": "excalidraw",
                "version": 2,
                "source": "https://excalidraw.com",
                "elements": self.elements,
                "appState": {"viewBackgroundColor": self.paper},
                "files": {},
            },
            ensure_ascii=False,
        )
