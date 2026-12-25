"""V5.3 Offline Commercial Print Material Engine (X-stand, roll-up, board, wall/floor sticker, table card).

Applies commercial advertising design principles (viewing-distance typography hierarchy,
industry art direction, photographic/editorial focal visual, oversized numeric hook,
structured Swiss grid rules, safe-zone hardware avoidance) to generate real physical-dimension
ISO PDF 1.4 files (all CJK/numeric glyphs converted to vector outlines via fontTools)
plus matching high-resolution mobile preview and safe-zone guide PNGs.
"""

import base64
import io
import json
import re
import zlib
from pathlib import Path

import cv2
import numpy as np
import qrcode
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .store import DATA, dump, ident
from .material_formats import PAPER_FORMATS, paper_specs
from . import paper_goods

PT_PER_MM = 72.0 / 25.4
ROOT_DIR = Path(__file__).resolve().parent
FONTS_DIR = ROOT_DIR / "fonts"
SANS_FONT_PATH = FONTS_DIR / "SourceHanSansCN-Medium.otf"
SERIF_FONT_PATH = FONTS_DIR / "SourceHanSerifCN-SemiBold.otf"
NUM_FONT_PATH = FONTS_DIR / "BarlowCondensed-Bold.ttf"

DEFAULT_SPECS = [
    {
        "id": "spec-x-stand-600x1600",
        "kind": "x_stand",
        "name": "X 展架 600×1600mm",
        "width_mm": 600,
        "height_mm": 1600,
        "bleed_mm": 3,
        "safe_zones": {
            "top_mm": 48,
            "bottom_mm": 48,
            "left_mm": 36,
            "right_mm": 36,
            "corner_grommet_mm": 45,
            "desc": "四角避让 45mm 打孔区",
        },
        "min_dpi": 72,
        "viewing_distance": "far",
        "notes": "材质与打孔位置以广告店为准。",
        "credit_cost": 6,
    },
    {
        "id": "spec-rollup-800x2000",
        "kind": "rollup",
        "name": "易拉宝 800×2000mm",
        "width_mm": 800,
        "height_mm": 2000,
        "bleed_mm": 3,
        "safe_zones": {
            "top_mm": 42,
            "bottom_mm": 180,
            "left_mm": 42,
            "right_mm": 42,
            "desc": "底部避让 180mm 卷轴区",
        },
        "min_dpi": 72,
        "viewing_distance": "far",
        "notes": "底部 180mm 卷入铝座，核心信息已避让。",
        "credit_cost": 6,
    },
    {
        "id": "spec-board-600x900",
        "kind": "board",
        "name": "门口展板 600×900mm",
        "width_mm": 600,
        "height_mm": 900,
        "bleed_mm": 3,
        "safe_zones": {
            "top_mm": 30,
            "bottom_mm": 30,
            "left_mm": 30,
            "right_mm": 30,
            "desc": "四边预留 30mm 裁切边距",
        },
        "min_dpi": 100,
        "viewing_distance": "medium",
        "notes": "适合 KT 板 / 雪弗板，室外建议防水覆膜。",
        "credit_cost": 5,
    },
    {
        "id": "spec-wall-800x1200",
        "kind": "wall_sticker",
        "name": "墙贴 / 玻璃贴 800×1200mm",
        "width_mm": 800,
        "height_mm": 1200,
        "bleed_mm": 3,
        "safe_zones": {
            "top_mm": 30,
            "bottom_mm": 30,
            "left_mm": 30,
            "right_mm": 30,
            "desc": "四边预留 30mm 裁切边距",
        },
        "min_dpi": 100,
        "viewing_distance": "medium",
        "notes": "按墙面/玻璃材质向广告店确认背胶类型。",
        "credit_cost": 5,
    },
    {
        "id": "spec-floor-jump-600x2500",
        "kind": "floor_sticker",
        "name": "跳远刻度地贴 600×2500mm",
        "width_mm": 600,
        "height_mm": 2500,
        "bleed_mm": 5,
        "safe_zones": {
            "top_mm": 40,
            "bottom_mm": 40,
            "left_mm": 35,
            "right_mm": 35,
            "start_line_mm": 250,
            "desc": "1:1 真实毫米刻度，出图请勿缩放",
        },
        "min_dpi": 72,
        "viewing_distance": "far",
        "notes": "必选防滑磨砂地贴膜，按 100% 原始尺寸出图。",
        "credit_cost": 8,
    },
    {
        "id": "spec-table-a5-148x210",
        "kind": "table_card",
        "name": "桌面立牌 A5 148×210mm",
        "width_mm": 148,
        "height_mm": 210,
        "bleed_mm": 3,
        "safe_zones": {
            "top_mm": 12,
            "bottom_mm": 16,
            "left_mm": 12,
            "right_mm": 12,
            "desc": "底部避让 16mm 夹槽区",
        },
        "min_dpi": 200,
        "viewing_distance": "close",
        "notes": "近看精印物料，配图建议 ≥200 DPI。",
        "credit_cost": 4,
    },
    *paper_specs(),
]

_FONT_CACHE = {}


def _ttfont(path):
    key = str(path)
    if key not in _FONT_CACHE:
        f = TTFont(key)
        _FONT_CACHE[key] = (f, f.getGlyphSet(), f.getBestCmap(), f["head"].unitsPerEm)
    return _FONT_CACHE[key]


def seed_specs(c):
    for s in DEFAULT_SPECS:
        c.execute(
            """INSERT OR IGNORE INTO material_spec(
                id, kind, name, width_mm, height_mm, bleed_mm, safe_zones,
                min_dpi, viewing_distance, notes, credit_cost, active
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,1)""",
            (
                s["id"],
                s["kind"],
                s["name"],
                s["width_mm"],
                s["height_mm"],
                s["bleed_mm"],
                dump(s["safe_zones"]),
                s["min_dpi"],
                s["viewing_distance"],
                s["notes"],
                s["credit_cost"],
            ),
        )


def list_specs(c):
    rows = c.execute(
        "SELECT * FROM material_spec WHERE active=1 ORDER BY rowid"
    ).fetchall()
    return [
        {
            "id": r["id"],
            "kind": r["kind"],
            "name": r["name"],
            "widthMm": r["width_mm"],
            "heightMm": r["height_mm"],
            "bleedMm": r["bleed_mm"],
            "safeZones": json.loads(r["safe_zones"]),
            "minDpi": r["min_dpi"],
            "minHeightMm": 50 if r["kind"] in PAPER_FORMATS else 100,
            "viewingDistance": r["viewing_distance"],
            "notes": r["notes"],
            "creditCost": r["credit_cost"],
        }
        for r in rows
    ]


def get_spec(c, kind_or_id):
    row = c.execute(
        "SELECT * FROM material_spec WHERE (id=? OR kind=?) AND active=1 ORDER BY rowid LIMIT 1",
        (kind_or_id, kind_or_id),
    ).fetchone()
    if not row:
        return None
    return {
        "id": row["id"],
        "kind": row["kind"],
        "name": row["name"],
        "widthMm": row["width_mm"],
        "heightMm": row["height_mm"],
        "bleedMm": row["bleed_mm"],
        "safeZones": json.loads(row["safe_zones"]),
        "minDpi": row["min_dpi"],
        "viewingDistance": row["viewing_distance"],
        "notes": row["notes"],
        "creditCost": row["credit_cost"],
    }


def _mm(v):
    return v * PT_PER_MM


def _rgb_ops(rgb, stroke=False):
    r, g, b = (c / 255.0 for c in rgb)
    return f"{r:.4f} {g:.4f} {b:.4f} {'RG' if stroke else 'rg'}"


def _quad_to_cubic(p0, p1, p2):
    c1 = (p0[0] + 2.0 / 3.0 * (p1[0] - p0[0]), p0[1] + 2.0 / 3.0 * (p1[1] - p0[1]))
    c2 = (p2[0] + 2.0 / 3.0 * (p1[0] - p2[0]), p2[1] + 2.0 / 3.0 * (p1[1] - p2[1]))
    return c1, c2, p2


def _glyph_pdf_path(glyph_set, cmap, upm, char, x_pt, y_pt, size_pt):
    gname = cmap.get(ord(char))
    if not gname or gname not in glyph_set:
        return "", size_pt * 0.52
    glyph = glyph_set[gname]
    advance = (glyph.width / upm) * size_pt
    # Composite glyphs include the decimal point in the track's distance labels.
    pen = DecomposingRecordingPen(glyph_set)
    glyph.draw(pen)
    if not pen.value:
        return "", advance
    scale = size_pt / upm
    ops = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)

    def tx(pt):
        return x_pt + pt[0] * scale, y_pt + pt[1] * scale

    for cmd, pts in pen.value:
        if cmd == "moveTo":
            p = tx(pts[0])
            ops.append(f"{p[0]:.2f} {p[1]:.2f} m")
            cur = start = p
        elif cmd == "lineTo":
            p = tx(pts[0])
            ops.append(f"{p[0]:.2f} {p[1]:.2f} l")
            cur = p
        elif cmd == "curveTo":
            if len(pts) == 3:
                p1, p2, p3 = tx(pts[0]), tx(pts[1]), tx(pts[2])
                ops.append(
                    f"{p1[0]:.2f} {p1[1]:.2f} {p2[0]:.2f} {p2[1]:.2f} {p3[0]:.2f} {p3[1]:.2f} c"
                )
                cur = p3
        elif cmd == "qCurveTo":
            qpts = [tx(p) for p in pts]
            if len(qpts) == 1:
                ops.append(f"{qpts[0][0]:.2f} {qpts[0][1]:.2f} l")
                cur = qpts[0]
            else:
                for i in range(len(qpts) - 1):
                    ctrl = qpts[i]
                    if i < len(qpts) - 2:
                        nxt = (
                            (ctrl[0] + qpts[i + 1][0]) / 2.0,
                            (ctrl[1] + qpts[i + 1][1]) / 2.0,
                        )
                    else:
                        nxt = qpts[i + 1]
                    c1, c2, end = _quad_to_cubic(cur, ctrl, nxt)
                    ops.append(
                        f"{c1[0]:.2f} {c1[1]:.2f} {c2[0]:.2f} {c2[1]:.2f} {end[0]:.2f} {end[1]:.2f} c"
                    )
                    cur = end
        elif cmd in ("closePath", "endPath"):
            ops.append("h")
            cur = start
    if ops:
        ops.append("f")
    return "\n".join(ops), advance


NO_LINE_START = set("，。、；：！？）】》」』”’℃.,;:!?)")
NO_LINE_END = set("（【《「『“‘([{<")
_WRAP_TOKENS = re.compile(
    r"[¥￥$]?\d+(?:[.,:\-–~]\d+)*(?:\s*(?:%|％|℃|°C|°F|元|折|ml|mL|L|kg|g|cm|mm|分钟|小时|秒|天|杯|份|位|人|次))?(?:\s*[/／]\s*(?:杯|份|位|人|件|套|瓶|盒|袋|斤|两|次|单|张|支|只|颗|个|晚|天|小时|kg|g|ml|mL|L))?|[A-Za-z]+(?:['’-][A-Za-z]+)*|."
)


def _pdf_text_outlined(
    ops,
    text,
    x_mm,
    baseline_y_mm,
    size_mm,
    rgb,
    font_path=SANS_FONT_PATH,
):
    if not text:
        return
    _, gs, cmap, upm = _ttfont(font_path)
    ops.append(_rgb_ops(rgb, stroke=False))
    cx = _mm(x_mm)
    by = _mm(baseline_y_mm)
    sp = _mm(size_mm)
    for ch in text:
        path_str, adv = _glyph_pdf_path(gs, cmap, upm, ch, cx, by, sp)
        if path_str:
            ops.append(path_str)
        cx += adv


def _pdf_rect(ops, x_mm, y_mm, w_mm, h_mm, fill_rgb=None, stroke_rgb=None, line_mm=0.5):
    if fill_rgb is not None:
        ops.append(_rgb_ops(fill_rgb, stroke=False))
    if stroke_rgb is not None:
        ops.append(_rgb_ops(stroke_rgb, stroke=True))
        ops.append(f"{_mm(line_mm):.2f} w")
    op = (
        "B"
        if (fill_rgb is not None and stroke_rgb is not None)
        else ("f" if fill_rgb is not None else "S")
    )
    ops.append(
        f"{_mm(x_mm):.2f} {_mm(y_mm):.2f} {_mm(w_mm):.2f} {_mm(h_mm):.2f} re {op}"
    )


def _pdf_poly(ops, pts_mm, fill_rgb=None, stroke_rgb=None, line_mm=0.5):
    if not pts_mm:
        return
    if fill_rgb is not None:
        ops.append(_rgb_ops(fill_rgb, stroke=False))
    if stroke_rgb is not None:
        ops.append(_rgb_ops(stroke_rgb, stroke=True))
        ops.append(f"{_mm(line_mm):.2f} w")
    parts = [f"{_mm(pts_mm[0][0]):.2f} {_mm(pts_mm[0][1]):.2f} m"]
    for x, y in pts_mm[1:]:
        parts.append(f"{_mm(x):.2f} {_mm(y):.2f} l")
    parts.append("h")
    op = (
        "B"
        if (fill_rgb is not None and stroke_rgb is not None)
        else ("f" if fill_rgb is not None else "S")
    )
    parts.append(op)
    ops.append(" ".join(parts))


def _pdf_line(ops, x1_mm, y1_mm, x2_mm, y2_mm, stroke_rgb, line_mm=0.5):
    ops.append(_rgb_ops(stroke_rgb, stroke=True))
    ops.append(f"{_mm(line_mm):.2f} w")
    ops.append(
        f"{_mm(x1_mm):.2f} {_mm(y1_mm):.2f} m {_mm(x2_mm):.2f} {_mm(y2_mm):.2f} l S"
    )


def _encode_pdf_utf16(text):
    raw = b"\xfe\xff" + (text or "").encode("utf-16-be")
    return "<" + raw.hex() + ">"


def _build_pdf_bytes(
    page_w_mm, page_h_mm, bleed_mm, stream_ops, metadata, image_xobjects=None
):
    """Assemble ISO PDF 1.4 with MediaBox, BleedBox, TrimBox, and optional Image XObjects."""
    pw, ph = _mm(page_w_mm), _mm(page_h_mm)
    bl = _mm(bleed_mm)
    trim = f"[{bl:.2f} {bl:.2f} {pw - bl:.2f} {ph - bl:.2f}]"
    media = f"[0 0 {pw:.2f} {ph:.2f}]"
    content = ("\n".join(stream_ops) + "\n").encode("ascii")
    compressed = zlib.compress(content, level=6)

    images = image_xobjects or []
    xobj_entries = " ".join(f"/{name} {6 + idx} 0 R" for idx, (name, _, _, _) in enumerate(images))
    xobj_res = f" /XObject << {xobj_entries} >>" if xobj_entries else ""

    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R "
            f"/MediaBox {media} /BleedBox {media} /TrimBox {trim} "
            f"/Resources <<{xobj_res} >> /Contents 4 0 R >>"
        ).encode("ascii"),
        f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
        + compressed
        + b"\nendstream",
        (
            f"<< /Title {_encode_pdf_utf16(metadata.get('title', ''))} "
            f"/Subject {_encode_pdf_utf16(metadata.get('subject', ''))} "
            f"/Keywords {_encode_pdf_utf16(metadata.get('keywords', ''))} "
            f"/Creator {_encode_pdf_utf16('搭两把手 Commercial Print Engine V5.3')} >>"
        ).encode("ascii"),
    ]
    for _, iw, ih, jpeg_bytes in images:
        objs.append(
            f"<< /Type /XObject /Subtype /Image /Width {iw} /Height {ih} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg_bytes)} >>\nstream\n".encode("ascii")
            + jpeg_bytes
            + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 5 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def _generate_qr_matrix(url):
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    return qr.get_matrix()


def _verify_qr_decode(matrix, expected_url):
    scale = 10
    n = len(matrix)
    img = np.full((n * scale, n * scale), 255, dtype=np.uint8)
    for r, row in enumerate(matrix):
        for c, val in enumerate(row):
            if val:
                img[r * scale : (r + 1) * scale, c * scale : (c + 1) * scale] = 0
    detector = cv2.QRCodeDetector()
    decoded, _, _ = detector.detectAndDecode(img)
    return decoded == expected_url, decoded


def parse_floor_tiers(raw_tiers, height_mm, start_line_mm):
    defaults = [
        {"meters": 1.5, "label": "1.5m"},
        {"meters": 1.8, "label": "1.8m"},
        {"meters": 2.0, "label": "2.0m"},
    ]
    max_m = (height_mm - start_line_mm - 150) / 1000
    if raw_tiers in (None, []):
        tiers = [t for t in defaults if t["meters"] <= max_m]
        if not tiers and max_m >= 0.5:
            tiers = [{"meters": m, "label": f"{m:.1f}m"} for m in (0.5, 1.0) if m <= max_m]
        if not tiers:
            raise ValueError("地贴高度不足以排入起跳线和刻度，请调高成品尺寸。")
        return tiers
    if not isinstance(raw_tiers, list) or len(raw_tiers) > 5:
        raise ValueError("跳远地贴最多支持 5 个距离标记。")
    tiers = []
    for item in raw_tiers:
        try:
            m = float(item["meters"])
        except (TypeError, KeyError, ValueError):
            raise ValueError("请填写有效的地贴距离。") from None
        if not 0.3 <= m <= max_m or m != round(m, 2):
            raise ValueError("距离超出地贴可印范围或精度不足，请调整高度或按厘米填写距离。")
        label = str(item.get("label") or "").strip() or f"{m:g}m"
        tiers.append({"meters": m, "label": label})
    tiers.sort(key=lambda t: t["meters"])
    if any(round((b["meters"] - a["meters"]) * 1000) < 70 for a, b in zip(tiers, tiers[1:])):
        raise ValueError("距离标记会互相遮挡，请至少相隔 7 厘米。")
    return tiers


MATERIAL_STYLES = [
    {"id": "editorial", "label": "高级质感风", "desc": "深底撞色，高级耐看"},
    {"id": "promo_bright", "label": "醒目促销风", "desc": "大字高对比，路过一眼看到"},
    {"id": "clean_paper", "label": "干净纸感风", "desc": "米白留白，清爽不土气"},
]
VALID_STYLE_IDS = {s["id"] for s in MATERIAL_STYLES}


def decode_qr_image(image_path):
    """Decode an uploaded WeChat / shop QR screenshot via OpenCV.
    If it decodes to an http(s) URL we re-render crisp vector QR; otherwise allow lossless original embed."""
    p = Path(image_path)
    if not p.is_file():
        raise ValueError("找不到上传的二维码图片。")
    arr = np.fromfile(str(p), dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法读取二维码图片，请换一张清晰截图。")
    detector = cv2.QRCodeDetector()
    decoded, _, _ = detector.detectAndDecode(img)
    decoded = (decoded or "").strip()
    if decoded and re.match(r"^https?://\S{4,400}$", decoded):
        return {
            "decoded": True,
            "url": decoded,
            "canEmbedOriginal": True,
            "message": "已自动识别二维码链接，将生成矢量超清二维码。",
        }
    return {
        "decoded": False,
        "url": "",
        "canEmbedOriginal": True,
        "message": "已保存您的二维码原图，将原样高清嵌入物料（建议印前试扫一次）。",
    }


def _prepare_qr_plate(qr_asset_path, size_px=560):
    with Image.open(qr_asset_path) as raw:
        im = raw.convert("RGB")
        w, h = im.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        im = im.crop((left, top, left + side, top + side))
        im = im.resize((size_px, size_px), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=95)
    return im, buf.getvalue()


def preflight_material(spec, params, asset_path=None, qr_asset_path=None):
    """Validate physical dimensions, safe zones, QR target/screenshot, and honest raster DPI before quoting."""
    kind = spec["kind"]
    width_mm = int(params.get("widthMm") or spec["widthMm"])
    height_mm = int(params.get("heightMm") or spec["heightMm"])
    bleed_mm = int(params.get("bleedMm") if params.get("bleedMm") is not None else spec["bleedMm"])
    style = (params.get("style") or "editorial").strip()
    if style not in VALID_STYLE_IDS:
        style = "editorial"
    min_height = 50 if kind in PAPER_FORMATS else 100
    if not (80 <= width_mm <= 3000 and min_height <= height_mm <= 5000):
        raise ValueError(f"成品物理尺寸需在 80–3000mm（宽）× {min_height}–5000mm（高）范围内。")
    if not (0 <= bleed_mm <= 20):
        raise ValueError("出血尺寸需在 0–20mm 范围内。")

    title = (params.get("title") or "").strip()
    if not title or len(title) > 40:
        raise ValueError("请填写物料主标题（1–40 字）。")
    subtitle = (params.get("subtitle") or "").strip()
    details = (params.get("details") or "").strip()
    if len(subtitle) > 80 or len(details) > 240:
        raise ValueError("副标题最多 80 字，正文最多 240 字。请缩短后再预览，避免遗漏条件。")
    qr_url = (params.get("qrUrl") or "").strip()
    qr_mode = "none"
    if qr_url:
        if not re.match(r"^https?://\S{4,400}$", qr_url):
            raise ValueError("二维码目标链接必须是以 http:// 或 https:// 开头的真实网址。")
        qr_mode = "vector_url"
    elif qr_asset_path and Path(qr_asset_path).is_file():
        dec = decode_qr_image(qr_asset_path)
        if dec["decoded"] and dec["url"]:
            qr_url = dec["url"]
            qr_mode = "vector_decoded"
        else:
            qr_mode = "embedded_image"

    if kind == "floor_sticker" and qr_mode != "none":
        raise ValueError("跳远地贴无法排入二维码，请移除二维码或改用展板。")

    safe = dict(spec["safeZones"])
    top_mm = min(safe.get("top_mm", 25), max(10, int(height_mm * 0.08)))
    bottom_mm = min(safe.get("bottom_mm", 25), max(12, int(height_mm * 0.12)))
    if kind == "rollup" and height_mm >= 1200:
        bottom_mm = max(bottom_mm, 180)
    left_mm = min(safe.get("left_mm", 25), max(10, int(width_mm * 0.1)))
    right_mm = min(safe.get("right_mm", 25), max(10, int(width_mm * 0.1)))
    content_w = width_mm - left_mm - right_mm
    content_h = height_mm - top_mm - bottom_mm
    if content_w < 40 or content_h < (34 if kind in PAPER_FORMATS else 50):
        raise ValueError("扣除安全边距后排版区过小，请调大尺寸。")

    warnings = []
    effective_dpi = None
    image_ok = True
    source = "typographic"
    if asset_path and kind != "floor_sticker":
        with Image.open(asset_path) as im:
            iw, ih = im.size
            if "A" in im.getbands():
                bounds = im.getchannel("A").getbbox()
                if not bounds:
                    raise ValueError("抠图主体为空，请使用原图。")
                iw, ih = bounds[2] - bounds[0], bounds[3] - bounds[1]
                source = "cutout"
            else:
                source = "original"
        if kind in PAPER_FORMATS:
            box_w_mm, box_h_mm = paper_goods.photo_area(dict(width=content_w, height=content_h), kind)
        else:
            footer = paper_goods.display_footer(content_w, content_h, details, qr_mode != "none")
            box_w_mm, box_h_mm = paper_goods.display_photo_area(content_w, content_h, footer)
        scale = min(box_w_mm / max(1, iw), box_h_mm / max(1, ih))
        placed_w_mm = iw * scale
        placed_h_mm = ih * scale
        effective_dpi = round(min(iw / (placed_w_mm / 25.4), ih / (placed_h_mm / 25.4)), 1)
        if effective_dpi < spec["minDpi"]:
            image_ok = False
            warnings.append(
                f"原图在该尺寸下有效分辨率 {effective_dpi} DPI，低于建议值 {spec['minDpi']} DPI，建议换高清图。"
            )

    if kind == "floor_sticker" and height_mm < 1800:
        warnings.append("地贴高度低于 1800mm，建议 2400–2500mm 覆盖 2.0m 刻度。")

    copy = "\n".join([title, subtitle, details])
    if kind == "business_card" and re.search("预约|订座|预订", copy) and not (
        qr_mode != "none" or re.search(
            r"(?:\d[ -]?){7,13}|(?:微信|公众号|小程序|邮箱|地址)[：:]\s*\S{2,}|(?:前台|店内|现场|柜台|私信|到店).{0,6}(?:登记|预约|预订|订座)|https?://\S+", copy
        )
    ):
        raise ValueError("预约名片缺少预约方式。请补充公开电话、二维码，或写明到店如何预约。")
    if kind not in PAPER_FORMATS and kind != "floor_sticker" and not asset_path:
        warnings.append("当前是纯文字排版。需要展示实物时，请上传本店原图。")
    if asset_path and not image_ok:
        source = "typographic"
        warnings.append("原图清晰度不足，当前预览未使用这张图。")
    return {
        "kind": kind,
        "specName": spec["name"],
        "style": style,
        "styles": MATERIAL_STYLES,
        "brandKit": params.get("brandKit") or {},
        "widthMm": width_mm,
        "heightMm": height_mm,
        "bleedMm": bleed_mm,
        "mediaWidthMm": width_mm + 2 * bleed_mm,
        "mediaHeightMm": height_mm + 2 * bleed_mm,
        "safeBoxMm": {
            "left": left_mm,
            "right": right_mm,
            "top": top_mm,
            "bottom": bottom_mm,
            "width": content_w,
            "height": content_h,
            "cornerGrommetMm": safe.get("corner_grommet_mm", 0),
            "startLineMm": safe.get("start_line_mm", 250) if kind == "floor_sticker" else 0,
        },
        "minDpi": spec["minDpi"],
        "effectiveDpi": effective_dpi,
        "imageResolutionOk": image_ok,
        "artDirection": source,
        "sourceLabel": {"original": "商家原图 · 印刷排版", "cutout": "原图抠图 · 印刷排版",
                        "typographic": "纯文字排版"}[source],
        "colorSpace": "sRGB 制作版 PDF（待广告店转 CMYK）",
        "textMode": "文字已转曲（防缺字）",
        "qrUrl": qr_url,
        "qrMode": qr_mode,
        "warnings": warnings,
        "printShopNotes": spec["notes"],
        "title": title,
        "subtitle": subtitle,
        "details": details,
        "tiers": parse_floor_tiers(params.get("tiers"), height_mm, safe.get("start_line_mm", 250))
        if kind == "floor_sticker"
        else [],
    }


def _pil_font(path, size_px):
    try:
        return ImageFont.truetype(str(path), max(10, int(size_px)))
    except OSError:
        return ImageFont.load_default()


def generate_material(tenant, spec, params, asset_path=None, qr_asset_path=None, *, material_id=None):
    """Produce art-directed physical-size vector PDF, mobile preview PNG, and safe-zone guide PNG."""
    pf = preflight_material(spec, params, asset_path=asset_path, qr_asset_path=qr_asset_path)
    mid = material_id or ident()
    out_dir = DATA / tenant / "materials" / mid
    out_dir.mkdir(parents=True, exist_ok=True)

    kind = pf["kind"]
    w_mm, h_mm, bl = pf["widthMm"], pf["heightMm"], pf["bleedMm"]
    pw_mm, ph_mm = pf["mediaWidthMm"], pf["mediaHeightMm"]
    # Optional QR matrix (vector) OR embedded original QR screenshot
    qr_matrix = None
    qr_verified = None
    qr_pil = None
    if pf["qrUrl"]:
        qr_matrix = _generate_qr_matrix(pf["qrUrl"])
        qr_verified, _ = _verify_qr_decode(qr_matrix, pf["qrUrl"])
        if not qr_verified:
            raise ValueError("二维码生成后解码验证未通过，请核对目标链接。")
    elif pf.get("qrMode") == "embedded_image" and qr_asset_path and Path(qr_asset_path).is_file():
        qr_pil, _ = _prepare_qr_plate(qr_asset_path, size_px=560)
        qr_verified = False

    paper_image, ops, image_xobjects = paper_goods.compose(pf, asset_path, qr_matrix, qr_pil)

    # Crop marks in bleed margin
    if bl >= 2:
        mark_rgb = (150, 150, 150)
        m_len = max(1.5, bl - 0.8)
        for cx in (bl, bl + w_mm):
            _pdf_line(ops, cx, 0, cx, m_len, mark_rgb, 0.25)
            _pdf_line(ops, cx, ph_mm - m_len, cx, ph_mm, mark_rgb, 0.25)
        for cy in (bl, bl + h_mm):
            _pdf_line(ops, 0, cy, m_len, cy, mark_rgb, 0.25)
            _pdf_line(ops, pw_mm - m_len, cy, pw_mm, cy, mark_rgb, 0.25)

    pdf_bytes = _build_pdf_bytes(
        pw_mm,
        ph_mm,
        bl,
        ops,
        metadata={
            "title": f"{pf['specName']} - {pf['title']}",
            "subject": f"Trim {w_mm}x{h_mm}mm | Bleed {bl}mm | {pf['colorSpace']}",
            "keywords": f"{kind},{pf['artDirection']},{pf['title']}",
        },
        image_xobjects=image_xobjects,
    )
    pdf_path = out_dir / f"{kind}_{w_mm}x{h_mm}mm.pdf"
    pdf_path.write_bytes(pdf_bytes)

    preview_path = out_dir / "preview.png"
    guide_path = out_dir / "preview_guides.png"
    _save_guides(paper_image, pf, paper_image.width / pw_mm, preview_path, guide_path)

    report = {
        **pf,
        "safeZonePassed": True,
        "qrVerified": qr_verified,
        "calibrationChecks": pf.get("calibrationChecks", []),
        "pdfBytes": len(pdf_bytes),
        "mediaBoxPt": [0, 0, round(_mm(pw_mm), 2), round(_mm(ph_mm), 2)],
        "trimBoxPt": [round(_mm(bl), 2), round(_mm(bl), 2), round(_mm(bl + w_mm), 2), round(_mm(bl + h_mm), 2)],
        "readyForPrintShop": True,
        "pendingShopConfirmation": "实际材质、覆膜、打孔与 CMYK 转色以广告制作店为准。",
    }
    return {
        "id": mid,
        "pdfPath": str(pdf_path),
        "previewPath": str(preview_path),
        "guidePreviewPath": str(guide_path),
        "report": report,
    }


def _save_guides(im, pf, scale, preview_path, guide_path):
    w_mm, h_mm, bl = pf["widthMm"], pf["heightMm"], pf["bleedMm"]
    sb, kind = pf["safeBoxMm"], pf["kind"]
    def px(mm):
        return round(mm * scale)

    im.save(preview_path, format="PNG")
    guide = im.copy()
    gdraw = ImageDraw.Draw(guide)
    gdraw.rectangle([px(bl), px(bl), px(bl + w_mm), px(bl + h_mm)], outline=(30, 120, 210), width=2)
    gdraw.rectangle(
        [px(bl + sb["left"]), px(bl + sb["top"]), px(bl + w_mm - sb["right"]), px(bl + h_mm - sb["bottom"])],
        outline=(24, 180, 92),
        width=2,
    )
    if sb.get("cornerGrommetMm"):
        cg = sb["cornerGrommetMm"]
        for gx, gy in (
            (bl, bl),
            (bl + w_mm - cg, bl),
            (bl, bl + h_mm - cg),
            (bl + w_mm - cg, bl + h_mm - cg),
        ):
            gdraw.rectangle([px(gx), px(gy), px(gx + cg), px(gy + cg)], outline=(230, 50, 50), width=2)
    if kind == "rollup" and sb["bottom"] >= 150:
        gdraw.rectangle([px(bl), px(bl + h_mm - sb["bottom"]), px(bl + w_mm), px(bl + h_mm)], outline=(230, 50, 50), width=2)
    guide.save(guide_path, format="PNG")
    return im


def render_quote_preview_data_url(spec, params, asset_path=None, qr_asset_path=None):
    """Render a lightweight watermarked preview JPEG data URL BEFORE charging credits so merchants
    can inspect layout & switch styles with zero blind-box anxiety."""
    pf = preflight_material(spec, params, asset_path=asset_path, qr_asset_path=qr_asset_path)
    qr_matrix = _generate_qr_matrix(pf["qrUrl"]) if pf.get("qrUrl") else None
    qr_pil = None
    if not qr_matrix and pf.get("qrMode") == "embedded_image" and qr_asset_path and Path(qr_asset_path).is_file():
        qr_pil, _ = _prepare_qr_plate(qr_asset_path, size_px=360)

    im, _, _ = paper_goods.compose(pf, asset_path, qr_matrix, qr_pil)
    return _watermarked_preview(im, pf["kind"] == "floor_sticker")


def _watermarked_preview(im, floor=False):
    # A tall track shrunk to a normal print thumbnail makes even three short rules illegible.
    im.thumbnail((900, 2200) if floor else (420, 620), Image.Resampling.LANCZOS)
    w, h = im.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle([0, h // 2 - 17, w, h // 2 + 17], fill=(20, 24, 22, 138))
    watermark = "样稿预览 · 确认后导出高清矢量 PDF" if w >= 230 else "样稿预览"
    od.text((w // 2, h // 2), watermark, fill=(255, 250, 238, 235),
            font=_pil_font(SANS_FONT_PATH, 14), anchor="mm")
    combined = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
    buf = io.BytesIO()
    combined.save(buf, format="JPEG", quality=78)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


KNOWLEDGE_CARD_THEMES = {
    "cobalt": {
        "bg": (238, 244, 252),
        "card": (255, 255, 255),
        "accent": (29, 86, 216),
        "accentSoft": (215, 231, 255),
        "ink": (20, 33, 61),
        "muted": (82, 102, 134),
        "border": (196, 214, 240),
        "hl": (253, 224, 107, 145),
    },
    "coral": {
        "bg": (255, 242, 241),
        "card": (255, 255, 255),
        "accent": (214, 59, 89),
        "accentSoft": (253, 218, 226),
        "ink": (56, 24, 38),
        "muted": (128, 86, 102),
        "border": (238, 198, 208),
        "hl": (255, 224, 138, 145),
    },
    "violet": {
        "bg": (244, 241, 252),
        "card": (255, 255, 255),
        "accent": (92, 59, 201),
        "accentSoft": (226, 218, 252),
        "ink": (33, 25, 61),
        "muted": (104, 94, 136),
        "border": (210, 200, 238),
        "hl": (252, 228, 136, 145),
    },
    "citrus": {
        "bg": (254, 250, 233),
        "card": (255, 255, 255),
        "accent": (223, 79, 30),
        "accentSoft": (253, 228, 155),
        "ink": (47, 34, 22),
        "muted": (124, 102, 82),
        "border": (232, 218, 174),
        "hl": (195, 239, 240, 145),
    },
    "teal": {
        "bg": (237, 246, 247),
        "card": (255, 255, 255),
        "accent": (18, 107, 120),
        "accentSoft": (205, 233, 237),
        "ink": (21, 50, 56),
        "muted": (82, 114, 120),
        "border": (188, 218, 224),
        "hl": (253, 224, 124, 145),
    },
    "midnight": {
        "bg": (21, 30, 46),
        "card": (32, 45, 66),
        "accent": (255, 122, 69),
        "accentSoft": (255, 251, 240),
        "ink": (247, 244, 236),
        "muted": (176, 192, 214),
        "border": (62, 82, 112),
        "hl": (56, 94, 132, 155),
        "dark": True,
    },
    "paper": {
        "bg": (248, 244, 236),
        "card": (255, 255, 255),
        "accent": (24, 75, 50),
        "accentSoft": (232, 241, 236),
        "ink": (28, 32, 30),
        "muted": (106, 112, 108),
        "border": (228, 221, 208),
        "hl": (247, 223, 124, 140),
    },
    "warm": {
        "bg": (253, 243, 232),
        "card": (255, 253, 249),
        "accent": (186, 72, 36),
        "accentSoft": (252, 228, 210),
        "ink": (44, 28, 20),
        "muted": (126, 98, 86),
        "border": (236, 214, 194),
        "hl": (252, 224, 126, 145),
    },
    "slate": {
        "bg": (240, 245, 250),
        "card": (255, 255, 255),
        "accent": (36, 82, 142),
        "accentSoft": (222, 235, 250),
        "ink": (22, 34, 52),
        "muted": (92, 108, 128),
        "border": (208, 220, 236),
        "hl": (253, 224, 114, 145),
    },
}


def _resolve_card_theme(theme, headline, pain, profile):
    """Avoid locking every default card to beige+green; auto-match vibrant editorial worlds by topic."""
    if theme and theme != "paper" and theme in KNOWLEDGE_CARD_THEMES:
        return theme, KNOWLEDGE_CARD_THEMES[theme]
    from .knowledge_visuals import choose_color_world

    industry = ((profile or {}).get("industry") or "").strip()
    wid, _ = choose_color_world({"title": headline, "question": pain}, "illustration", industry=industry, kind="card")
    world_to_theme = {
        "cobalt_zine": "cobalt",
        "coral_pop": "coral",
        "midnight_cosmos": "midnight",
        "violet_studio": "violet",
        "sunlit_citrus": "citrus",
        "nordic_teal": "teal",
        "espresso_amber": "warm",
        "terracotta_film": "warm",
        "obsidian_gold": "midnight",
        "botanical_fresh": "paper",
    }
    picked = world_to_theme.get(wid, "cobalt")
    return picked, KNOWLEDGE_CARD_THEMES[picked]


def _wrap_px(text, font, max_w_px, max_lines=4):
    dummy = Image.new("RGB", (10, 10))
    d = ImageDraw.Draw(dummy)
    lines = []
    for para in (text or "").splitlines():
        para = para.strip()
        if not para:
            continue
        cur = ""
        for tok in _WRAP_TOKENS.findall(para):
            cand = cur + tok
            w = d.textbbox((0, 0), cand, font=font)[2]
            if not cur or w <= max_w_px:
                cur = cand
                continue
            if len(tok) == 1 and tok in NO_LINE_START and len(cur) > 1:
                prev_toks = _WRAP_TOKENS.findall(cur)
                last_len = len(prev_toks[-1]) if prev_toks else 1
                cut = len(cur) - last_len if len(cur) > last_len else len(cur) - 1
                while cut > 1 and cur[cut - 1] in NO_LINE_END:
                    cut -= 1
                lines.append(cur[:cut])
                cur = cur[cut:] + tok
            else:
                carry = ""
                while len(cur) > 1 and cur[-1] in NO_LINE_END:
                    carry = cur[-1] + carry
                    cur = cur[:-1]
                lines.append(cur)
                cur = carry + tok
            if len(lines) >= max_lines:
                return lines
        if cur:
            lines.append(cur)
            if len(lines) >= max_lines:
                return lines
    return lines


def _draw_sketch_art(im, subject, box, stroke_color=(36, 53, 47)):
    """Render an authored SVG hand-drawn line-art illustration at 2x anti-aliased quality."""
    from .sketch import illustrations

    shapes = illustrations().get(subject) or illustrations().get("notes") or []
    left, top, w, h = box
    iw, ih = max(2, round(w)), max(2, round(h))
    ss = 2
    canvas = Image.new("RGBA", (iw * ss, ih * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    scale = min((iw * ss) / 200.0, (ih * ss) / 150.0)
    ox = (iw * ss - scale * 200.0) / 2.0
    oy = (ih * ss - scale * 150.0) / 2.0
    line_w = max(2, round(2.25 * scale))
    for points, fill in shapes:
        pts = [(ox + a * scale, oy + b * scale) for a, b in points]
        if fill and fill != "none" and len(pts) >= 3:
            d.polygon(pts, fill=fill)
        if len(pts) >= 2:
            d.line(pts, fill=stroke_color, width=line_w, joint="curve")
    down = canvas.resize((iw, ih), Image.Resampling.LANCZOS)
    im.paste(down, (round(left), round(top)), down)


def _draw_highlighted_line(im, draw, x, y, text, font, fill, hl_rgba=(247, 223, 124, 138)):
    """Draw a text line with warm translucent highlighter swipes behind factual numbers & quotes."""
    from .sketch import HIGHLIGHT_TOKEN_RE

    matches = [m.span() for m in HIGHLIGHT_TOKEN_RE.finditer(text) if m.group(0).strip()]
    if matches:
        overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        for s0, s1 in matches:
            x0 = x + font.getlength(text[:s0])
            x1 = x + font.getlength(text[:s1])
            if x1 - x0 >= 10:
                ht = round(y + font.size * 0.42)
                hb = round(y + font.size * 1.12)
                od.rounded_rectangle((x0 - 3, ht, x1 + 3, hb), radius=5, fill=hl_rgba)
        im.paste(Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB"))
    draw.text((x, y), text, fill=fill, font=font)


def render_knowledge_card(tenant, card, profile=None, theme="paper"):
    """Render a crisp 900×1200 (3:4) illustrated '手绘干货知识卡' PNG across diverse
    editorial color worlds (light, vibrant pop, and midnight dark mode), with archival
    texture, 2x anti-aliased illustrations, tactile card shadows, and number highlights."""
    from .knowledge_visuals import _subject
    from . import studio_optics

    W, H = 900, 1200
    headline = (card.get("headline") or card.get("title") or "行家挑选指南").strip()
    pain = (card.get("painPoint") or card.get("audienceAngle") or "").strip()
    resolved_theme, pal = _resolve_card_theme(theme, headline, pain, profile)
    is_dark = bool(pal.get("dark"))
    pill_fg = (20, 27, 38) if is_dark else (255, 253, 248)
    art_ink = (28, 40, 52) if is_dark else pal["ink"]
    hl_rgba = pal.get("hl") or (247, 223, 124, 140)
    im = studio_optics.render_editorial_surface(
        (W, H), pal["bg"], accent_rgb=pal["accent"], seed_text=f"kcard-{headline}-{resolved_theme}", dark=is_dark
    )
    draw = ImageDraw.Draw(im)

    # Top thin editorial bar & subtle sketchbook border frame
    draw.rectangle([0, 0, W, 12], fill=pal["accent"])
    draw.rounded_rectangle([24, 28, W - 24, H - 24], radius=24, outline=pal["border"], width=2)

    pad = 58
    y = 58
    is_fictional = bool(card.get("isFictionalCase"))
    badge_text = "虚构情景示例 · 懂行手绘卡" if is_fictional else "行家干货 · 手绘图解"
    f_badge = _pil_font(SANS_FONT_PATH, 24)
    bw = round(f_badge.getlength(badge_text)) + 40
    draw.rounded_rectangle([pad, y, pad + bw, y + 46], radius=23, fill=pal["accent"])
    draw.text((pad + 20, y + 10), badge_text, fill=pill_fg, font=f_badge)

    industry_label = ((profile or {}).get("industry") or "").strip()
    if industry_label:
        f_ind = _pil_font(SANS_FONT_PATH, 23)
        iw_txt = round(f_ind.getlength(industry_label))
        draw.text((W - pad - iw_txt, y + 11), industry_label, fill=pal["muted"], font=f_ind)

    # Headline (left) + 2x Anti-Aliased Hero Illustration Vignette (right)
    y += 70
    hero_w, hero_h = 204, 160
    hero_x = W - pad - hero_w
    hero_y = y - 6

    sh_col = (10, 14, 22) if is_dark else pal["border"]
    draw.rounded_rectangle([hero_x + 4, hero_y + 6, hero_x + hero_w + 4, hero_y + hero_h + 6], radius=22, fill=sh_col)
    draw.rounded_rectangle(
        [hero_x, hero_y, hero_x + hero_w, hero_y + hero_h],
        radius=22,
        fill=pal["accentSoft"],
        outline=pal["border"],
        width=2,
    )
    draw.ellipse([hero_x + 22, hero_y + 10, hero_x + hero_w - 22, hero_y + hero_h - 10], fill=(255, 253, 248))
    hero_subject = _subject(headline, pain, "guide")
    _draw_sketch_art(im, hero_subject, (hero_x + 12, hero_y + 10, hero_w - 24, hero_h - 20), art_ink)

    title_max_w = hero_x - pad - 24
    f_title = _pil_font(SERIF_FONT_PATH, 45)
    title_lines = _wrap_px(headline, f_title, title_max_w, max_lines=3)
    if len(title_lines) == 2 and len(title_lines[1]) <= 2:
        title_lines = _wrap_px(headline, f_title, round(title_max_w * 0.80), max_lines=3)
    ty = y
    for ln in title_lines:
        draw.text((pad, ty), ln, fill=pal["ink"], font=f_title)
        ty += 58

    if pain:
        ty += 8
        f_sub = _pil_font(SANS_FONT_PATH, 24)
        sub_lines = _wrap_px(pain, f_sub, title_max_w, max_lines=2)
        if len(sub_lines) == 2 and len(sub_lines[1]) <= 2:
            sub_lines = _wrap_px(pain, f_sub, round(title_max_w * 0.84), max_lines=2)
        for ln in sub_lines:
            draw.text((pad, ty), ln, fill=pal["muted"], font=f_sub)
            ty += 34

    y = max(ty + 22, hero_y + hero_h + 26)
    cx = pad
    while cx < W - pad:
        draw.line([(cx, y), (min(W - pad, cx + 10), y)], fill=pal["accent"], width=2)
        cx += 18
    y += 26

    points = card.get("keyPoints") or []
    if not points and card.get("socialPost"):
        points = [s.strip() for s in re.split(r"(?<=[。！？])", card["socialPost"]) if s.strip()][:3]
    points = [str(p).strip() for p in points if str(p).strip()][:3]

    f_num = _pil_font(NUM_FONT_PATH, 32)
    f_pt = _pil_font(SANS_FONT_PATH, 27)
    card_w = W - 2 * pad
    art_w = 148
    fallback_pool = ("lens", "timer", "cup", "notes", "compare", "tag", "leaf")
    used_subjects = {hero_subject}
    for idx, pt in enumerate(points):
        pt_subject = _subject(pt, "", "")
        if not pt_subject or pt_subject in used_subjects:
            pt_subject = next((s for s in fallback_pool if s not in used_subjects), fallback_pool[idx % len(fallback_pool)])
        used_subjects.add(pt_subject)

        text_max_w = card_w - 96 - art_w - 30
        lines = _wrap_px(pt, f_pt, text_max_w, max_lines=4)
        box_h = max(160, 44 + len(lines) * 40)
        if y + box_h > H - 150:
            break
        draw.rounded_rectangle([pad + 4, y + 6, W - pad + 4, y + box_h + 6], radius=22, fill=sh_col)
        draw.rounded_rectangle([pad, y, W - pad, y + box_h], radius=22, fill=pal["card"], outline=pal["border"], width=2)
        draw.rounded_rectangle([pad, y + 18, pad + 7, y + box_h - 18], radius=4, fill=pal["accent"])
        draw.ellipse([pad + 22, y + 26, pad + 72, y + 76], fill=pal["accent"])
        draw.text((pad + 47, y + 51), f"0{idx + 1}", fill=pill_fg, font=f_num, anchor="mm")

        pty = y + 24
        for ln in lines:
            _draw_highlighted_line(im, draw, pad + 90, pty, ln, f_pt, pal["ink"], hl_rgba=hl_rgba)
            pty += 40

        ax = W - pad - art_w - 16
        ay = y + 16
        ah = box_h - 32
        rad_s = min(art_w, ah) - 8
        cx_s = ax + (art_w - rad_s) // 2
        cy_s = ay + (ah - rad_s) // 2
        draw.ellipse([cx_s, cy_s, cx_s + rad_s, cy_s + rad_s], fill=pal["accentSoft"])
        _draw_sketch_art(im, pt_subject, (ax + 8, ay + 6, art_w - 16, ah - 12), art_ink)
        y += box_h + 22

    footer_y = H - 134
    cx = pad
    while cx < W - pad:
        draw.line([(cx, footer_y), (min(W - pad, cx + 8), footer_y)], fill=pal["border"], width=2)
        cx += 15
    notice = (card.get("complianceNotice") or "").strip() if card.get("riskLevel") in ("L2", "L3") else ""
    if not notice:
        shop = ((profile or {}).get("name") or "").strip()
        notice = f"整理分享：{shop} · 有疑问随时私信聊" if shop else "觉得有用欢迎收藏转发，有疑问随时私信聊"
    f_foot = _pil_font(SANS_FONT_PATH, 23)
    fy = footer_y + 20
    for ln in _wrap_px(notice, f_foot, W - 2 * pad, max_lines=2):
        draw.text((pad, fy), ln, fill=pal["muted"], font=f_foot)
        fy += 34

    cid = ident()
    out_dir = DATA / tenant / "knowledge_cards"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{cid}.png"
    im.save(out_path, format="PNG")
    return {
        "id": cid,
        "path": str(out_path),
        "imageUrl": f"/api/agent/knowledge-cards/{cid}",
        "theme": resolved_theme,
        "format": "knowledge_card",
        "formatLabel": "手绘干货卡",
        "width": W,
        "height": H,
        "headline": headline,
    }
