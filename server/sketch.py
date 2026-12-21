"""A small drawing surface shared by the share image, SVG layers and Excalidraw scene."""

import json
import math
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from fontTools.pens.basePen import BasePen
from fontTools.svgLib.path import parse_path
from PIL import Image, ImageDraw

from .typography import Typesetter

INK = "#293d36"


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


class Sketch:
    def __init__(self, size, paper, types=None):
        self.size = size
        self.paper = paper
        self.image = Image.new("RGB", size, paper)
        self.draw = ImageDraw.Draw(self.image)
        self.types = types or Typesetter()
        self.types.editable_text = []
        self.types.audit_text = []
        self.elements = []
        self.svg = ET.Element(
            "svg",
            xmlns="http://www.w3.org/2000/svg",
            width=str(size[0]),
            height=str(size[1]),
            viewBox=f"0 0 {size[0]} {size[1]}",
        )
        self.group = self.svg
        ET.SubElement(self.svg, "rect", width="100%", height="100%", fill=paper)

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
        pil_fill = None if fill in (None, "none") else fill
        svg_fill = "none" if pil_fill is None else fill
        color = stroke or (pil_fill or INK)
        self.draw.rectangle(
            (x, y, x + w, y + h), fill=pil_fill, outline=stroke, width=weight
        )
        ET.SubElement(
            self.group,
            "rect",
            x=str(x),
            y=str(y),
            width=str(w),
            height=str(h),
            fill=svg_fill,
            stroke=stroke or "none",
            **{"stroke-width": str(weight)},
        )
        self._element("rectangle", x, y, w, h, svg_fill, color, weight if stroke else 0)

    def path(self, points, fill="none", stroke=INK, weight=3):
        if fill != "none":
            self.draw.polygon(points, fill=fill)
        self.draw.line(points, fill=stroke, width=max(1, round(weight)), joint="curve")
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
                weight=max(1.5, 2.15 * scale),
            )

        self.group = parent

    def text(self, words, box, size, color=INK, role="body", align="left"):
        if not words:
            return
        if role == "serif" and "\n" not in words:
            # Break long headlines at a natural pause instead of isolating a final character.
            width = box[2] - box[0]
            lines = self.types.wrap(words, round(size), role, width)
            if len(lines) == 2 and len(lines[1]) <= 4:
                breaks = [i for i, ch in enumerate(words, 1)
                          if ch in "，：、？。！" and min(i, len(words) - i) >= 3
                          and self.types.width(words[i:], round(size), role) <= width]
                if breaks:
                    at = min(breaks, key=lambda i: abs(2 * i - len(words)))
                    words = words[:at] + "\n" + words[at:]
        self.types.draw(self.draw, words, box, size, role, color, align=align)
        runs = self.types.editable_text[-1]
        if any(font.size < min(self.size) * .022 for _, _, font, _ in runs):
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
