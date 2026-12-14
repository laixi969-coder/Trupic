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
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .store import DATA, dump, ident
from .material_formats import PAPER_FORMATS, paper_specs
from . import paper_goods

PT_PER_MM = 72.0 / 25.4
ROOT_DIR = Path(__file__).resolve().parent
FONTS_DIR = ROOT_DIR / "fonts"
SCENES_DIR = ROOT_DIR / "scenes"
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
    pen = RecordingPen()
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


def _measure_text_mm(text, font_path, size_mm):
    _, gs, cmap, upm = _ttfont(font_path)
    total = 0.0
    for ch in text:
        gname = cmap.get(ord(ch))
        if gname and gname in gs:
            total += (gs[gname].width / upm) * size_mm
        else:
            total += size_mm * 0.52
    return total


NO_LINE_START = set("，。、；：！？）】》」』.,;:!?)")


def _wrap_text_mm(text, font_path, size_mm, max_w_mm, max_lines=4):
    lines = []
    for para in (text or "").splitlines():
        para = para.strip()
        if not para:
            continue
        cur = ""
        for ch in para:
            cand = cur + ch
            if cur and _measure_text_mm(cand, font_path, size_mm) > max_w_mm and ch not in NO_LINE_START:
                lines.append(cur)
                cur = ch
                if len(lines) >= max_lines:
                    return lines
            else:
                cur = cand
        if cur:
            lines.append(cur)
            if len(lines) >= max_lines:
                return lines
    return lines


def _pdf_text_outlined(
    ops,
    text,
    x_mm,
    baseline_y_mm,
    size_mm,
    rgb,
    font_path=SANS_FONT_PATH,
    align="left",
    box_w_mm=0,
):
    if not text:
        return
    _, gs, cmap, upm = _ttfont(font_path)
    width_mm = _measure_text_mm(text, font_path, size_mm)
    if align == "center" and box_w_mm:
        start_mm = x_mm + max(0.0, (box_w_mm - width_mm) / 2.0)
    elif align == "right" and box_w_mm:
        start_mm = x_mm + max(0.0, box_w_mm - width_mm)
    else:
        start_mm = x_mm
    ops.append(_rgb_ops(rgb, stroke=False))
    cx = _mm(start_mm)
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
            f"/Creator {_encode_pdf_utf16('Minipro Commercial Print Engine V5.3')} >>"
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
        {"meters": 1.5, "label": "1.5m · 9折"},
        {"meters": 1.8, "label": "1.8m · 8.5折"},
        {"meters": 2.0, "label": "2.0m · 7.8折"},
    ]
    tiers = []
    if isinstance(raw_tiers, list) and raw_tiers:
        for item in raw_tiers[:5]:
            if isinstance(item, dict) and item.get("meters"):
                m = float(item["meters"])
                if 0.3 <= m <= (height_mm - start_line_mm - 120) / 1000.0:
                    tiers.append(
                        {
                            "meters": round(m, 2),
                            "label": str(item.get("label") or f"{m:.1f}m")[:24],
                        }
                    )
    if not tiers:
        max_m = (height_mm - start_line_mm - 120) / 1000.0
        tiers = [t for t in defaults if t["meters"] <= max_m]
        if not tiers:
            m1 = round(max(0.5, max_m * 0.6), 2)
            m2 = round(max(0.8, max_m * 0.9), 2)
            tiers = [
                {"meters": m1, "label": f"{m1:.1f}m 达标"},
                {"meters": m2, "label": f"{m2:.1f}m 最高档"},
            ]
    tiers.sort(key=lambda t: t["meters"])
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


def _art_direction(title, subtitle, details, kind, style="editorial"):
    """Select commercial art direction (palette, typography personality, scene visual, hero hook)."""
    combined = f"{title} {subtitle} {details}"
    style = style if style in VALID_STYLE_IDS else "editorial"
    # Extract oversized promotional numeral/offer hook (e.g. 7.8折, 29.9元, 满100减30, 免费试喝)
    hook_num = ""
    hook_unit = ""
    hook_kicker = "限时门店活动"
    if m := re.search(r"(\d+(?:\.\d+)?)\s*(折)", combined):
        hook_num, hook_unit = m.group(1), m.group(2)
        hook_kicker = "最高享"
    elif m := re.search(r"[¥￥]?\s*(\d+(?:\.\d+)?)\s*(元|块)", combined):
        hook_num, hook_unit = m.group(1), m.group(2)
        hook_kicker = "到店特惠"
    elif m := re.search(r"立减\s*(\d+(?:\.\d+)?)\s*(元)?", combined):
        hook_num, hook_unit = "-" + m.group(1), "元"
        hook_kicker = "进店立减"
    elif "免费" in combined:
        hook_num, hook_unit = "0", "元体验"
        hook_kicker = "进店福利"

    if re.search(r"火锅|牛油|麻辣|烧烤|串串|餐饮|肥牛|毛肚|跳远", combined):
        base = {
            "theme": "food-promo",
            "titleFont": SANS_FONT_PATH,
            "bg": (28, 16, 14),
            "panel": (42, 20, 17),
            "card": (253, 246, 232),
            "primary": (208, 46, 30),
            "accent": (244, 184, 58),
            "ink": (34, 22, 18),
            "lightInk": (255, 250, 240),
            "scene": SCENES_DIR / "hotpot.webp",
            "tag": "热辣到店 · 互动福利",
            "hookNum": hook_num,
            "hookUnit": hook_unit,
            "hookKicker": hook_kicker,
        }
    elif re.search(r"茶|普洱|熟普|生普|抹茶|品鉴|茶馆", combined):
        base = {
            "theme": "tea-editorial",
            "titleFont": SERIF_FONT_PATH,
            "bg": (23, 44, 34),
            "panel": (30, 56, 43),
            "card": (248, 245, 236),
            "primary": (26, 66, 46),
            "accent": (198, 148, 72),
            "ink": (26, 44, 34),
            "lightInk": (250, 247, 238),
            "scene": SCENES_DIR / "matcha-campaign.webp",
            "tag": "当季好茶 · 到店品鉴",
            "hookNum": hook_num,
            "hookUnit": hook_unit,
            "hookKicker": hook_kicker,
        }
    elif re.search(r"按摩|推拿|针灸|养生|美容|护肤|肩颈|美业|理疗", combined):
        base = {
            "theme": "wellness-calm",
            "titleFont": SERIF_FONT_PATH,
            "bg": (44, 38, 34),
            "panel": (60, 50, 44),
            "card": (250, 247, 242),
            "primary": (146, 98, 72),
            "accent": (218, 172, 114),
            "ink": (46, 38, 34),
            "lightInk": (252, 248, 242),
            "scene": SCENES_DIR / "beauty.webp",
            "tag": "身心舒缓 · 专属礼遇",
            "hookNum": hook_num,
            "hookUnit": hook_unit,
            "hookKicker": hook_kicker,
        }
    else:
        base = {
            "theme": "modern-retail",
            "titleFont": SANS_FONT_PATH,
            "bg": (20, 46, 35),
            "panel": (28, 60, 46),
            "card": (249, 247, 240),
            "primary": (24, 68, 48),
            "accent": (222, 92, 42),
            "ink": (24, 42, 33),
            "lightInk": (252, 250, 244),
            "scene": SCENES_DIR / "retail.webp",
            "tag": "门店精选 · 到店礼遇",
            "hookNum": hook_num,
            "hookUnit": hook_unit,
            "hookKicker": hook_kicker,
        }

    if style == "promo_bright":
        base.update(
            {
                "theme": base["theme"] + "-promo",
                "style": "promo_bright",
                "titleFont": SANS_FONT_PATH,
                "bg": (196, 34, 24),
                "panel": (154, 24, 18),
                "card": (255, 251, 240),
                "primary": (154, 24, 18),
                "accent": (250, 198, 48),
                "ink": (36, 20, 16),
                "lightInk": (255, 252, 244),
            }
        )
    elif style == "clean_paper":
        base.update(
            {
                "theme": base["theme"] + "-paper",
                "style": "clean_paper",
                "titleFont": SERIF_FONT_PATH,
                "bg": (246, 242, 234),
                "panel": (235, 228, 216),
                "card": (255, 255, 255),
                "primary": base["primary"],
                "accent": base["accent"],
                "ink": (34, 34, 32),
                "lightInk": (28, 36, 30),
            }
        )
    else:
        base["style"] = "editorial"
    return base


def _split_rule_bullets(details):
    raw = (details or "").strip()
    if not raw:
        return ["到店即可参与，详情请询店内工作人员"]
    parts = [p.strip() for p in re.split(r"[；;。\n]+", raw) if p.strip()]
    return parts[:4] or [raw]


def _prepare_art_plate(src_path, target_w_px, target_h_px, tint_rgb, dark_strength=0.42):
    """Crop-fill and editorial-grade a photographic plate for commercial print cohesion."""
    with Image.open(src_path) as raw:
        im = raw.convert("RGB")
        sw, sh = im.size
        target_ratio = target_w_px / max(1.0, target_h_px)
        src_ratio = sw / max(1.0, sh)
        if src_ratio > target_ratio:
            nw = int(sh * target_ratio)
            left = (sw - nw) // 2
            im = im.crop((left, 0, left + nw, sh))
        else:
            nh = int(sw / target_ratio)
            top = (sh - nh) // 2
            im = im.crop((0, top, sw, top + nh))
        im = im.resize((target_w_px, target_h_px), Image.Resampling.LANCZOS)
        im = ImageEnhance.Contrast(im).enhance(1.08)
        im = ImageEnhance.Color(im).enhance(1.05)

    # Smooth vertical gradient overlay so top & bottom edges seamlessly carry crisp vector type
    arr = np.asarray(im, dtype=np.float32)
    h, w, _ = arr.shape
    y = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    # Strong readability vignette at top & bottom, clear photographic heart in middle
    alpha = np.clip(
        dark_strength * (0.85 * np.exp(-((y) / 0.28) ** 2) + 0.92 * np.exp(-((1.0 - y) / 0.26) ** 2) + 0.22),
        0.0,
        0.82,
    )
    tint = np.array(tint_rgb, dtype=np.float32)[None, None, :]
    blended = arr * (1.0 - alpha) + tint * alpha
    out = Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8), mode="RGB")
    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=92)
    return out, buf.getvalue()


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
    subtitle = (params.get("subtitle") or "").strip()[:80]
    details = (params.get("details") or "").strip()[:240]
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
    if asset_path and Path(asset_path).is_file():
        with Image.open(asset_path) as im:
            iw, ih = im.size
        box_w_mm = content_w * 0.92
        box_h_mm = content_h * 0.38
        if kind in PAPER_FORMATS:
            box_w_mm, box_h_mm = paper_goods.photo_area(dict(width=content_w, height=content_h), kind)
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

    art = _art_direction(title, subtitle, details, kind, style=style)
    return {
        "kind": kind,
        "specName": spec["name"],
        "style": style,
        "styles": MATERIAL_STYLES,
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
        "artDirection": art["theme"],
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
    sb = pf["safeBoxMm"]
    art = _art_direction(pf["title"], pf["subtitle"], pf["details"], kind, style=pf.get("style", "editorial"))

    ops = []
    image_xobjects = []

    def pdf_y(y_from_top_mm):
        return bl + (h_mm - y_from_top_mm)

    safe_x = bl + sb["left"]
    safe_w = sb["width"]
    safe_top = sb["top"]
    safe_bottom = sb["bottom"]

    # Optional QR matrix (vector) OR embedded original QR screenshot
    qr_matrix = None
    qr_verified = None
    qr_box_trim = None
    qr_pil = None
    if pf["qrUrl"]:
        qr_matrix = _generate_qr_matrix(pf["qrUrl"])
        qr_verified, _ = _verify_qr_decode(qr_matrix, pf["qrUrl"])
        if not qr_verified:
            raise ValueError("二维码生成后解码验证未通过，请核对目标链接。")
    elif pf.get("qrMode") == "embedded_image" and qr_asset_path and Path(qr_asset_path).is_file():
        qr_pil, qr_jpg = _prepare_qr_plate(qr_asset_path, size_px=560)
        image_xobjects.append(("ImQr", qr_pil.width, qr_pil.height, qr_jpg))
        qr_verified = False

    # Choose focal photographic visual (merchant HD photo first; else curated industry scene plate)
    plate_pil = None
    plate_box_trim = None
    used_merchant_photo = False
    paper_image = None
    if kind not in PAPER_FORMATS and kind != "floor_sticker":
        src_img = None
        if asset_path and Path(asset_path).is_file() and pf["imageResolutionOk"]:
            src_img = Path(asset_path)
            used_merchant_photo = True
        elif art["scene"].is_file():
            src_img = art["scene"]
        if src_img:
            plate_pil, plate_jpg = _prepare_art_plate(
                src_img,
                target_w_px=1200,
                target_h_px=960,
                tint_rgb=art["bg"] if art.get("style") != "clean_paper" else (24, 34, 28),
                dark_strength=0.18 if art.get("style") == "clean_paper" else (0.34 if used_merchant_photo else 0.45),
            )
            image_xobjects.append(("Im1", plate_pil.width, plate_pil.height, plate_jpg))

    calibration_checks = []
    safe_zone_passed = True
    used_elements_bounds = []

    if kind in PAPER_FORMATS:
        paper_image, ops, image_xobjects = paper_goods.compose(pf, asset_path, qr_matrix, qr_pil)
    elif kind == "floor_sticker":
        # High-energy athletic track commercial floor sticker (exact 1:1 mm calibration!)
        track_bg = (26, 26, 28)
        lane_red = (206, 44, 30)
        caution_yellow = (248, 200, 44)
        cream = (252, 246, 232)
        start_from_bottom = sb["startLineMm"]

        # Full bleed dark asphalt base + vivid center sports lane
        _pdf_rect(ops, 0, 0, pw_mm, ph_mm, fill_rgb=track_bg)
        lane_x = bl + sb["left"] + safe_w * 0.14
        lane_w = safe_w * 0.86
        _pdf_rect(ops, lane_x, 0, lane_w, ph_mm, fill_rgb=(36, 36, 40))
        # Crisp left & right sports boundary stripes
        _pdf_rect(ops, lane_x - 6, 0, 6, ph_mm, fill_rgb=caution_yellow)
        _pdf_rect(ops, bl + w_mm - sb["right"], 0, 6, ph_mm, fill_rgb=caution_yellow)

        # Forward momentum chevrons along the track (guiding customer gaze & jump direction!)
        y0_pdf = bl + start_from_bottom
        for ch_m in (0.4, 0.8, 1.2):
            cy = y0_pdf + ch_m * 1000.0
            cx = lane_x + lane_w * 0.52
            hw = lane_w * 0.24
            _pdf_poly(
                ops,
                [(cx - hw, cy - 28), (cx, cy + 30), (cx + hw, cy - 28), (cx + hw - 26, cy - 28), (cx, cy + 6), (cx - hw + 26, cy - 28)],
                fill_rgb=(54, 54, 60),
            )

        # Top championship header banner (compact so 2.0m tier stays 100% clear below!)
        header_h = min(155, max(110, int(h_mm * 0.062)))
        _pdf_rect(ops, 0, pdf_y(safe_top + header_h), pw_mm, bl + safe_top + header_h, fill_rgb=lane_red)
        _pdf_rect(ops, 0, pdf_y(safe_top + header_h + 8), pw_mm, 8, fill_rgb=caution_yellow)
        inner_pad = 16.0
        title_size = min(44, max(22, (safe_w - 2 * inner_pad) / max(5, min(11, len(pf["title"]))) * 0.9))
        _pdf_text_outlined(
            ops,
            pf["title"],
            safe_x + inner_pad,
            pdf_y(safe_top + header_h * 0.50),
            title_size,
            (255, 255, 255),
            SANS_FONT_PATH,
            align="center",
            box_w_mm=safe_w - 2 * inner_pad,
        )
        if pf["subtitle"]:
            _pdf_text_outlined(
                ops,
                pf["subtitle"][:26],
                safe_x + inner_pad,
                pdf_y(safe_top + header_h * 0.84),
                max(14, title_size * 0.44),
                caution_yellow,
                SANS_FONT_PATH,
                align="center",
                box_w_mm=safe_w - 2 * inner_pad,
            )
        used_elements_bounds.append((sb["left"] + inner_pad, safe_top, sb["left"] + safe_w - inner_pad, safe_top + header_h))

        # High-visibility yellow/black start zone (0.0m)
        _pdf_rect(ops, safe_x, y0_pdf - 14, safe_w, 28, fill_rgb=caution_yellow)
        for sx in range(0, int(safe_w), 48):
            _pdf_poly(
                ops,
                [(safe_x + sx, y0_pdf - 14), (safe_x + min(safe_w, sx + 22), y0_pdf - 14), (safe_x + min(safe_w, sx + 34), y0_pdf + 14), (safe_x + min(safe_w, sx + 12), y0_pdf + 14)],
                fill_rgb=track_bg,
            )
        _pdf_text_outlined(
            ops,
            "起跳线 0.0m · 双脚请勿越线",
            safe_x,
            y0_pdf - 50,
            24,
            caution_yellow,
            SANS_FONT_PATH,
            align="center",
            box_w_mm=safe_w,
        )

        # Calibrated 10cm ticks + giant BarlowCondensed 0.5m markers (skip label where tier bar sits)
        tier_steps = {int(round(t["meters"] * 10)) for t in pf["tiers"]}
        max_m = max(t["meters"] for t in pf["tiers"])
        for step in range(1, int(round(max_m * 10)) + 1):
            dist_mm = step * 100.0
            tick_y_pdf = y0_pdf + dist_mm
            is_half = step % 5 == 0
            tick_len = 46 if is_half else 22
            _pdf_line(
                ops,
                safe_x,
                tick_y_pdf,
                safe_x + tick_len,
                tick_y_pdf,
                caution_yellow if is_half else (150, 150, 158),
                2.0 if is_half else 0.9,
            )
            if is_half and step not in tier_steps:
                _pdf_text_outlined(
                    ops,
                    f"{step / 10:.1f}M",
                    safe_x + tick_len + 12,
                    tick_y_pdf - 10,
                    26,
                    cream,
                    NUM_FONT_PATH,
                )

        # Target tier finish bands at EXACT millimeter coordinates (badge hangs cleanly below line!)
        tier_colors = [(232, 146, 36), (222, 86, 32), lane_red]
        for idx, tier in enumerate(pf["tiers"]):
            dist_mm = tier["meters"] * 1000.0
            ty_pdf = y0_pdf + dist_mm
            t_col = tier_colors[min(idx, len(tier_colors) - 1)]
            _pdf_rect(ops, safe_x, ty_pdf - 5, safe_w, 10, fill_rgb=t_col)
            badge_w = min(safe_w * 0.68, 360)
            badge_h = 56
            bx = safe_x + safe_w - badge_w
            _pdf_rect(ops, bx, ty_pdf - 5 - badge_h, badge_w, badge_h, fill_rgb=t_col)
            _pdf_text_outlined(
                ops,
                tier["label"],
                bx + 8,
                ty_pdf - 5 - badge_h + 17,
                27,
                (255, 255, 255),
                SANS_FONT_PATH,
                align="center",
                box_w_mm=badge_w - 16,
            )
            calibration_checks.append(
                {
                    "label": tier["label"],
                    "targetMeters": tier["meters"],
                    "measuredOffsetMm": round(ty_pdf - y0_pdf, 2),
                    "errorMm": round(abs((ty_pdf - y0_pdf) - dist_mm), 4),
                }
            )
            y_top_t = h_mm - (start_from_bottom + dist_mm + 5)
            used_elements_bounds.append((sb["left"], y_top_t, sb["left"] + safe_w, y_top_t + badge_h + 10))

        # Safety footer inside bottom safe zone
        foot_text = pf["details"] or "安全提示：穿高跟鞋、饮酒后及老人儿童请勿参与。"
        for idx, fl in enumerate(_wrap_text_mm(foot_text, SANS_FONT_PATH, 14, safe_w - 16, max_lines=2)):
            _pdf_text_outlined(
                ops,
                fl,
                safe_x + 8,
                bl + safe_bottom + 36 - idx * 20,
                14,
                (210, 210, 216),
                SANS_FONT_PATH,
                align="center",
                box_w_mm=safe_w - 16,
            )
    else:
        # === COMMERCIAL ART-DIRECTED POSTER / STANDEE COMPOSITION ===
        # Reading hierarchy:
        #   Zone 1 (Top 36%): 3-meter Eye-Catcher — industry tag + oversized title + giant numeric offer hook
        #   Zone 2 (Mid 36%): 1-meter Visual Focal Point — full-bleed framed photography plate + diagonal accent stripe
        #   Zone 3 (Bot 28%): 0.5-meter Action & Rules — structured bulleted rules + QR code + crisp CTA footer
        inner_pad = max(12.0, safe_w * 0.055)
        ix = safe_x + inner_pad
        iw = safe_w - 2 * inner_pad

        # Full-bleed rich dark editorial background (eliminates dead beige void!)
        _pdf_rect(ops, 0, 0, pw_mm, ph_mm, fill_rgb=art["bg"])
        # Architectural subtle side framing lines inside bleed/safe rhythm
        _pdf_rect(ops, 0, ph_mm - bl - max(8.0, h_mm * 0.008), pw_mm, bl + max(8.0, h_mm * 0.008), fill_rgb=art["accent"])

        # --- ZONE 1: TOP EYE-CATCHER (3m viewing distance) ---
        z1_top = safe_top + max(6.0, sb["height"] * 0.01)
        # Small tracked category tag pill
        tag_h = max(13.0, min(32.0, sb["height"] * 0.024))
        tag_w = min(iw * 0.62, _measure_text_mm(art["tag"], SANS_FONT_PATH, tag_h * 0.56) + tag_h * 1.4)
        _pdf_rect(ops, ix, pdf_y(z1_top + tag_h), tag_w, tag_h, fill_rgb=art["accent"])
        _pdf_text_outlined(
            ops,
            art["tag"],
            ix,
            pdf_y(z1_top + tag_h * 0.72),
            tag_h * 0.54,
            (255, 255, 255),
            SANS_FONT_PATH,
            align="center",
            box_w_mm=tag_w,
        )

        # Oversized display headline (left-aligned editorial Swiss hierarchy, generous padding!)
        cur_y = z1_top + tag_h + max(10.0, sb["height"] * 0.016)
        title_size = max(14.0, min(64.0, iw / max(5.2, min(9.5, len(pf["title"]))) * 0.96))
        title_lines = _wrap_text_mm(pf["title"], art["titleFont"], title_size, iw, max_lines=3)
        for ln in title_lines:
            cur_y += title_size * 1.12
            _pdf_text_outlined(ops, ln, ix, pdf_y(cur_y), title_size, art["lightInk"], art["titleFont"])
            cur_y += title_size * 0.14
        used_elements_bounds.append((sb["left"] + inner_pad, z1_top, sb["left"] + safe_w - inner_pad, cur_y))

        # Giant Commercial Offer / Discount Numeral Block (if numeric offer detected) OR bold subtitle banner
        cur_y += max(8.0, sb["height"] * 0.014)
        if art["hookNum"]:
            num_h = max(28.0, min(142.0, sb["height"] * 0.112))
            strip_h = num_h * 1.24
            _pdf_rect(ops, ix, pdf_y(cur_y + strip_h), iw, strip_h, fill_rgb=art["primary"])
            _pdf_rect(ops, ix, pdf_y(cur_y + strip_h), max(5.0, iw * 0.018), strip_h, fill_rgb=art["accent"])
            num_size = num_h * 0.80
            num_w = _measure_text_mm(art["hookNum"], NUM_FONT_PATH, num_size)
            unit_size = num_size * 0.42
            unit_w = _measure_text_mm(art["hookUnit"], SANS_FONT_PATH, unit_size)
            kicker_size = max(9.0, num_size * 0.24)
            k_x = ix + max(14.0, iw * 0.045)
            _pdf_text_outlined(ops, art["hookKicker"], k_x, pdf_y(cur_y + strip_h * 0.28), kicker_size, art["accent"], SANS_FONT_PATH)
            _pdf_text_outlined(ops, art["hookNum"], k_x, pdf_y(cur_y + strip_h * 0.84), num_size, (255, 255, 255), NUM_FONT_PATH)
            _pdf_text_outlined(ops, art["hookUnit"], k_x + num_w + 5, pdf_y(cur_y + strip_h * 0.80), unit_size, art["accent"], SANS_FONT_PATH)
            if pf["subtitle"]:
                cond_x = k_x + num_w + unit_w + max(16.0, iw * 0.04)
                cond_w = (ix + iw - 14) - cond_x
                if cond_w > iw * 0.25:
                    cond_sz = max(8.5, min(21.0, num_size * 0.23))
                    clines = _wrap_text_mm(pf["subtitle"], SANS_FONT_PATH, cond_sz, cond_w, max_lines=3)
                    cy = cur_y + (strip_h - len(clines) * cond_sz * 1.38) * 0.5
                    for cl in clines:
                        cy += cond_sz * 1.25
                        _pdf_text_outlined(ops, cl, cond_x, pdf_y(cy), cond_sz, art["lightInk"], SANS_FONT_PATH)
            cur_y += strip_h
        elif pf["subtitle"]:
            sub_sz = max(9.5, min(28.0, title_size * 0.46))
            sub_lines = _wrap_text_mm(pf["subtitle"], SANS_FONT_PATH, sub_sz, iw - 24, max_lines=2)
            bar_h = len(sub_lines) * sub_sz * 1.4 + sub_sz * 0.8
            _pdf_rect(ops, ix, pdf_y(cur_y + bar_h), iw, bar_h, fill_rgb=art["primary"])
            sy = cur_y + sub_sz * 0.35
            for sl in sub_lines:
                sy += sub_sz * 1.26
                _pdf_text_outlined(ops, sl, ix + 12, pdf_y(sy), sub_sz, art["lightInk"], SANS_FONT_PATH)
            cur_y += bar_h

        # --- ZONE 2: PHOTOGRAPHIC / VISUAL FOCAL PLATE (1m viewing distance) ---
        cur_y += max(12.0, sb["height"] * 0.020)
        z3_height = max(56.0, sb["height"] * (0.21 if qr_matrix else 0.18))
        z2_avail = (h_mm - safe_bottom - z3_height - max(12.0, sb["height"] * 0.018)) - cur_y
        plate_h = max(48.0, min(z2_avail, sb["height"] * 0.48))
        if plate_pil is not None and plate_h >= 40:
            plate_box_trim = (sb["left"] + inner_pad, cur_y, iw, plate_h)
            # Crisp thin gold/accent editorial border around photography plate
            _pdf_rect(ops, ix - 1.5, pdf_y(cur_y + plate_h + 1.5), iw + 3.0, plate_h + 3.0, stroke_rgb=art["accent"], line_mm=max(0.6, w_mm * 0.002))
            ops.append(
                f"q {_mm(iw):.2f} 0 0 {_mm(plate_h):.2f} {_mm(ix):.2f} {_mm(pdf_y(cur_y + plate_h)):.2f} cm /Im1 Do Q"
            )
            # Editorial corner caption badge overlaid cleanly inside photo bottom-left
            cap_text = "实拍主图" if used_merchant_photo else "门店氛围视觉 · 到店体验"
            cap_sz = max(7.0, min(15.0, iw * 0.028))
            cap_w = _measure_text_mm(cap_text, SANS_FONT_PATH, cap_sz) + cap_sz * 1.4
            cap_h = cap_sz * 1.8
            _pdf_rect(ops, ix + 10, pdf_y(cur_y + plate_h - 10), cap_w, cap_h, fill_rgb=art["bg"])
            _pdf_text_outlined(ops, cap_text, ix + 10, pdf_y(cur_y + plate_h - 10 - cap_h * 0.28), cap_sz, art["accent"], SANS_FONT_PATH, align="center", box_w_mm=cap_w)
            used_elements_bounds.append((sb["left"] + inner_pad, cur_y, sb["left"] + safe_w - inner_pad, cur_y + plate_h))
            cur_y += plate_h + max(12.0, sb["height"] * 0.022)

        # --- ZONE 3: STRUCTURED RULES CARD + QR / ACTION BAR (0.5m viewing distance) ---
        card_top = cur_y
        card_bottom = h_mm - safe_bottom - 4.0
        card_h = max(48.0, card_bottom - card_top)
        _pdf_rect(ops, ix, pdf_y(card_top + card_h), iw, card_h, fill_rgb=art["card"])
        _pdf_rect(ops, ix, pdf_y(card_top + max(4.0, card_h * 0.022)), iw, max(4.0, card_h * 0.022), fill_rgb=art["accent"])

        # Allocate QR column on right when qr_matrix or qr_pil present
        qr_col_w = 0.0
        if qr_matrix or qr_pil is not None:
            qr_size = max(26.0, min(115.0, iw * 0.27, card_h * 0.56))
            qr_col_w = qr_size + 22.0
            qr_x_trim = (sb["left"] + safe_w - inner_pad) - qr_size - 12.0
            qr_y_top = card_top + (card_h - qr_size) * 0.42
            qr_box_trim = (qr_x_trim, qr_y_top, qr_size, qr_size)
            _pdf_rect(ops, bl + qr_x_trim - 2.5, pdf_y(qr_y_top + qr_size + 2.5), qr_size + 5, qr_size + 5, fill_rgb=(255, 255, 255), stroke_rgb=art["primary"], line_mm=0.6)
            if qr_matrix:
                n = len(qr_matrix)
                cell = qr_size / n
                ops.append(_rgb_ops((16, 24, 20), stroke=False))
                for r_idx, row in enumerate(qr_matrix):
                    for c_idx, val in enumerate(row):
                        if val:
                            mx = bl + qr_x_trim + c_idx * cell
                            my = pdf_y(qr_y_top + (r_idx + 1) * cell)
                            ops.append(f"{_mm(mx):.2f} {_mm(my):.2f} {_mm(cell + 0.08):.2f} {_mm(cell + 0.08):.2f} re f")
            else:
                ops.append(
                    f"q {_mm(qr_size):.2f} 0 0 {_mm(qr_size):.2f} {_mm(bl + qr_x_trim):.2f} {_mm(pdf_y(qr_y_top + qr_size)):.2f} cm /ImQr Do Q"
                )
            _pdf_text_outlined(
                ops,
                "扫码了解详情",
                bl + qr_x_trim - 4,
                pdf_y(qr_y_top + qr_size + max(9.0, qr_size * 0.18)),
                max(6.5, min(14.0, qr_size * 0.14)),
                art["ink"],
                SANS_FONT_PATH,
                align="center",
                box_w_mm=qr_size + 8,
            )
            used_elements_bounds.append((qr_x_trim, qr_y_top, qr_x_trim + qr_size, qr_y_top + qr_size))

        # Structured bulleted rules on left of card (easy to scan!)
        text_col_w = iw - qr_col_w - 24.0
        bullets = _split_rule_bullets(pf["details"])
        head_sz = max(8.5, min(22.0, card_h * 0.082))
        body_sz = max(7.5, min(20.0, text_col_w * 0.046, card_h * 0.072))
        ry = card_top + max(12.0, card_h * 0.08) + head_sz
        _pdf_text_outlined(ops, "参与方式 · 活动说明", ix + 14, pdf_y(ry), head_sz, art["primary"], SANS_FONT_PATH)
        ry += max(6.0, head_sz * 0.45)
        _pdf_line(ops, ix + 14, pdf_y(ry), ix + 14 + text_col_w * 0.45, pdf_y(ry), art["accent"], max(0.5, w_mm * 0.002))
        ry += max(6.0, body_sz * 0.4)
        for idx, btext in enumerate(bullets):
            blines = _wrap_text_mm(btext, SANS_FONT_PATH, body_sz, text_col_w - body_sz * 1.4, max_lines=2)
            for li, bln in enumerate(blines):
                ry += body_sz * 1.38
                if ry < card_top + card_h - body_sz * 1.4:
                    if li == 0:
                        _pdf_rect(ops, ix + 14, pdf_y(ry - body_sz * 0.15), body_sz * 0.55, body_sz * 0.55, fill_rgb=art["accent"])
                    _pdf_text_outlined(ops, bln, ix + 14 + body_sz * 1.1, pdf_y(ry), body_sz, art["ink"], SANS_FONT_PATH)
        used_elements_bounds.append((sb["left"] + inner_pad, card_top, sb["left"] + safe_w - inner_pad, card_top + card_h))

        # Rollup bottom roller shading (non-critical bleed strip)
        if kind == "rollup" and safe_bottom >= 150:
            _pdf_rect(ops, 0, 0, pw_mm, bl + safe_bottom * 0.85, fill_rgb=art["panel"])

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

    for (x1, y1, x2, y2) in used_elements_bounds:
        if x1 < sb["left"] - 0.5 or x2 > w_mm - sb["right"] + 0.5 or y1 < sb["top"] - 0.5 or y2 > h_mm - sb["bottom"] + 0.5:
            safe_zone_passed = False

    pdf_bytes = _build_pdf_bytes(
        pw_mm,
        ph_mm,
        bl,
        ops,
        metadata={
            "title": f"{pf['specName']} - {pf['title']}",
            "subject": f"Trim {w_mm}x{h_mm}mm | Bleed {bl}mm | {pf['colorSpace']}",
            "keywords": f"{kind},{art['theme']},{pf['title']}",
        },
        image_xobjects=image_xobjects,
    )
    pdf_path = out_dir / f"{kind}_{w_mm}x{h_mm}mm.pdf"
    pdf_path.write_bytes(pdf_bytes)

    preview_path = out_dir / "preview.png"
    guide_path = out_dir / "preview_guides.png"
    if paper_image is not None:
        _save_guides(paper_image, pf, paper_image.width / pw_mm, preview_path, guide_path)
    else:
        _render_preview_pngs(pf, art, plate_pil, plate_box_trim, used_merchant_photo,
                             qr_matrix, qr_box_trim, preview_path, guide_path, qr_pil=qr_pil)

    report = {
        **pf,
        "safeZonePassed": safe_zone_passed,
        "qrVerified": qr_verified,
        "calibrationChecks": calibration_checks,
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


def _render_preview_pngs(
    pf, art, plate_pil, plate_box_trim, used_merchant_photo, qr_matrix, qr_box_trim, preview_path, guide_path, qr_pil=None
):
    w_mm, h_mm, bl = pf["widthMm"], pf["heightMm"], pf["bleedMm"]
    pw_mm, ph_mm = pf["mediaWidthMm"], pf["mediaHeightMm"]
    sb = pf["safeBoxMm"]
    kind = pf["kind"]

    scale = min(1040.0 / ph_mm, 720.0 / pw_mm)
    W = max(280, int(round(pw_mm * scale)))
    H = max(380, int(round(ph_mm * scale)))

    def px(mm_val):
        return int(round(mm_val * scale))

    if kind == "floor_sticker":
        track_bg = (26, 26, 28)
        lane_red = (206, 44, 30)
        caution_yellow = (248, 200, 44)
        cream = (252, 246, 232)
        im = Image.new("RGB", (W, H), track_bg)
        draw = ImageDraw.Draw(im)

        lane_x = bl + sb["left"] + sb["width"] * 0.14
        lane_w = sb["width"] * 0.86
        draw.rectangle([px(lane_x), 0, px(lane_x + lane_w), H], fill=(36, 36, 40))
        draw.rectangle([px(lane_x - 6), 0, px(lane_x), H], fill=caution_yellow)
        draw.rectangle([px(bl + w_mm - sb["right"]), 0, px(bl + w_mm - sb["right"] + 6), H], fill=caution_yellow)

        y0_top = bl + (h_mm - sb["startLineMm"])
        for ch_m in (0.4, 0.8, 1.2):
            cy = y0_top - ch_m * 1000.0
            cx = lane_x + lane_w * 0.52
            hw = lane_w * 0.24
            draw.polygon(
                [(px(cx - hw), px(cy + 28)), (px(cx), px(cy - 30)), (px(cx + hw), px(cy + 28)), (px(cx + hw - 26), px(cy + 28)), (px(cx), px(cy - 6)), (px(cx - hw + 26), px(cy + 28))],
                fill=(54, 54, 60),
            )

        header_h = min(155, max(110, int(h_mm * 0.062)))
        draw.rectangle([0, 0, W, px(bl + sb["top"] + header_h)], fill=lane_red)
        draw.rectangle([0, px(bl + sb["top"] + header_h), W, px(bl + sb["top"] + header_h + 8)], fill=caution_yellow)
        tf = _pil_font(SANS_FONT_PATH, max(14, px(min(44, (sb["width"] - 32) / max(5, len(pf["title"])) * 0.9))))
        draw.text((W // 2, px(bl + sb["top"] + header_h * 0.42)), pf["title"], fill=(255, 255, 255), font=tf, anchor="mm")
        if pf["subtitle"]:
            sf = _pil_font(SANS_FONT_PATH, max(11, int(tf.size * 0.46)))
            draw.text((W // 2, px(bl + sb["top"] + header_h * 0.78)), pf["subtitle"][:26], fill=caution_yellow, font=sf, anchor="mm")

        draw.rectangle([px(bl + sb["left"]), px(y0_top - 14), px(bl + sb["left"] + sb["width"]), px(y0_top + 14)], fill=caution_yellow)
        bf = _pil_font(SANS_FONT_PATH, max(12, px(22)))
        nf = _pil_font(NUM_FONT_PATH, max(13, px(26)))
        draw.text((W // 2, px(y0_top + 42)), "起跳线 0.0m", fill=caution_yellow, font=bf, anchor="mm")

        tier_steps = {int(round(t["meters"] * 10)) for t in pf["tiers"]}
        max_m = max(t["meters"] for t in pf["tiers"])
        for step in range(1, int(round(max_m * 10)) + 1):
            ty = y0_top - step * 100.0
            is_half = step % 5 == 0
            tlen = 46 if is_half else 22
            draw.line([px(bl + sb["left"]), px(ty), px(bl + sb["left"] + tlen), px(ty)], fill=caution_yellow if is_half else (150, 150, 158), width=2 if is_half else 1)
            if is_half and step not in tier_steps:
                draw.text((px(bl + sb["left"] + tlen + 12), px(ty)), f"{step / 10:.1f}M", fill=cream, font=nf, anchor="lm")

        tier_colors = [(232, 146, 36), (222, 86, 32), lane_red]
        for idx, tier in enumerate(pf["tiers"]):
            ty = y0_top - tier["meters"] * 1000.0
            t_col = tier_colors[min(idx, len(tier_colors) - 1)]
            draw.rectangle([px(bl + sb["left"]), px(ty - 5), px(bl + sb["left"] + sb["width"]), px(ty + 5)], fill=t_col)
            bw = min(sb["width"] * 0.68, 360)
            bx = bl + sb["left"] + sb["width"] - bw
            draw.rectangle([px(bx), px(ty + 5), px(bx + bw), px(ty + 61)], fill=t_col)
            draw.text((px(bx + bw / 2), px(ty + 33)), tier["label"], fill=(255, 255, 255), font=bf, anchor="mm")
    else:
        im = Image.new("RGB", (W, H), art["bg"])
        draw = ImageDraw.Draw(im)
        inner_pad = max(12.0, sb["width"] * 0.055)
        ix_trim = sb["left"] + inner_pad
        iw = sb["width"] - 2 * inner_pad

        draw.rectangle([0, 0, W, px(bl + max(8.0, h_mm * 0.008))], fill=art["accent"])

        # Zone 1: Tag + Oversized Title + Giant Numeral Offer Block
        z1_top = sb["top"] + max(6.0, sb["height"] * 0.01)
        tag_h = max(13.0, min(32.0, sb["height"] * 0.024))
        tag_f = _pil_font(SANS_FONT_PATH, max(10, px(tag_h * 0.54)))
        tag_w = min(iw * 0.62, _measure_text_mm(art["tag"], SANS_FONT_PATH, tag_h * 0.56) + tag_h * 1.4)
        draw.rectangle([px(bl + ix_trim), px(bl + z1_top), px(bl + ix_trim + tag_w), px(bl + z1_top + tag_h)], fill=art["accent"])
        draw.text((px(bl + ix_trim + tag_w / 2), px(bl + z1_top + tag_h / 2)), art["tag"], fill=(255, 255, 255), font=tag_f, anchor="mm")

        cur_y = z1_top + tag_h + max(10.0, sb["height"] * 0.016)
        title_size = max(14.0, min(64.0, iw / max(5.2, min(9.5, len(pf["title"]))) * 0.96))
        tf = _pil_font(art["titleFont"], max(14, px(title_size)))
        for ln in _wrap_text_mm(pf["title"], art["titleFont"], title_size, iw, max_lines=3):
            draw.text((px(bl + ix_trim), px(bl + cur_y)), ln, fill=art["lightInk"], font=tf)
            cur_y += title_size * 1.26

        cur_y += max(8.0, sb["height"] * 0.014)
        if art["hookNum"]:
            num_h = max(28.0, min(142.0, sb["height"] * 0.112))
            strip_h = num_h * 1.24
            draw.rectangle([px(bl + ix_trim), px(bl + cur_y), px(bl + ix_trim + iw), px(bl + cur_y + strip_h)], fill=art["primary"])
            draw.rectangle([px(bl + ix_trim), px(bl + cur_y), px(bl + ix_trim + max(5.0, iw * 0.018)), px(bl + cur_y + strip_h)], fill=art["accent"])
            num_size = num_h * 0.80
            nf = _pil_font(NUM_FONT_PATH, max(20, px(num_size)))
            uf = _pil_font(SANS_FONT_PATH, max(12, px(num_size * 0.42)))
            kf = _pil_font(SANS_FONT_PATH, max(10, px(num_size * 0.24)))
            kx = bl + ix_trim + max(14.0, iw * 0.045)
            draw.text((px(kx), px(bl + cur_y + strip_h * 0.12)), art["hookKicker"], fill=art["accent"], font=kf)
            draw.text((px(kx), px(bl + cur_y + strip_h * 0.30)), art["hookNum"], fill=(255, 255, 255), font=nf)
            num_w = _measure_text_mm(art["hookNum"], NUM_FONT_PATH, num_size)
            draw.text((px(kx + num_w + 5), px(bl + cur_y + strip_h * 0.56)), art["hookUnit"], fill=art["accent"], font=uf)
            if pf["subtitle"]:
                unit_w = _measure_text_mm(art["hookUnit"], SANS_FONT_PATH, num_size * 0.42)
                cond_x = kx + num_w + unit_w + max(16.0, iw * 0.04)
                cond_w = (bl + ix_trim + iw - 14) - cond_x
                if cond_w > iw * 0.25:
                    csz = max(8.5, min(21.0, num_size * 0.23))
                    cf = _pil_font(SANS_FONT_PATH, max(10, px(csz)))
                    clines = _wrap_text_mm(pf["subtitle"], SANS_FONT_PATH, csz, cond_w, max_lines=3)
                    cy = cur_y + (strip_h - len(clines) * csz * 1.38) * 0.5
                    for cl in clines:
                        draw.text((px(cond_x), px(bl + cy)), cl, fill=art["lightInk"], font=cf)
                        cy += csz * 1.32
            cur_y += strip_h
        elif pf["subtitle"]:
            sub_sz = max(9.5, min(28.0, title_size * 0.46))
            sf = _pil_font(SANS_FONT_PATH, max(11, px(sub_sz)))
            sub_lines = _wrap_text_mm(pf["subtitle"], SANS_FONT_PATH, sub_sz, iw - 24, max_lines=2)
            bar_h = len(sub_lines) * sub_sz * 1.4 + sub_sz * 0.8
            draw.rectangle([px(bl + ix_trim), px(bl + cur_y), px(bl + ix_trim + iw), px(bl + cur_y + bar_h)], fill=art["primary"])
            sy = cur_y + sub_sz * 0.4
            for sl in sub_lines:
                draw.text((px(bl + ix_trim + 12), px(bl + sy)), sl, fill=art["lightInk"], font=sf)
                sy += sub_sz * 1.32
            cur_y += bar_h

        # Zone 2: Photography visual focal plate
        if plate_pil is not None and plate_box_trim:
            px_t, py_t, pw_t, ph_t = plate_box_trim
            draw.rectangle([px(bl + px_t - 1.5), px(bl + py_t - 1.5), px(bl + px_t + pw_t + 1.5), px(bl + py_t + ph_t + 1.5)], outline=art["accent"], width=2)
            resized = plate_pil.resize((max(10, px(pw_t)), max(10, px(ph_t))), Image.Resampling.LANCZOS)
            im.paste(resized, (px(bl + px_t), px(bl + py_t)))
            cap_text = "实拍主图" if used_merchant_photo else "门店氛围视觉 · 到店体验"
            cap_sz = max(7.0, min(15.0, iw * 0.028))
            cf = _pil_font(SANS_FONT_PATH, max(10, px(cap_sz)))
            cap_w = _measure_text_mm(cap_text, SANS_FONT_PATH, cap_sz) + cap_sz * 1.4
            cap_h = cap_sz * 1.8
            draw.rectangle([px(bl + px_t + 10), px(bl + py_t + ph_t - 10 - cap_h), px(bl + px_t + 10 + cap_w), px(bl + py_t + ph_t - 10)], fill=art["bg"])
            draw.text((px(bl + px_t + 10 + cap_w / 2), px(bl + py_t + ph_t - 10 - cap_h / 2)), cap_text, fill=art["accent"], font=cf, anchor="mm")
            cur_y = py_t + ph_t + max(12.0, sb["height"] * 0.022)

        # Zone 3: Rules card + QR
        card_top = cur_y
        card_h = max(48.0, (h_mm - sb["bottom"] - 4.0) - card_top)
        draw.rectangle([px(bl + ix_trim), px(bl + card_top), px(bl + ix_trim + iw), px(bl + card_top + card_h)], fill=art["card"])
        draw.rectangle([px(bl + ix_trim), px(bl + card_top), px(bl + ix_trim + iw), px(bl + card_top + max(4.0, card_h * 0.022))], fill=art["accent"])

        qr_col_w = 0.0
        if (qr_matrix or qr_pil is not None) and qr_box_trim:
            qx, qy, qs, _ = qr_box_trim
            qr_col_w = qs + 22.0
            draw.rectangle([px(bl + qx - 2.5), px(bl + qy - 2.5), px(bl + qx + qs + 2.5), px(bl + qy + qs + 2.5)], fill=(255, 255, 255), outline=art["primary"], width=1)
            if qr_matrix:
                n = len(qr_matrix)
                cell = qs / n
                for r_idx, row in enumerate(qr_matrix):
                    for c_idx, val in enumerate(row):
                        if val:
                            draw.rectangle(
                                [px(bl + qx + c_idx * cell), px(bl + qy + r_idx * cell), px(bl + qx + (c_idx + 1) * cell), px(bl + qy + (r_idx + 1) * cell)],
                                fill=(16, 24, 20),
                            )
            elif qr_pil is not None:
                q_resized = qr_pil.resize((max(16, px(qs)), max(16, px(qs))), Image.Resampling.LANCZOS)
                im.paste(q_resized, (px(bl + qx), px(bl + qy)))
            qf = _pil_font(SANS_FONT_PATH, max(10, px(max(6.5, min(14.0, qs * 0.14)))))
            draw.text((px(bl + qx + qs / 2), px(bl + qy + qs + max(9.0, qs * 0.16))), "扫码了解详情", fill=art["ink"], font=qf, anchor="mm")

        text_col_w = iw - qr_col_w - 24.0
        head_sz = max(8.5, min(22.0, card_h * 0.082))
        body_sz = max(7.5, min(20.0, text_col_w * 0.046, card_h * 0.072))
        hf = _pil_font(SANS_FONT_PATH, max(11, px(head_sz)))
        bf = _pil_font(SANS_FONT_PATH, max(10, px(body_sz)))
        ry = card_top + max(12.0, card_h * 0.08)
        draw.text((px(bl + ix_trim + 14), px(bl + ry)), "参与方式 · 活动说明", fill=art["primary"], font=hf)
        ry += head_sz * 1.45
        draw.line([px(bl + ix_trim + 14), px(bl + ry), px(bl + ix_trim + 14 + text_col_w * 0.45), px(bl + ry)], fill=art["accent"], width=2)
        ry += body_sz * 0.7
        for btext in _split_rule_bullets(pf["details"]):
            for li, bln in enumerate(_wrap_text_mm(btext, SANS_FONT_PATH, body_sz, text_col_w - body_sz * 1.4, max_lines=2)):
                if ry + body_sz < card_top + card_h - body_sz * 0.6:
                    if li == 0:
                        draw.rectangle([px(bl + ix_trim + 14), px(bl + ry + body_sz * 0.25), px(bl + ix_trim + 14 + body_sz * 0.55), px(bl + ry + body_sz * 0.8)], fill=art["accent"])
                    draw.text((px(bl + ix_trim + 14 + body_sz * 1.1), px(bl + ry)), bln, fill=art["ink"], font=bf)
                ry += body_sz * 1.42

        if kind == "rollup" and sb["bottom"] >= 150:
            draw.rectangle([0, px(bl + h_mm - sb["bottom"] * 0.85), W, H], fill=art["panel"])

    return _save_guides(im, pf, scale, preview_path, guide_path)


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
    import tempfile

    pf = preflight_material(spec, params, asset_path=asset_path, qr_asset_path=qr_asset_path)
    art = _art_direction(pf["title"], pf["subtitle"], pf["details"], pf["kind"], style=pf.get("style", "editorial"))

    qr_matrix = _generate_qr_matrix(pf["qrUrl"]) if pf.get("qrUrl") else None
    qr_pil = None
    if not qr_matrix and pf.get("qrMode") == "embedded_image" and qr_asset_path and Path(qr_asset_path).is_file():
        qr_pil, _ = _prepare_qr_plate(qr_asset_path, size_px=360)

    if pf["kind"] in PAPER_FORMATS:
        im, _, _ = paper_goods.compose(pf, asset_path, qr_matrix, qr_pil)
        return _watermarked_preview(im)

    plate_pil = None
    plate_box_trim = None
    used_merchant_photo = False
    if pf["kind"] != "floor_sticker":
        src_img = None
        if asset_path and Path(asset_path).is_file() and pf["imageResolutionOk"]:
            src_img = Path(asset_path)
            used_merchant_photo = True
        elif art["scene"].is_file():
            src_img = art["scene"]
        if src_img:
            plate_pil, _ = _prepare_art_plate(
                src_img,
                target_w_px=640,
                target_h_px=520,
                tint_rgb=art["bg"] if art.get("style") != "clean_paper" else (24, 34, 28),
                dark_strength=0.18 if art.get("style") == "clean_paper" else (0.34 if used_merchant_photo else 0.45),
            )
            sb = pf["safeBoxMm"]
            inner_pad = max(12.0, sb["width"] * 0.055)
            iw = sb["width"] - 2 * inner_pad
            plate_y = sb["top"] + sb["height"] * 0.34
            plate_h = sb["height"] * 0.36
            plate_box_trim = (sb["left"] + inner_pad, plate_y, iw, plate_h)

    qr_box_trim = None
    if (qr_matrix or qr_pil is not None) and pf["kind"] != "floor_sticker":
        sb = pf["safeBoxMm"]
        inner_pad = max(12.0, sb["width"] * 0.055)
        iw = sb["width"] - 2 * inner_pad
        card_top = sb["top"] + sb["height"] * 0.74
        card_h = max(48.0, (pf["heightMm"] - sb["bottom"] - 4.0) - card_top)
        qs = max(26.0, min(115.0, iw * 0.27, card_h * 0.56))
        qx = (sb["left"] + sb["width"] - inner_pad) - qs - 12.0
        qy = card_top + (card_h - qs) * 0.42
        qr_box_trim = (qx, qy, qs, qs)

    with tempfile.TemporaryDirectory() as tmp:
        p1 = Path(tmp) / "p.png"
        p2 = Path(tmp) / "g.png"
        im = _render_preview_pngs(
            pf, art, plate_pil, plate_box_trim, used_merchant_photo, qr_matrix, qr_box_trim, p1, p2, qr_pil=qr_pil
        )
        return _watermarked_preview(im)


def _watermarked_preview(im):
    im.thumbnail((420, 620), Image.Resampling.LANCZOS)
    w, h = im.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle([0, h // 2 - 17, w, h // 2 + 17], fill=(20, 24, 22, 138))
    od.text((w // 2, h // 2), "样稿预览 · 确认后导出高清矢量 PDF", fill=(255, 250, 238, 235),
            font=_pil_font(SANS_FONT_PATH, 14), anchor="mm")
    combined = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
    buf = io.BytesIO()
    combined.save(buf, format="JPEG", quality=78)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


KNOWLEDGE_CARD_THEMES = {
    "paper": {
        "bg": (248, 244, 236),
        "card": (255, 255, 255),
        "accent": (24, 75, 50),
        "accentSoft": (232, 241, 236),
        "ink": (28, 32, 30),
        "muted": (106, 112, 108),
        "border": (228, 221, 208),
    },
    "warm": {
        "bg": (253, 246, 236),
        "card": (255, 253, 249),
        "accent": (186, 72, 36),
        "accentSoft": (252, 236, 226),
        "ink": (38, 28, 22),
        "muted": (122, 102, 92),
        "border": (238, 222, 204),
    },
    "slate": {
        "bg": (242, 245, 248),
        "card": (255, 255, 255),
        "accent": (36, 68, 106),
        "accentSoft": (228, 237, 248),
        "ink": (24, 34, 46),
        "muted": (96, 108, 122),
        "border": (214, 222, 232),
    },
}


def _wrap_px(text, font, max_w_px, max_lines=4):
    dummy = Image.new("RGB", (10, 10))
    d = ImageDraw.Draw(dummy)
    lines = []
    for para in (text or "").splitlines():
        para = para.strip()
        if not para:
            continue
        cur = ""
        for ch in para:
            cand = cur + ch
            w = d.textbbox((0, 0), cand, font=font)[2]
            if cur and w > max_w_px and ch not in NO_LINE_START:
                lines.append(cur)
                cur = ch
                if len(lines) >= max_lines:
                    return lines
            else:
                cur = cand
        if cur:
            lines.append(cur)
            if len(lines) >= max_lines:
                return lines
    return lines


def _draw_sketch_art(draw, subject, box, stroke_color=(41, 61, 54)):
    """Render an authored SVG hand-drawn line-art illustration cleanly inside box."""
    from .sketch import illustrations

    shapes = illustrations().get(subject) or illustrations().get("notes") or []
    left, top, w, h = box
    scale = min(w / 200.0, h / 150.0)
    ox = left + (w - scale * 200.0) / 2.0
    oy = top + (h - scale * 150.0) / 2.0
    line_w = max(2, round(2.2 * scale))
    for points, fill in shapes:
        pts = [(ox + a * scale, oy + b * scale) for a, b in points]
        if fill and fill != "none" and len(pts) >= 3:
            draw.polygon(pts, fill=fill)
        if len(pts) >= 2:
            draw.line(pts, fill=stroke_color, width=line_w, joint="curve")


def render_knowledge_card(tenant, card, profile=None, theme="paper"):
    """Render a crisp 900×1200 (3:4) illustrated '手绘干货知识卡' PNG — clean editorial
    paper feel with hand-drawn line-art illustrations on the header and each key point."""
    from .knowledge_visuals import _subject

    pal = KNOWLEDGE_CARD_THEMES.get(theme) or KNOWLEDGE_CARD_THEMES["paper"]
    W, H = 900, 1200
    im = Image.new("RGB", (W, H), pal["bg"])
    draw = ImageDraw.Draw(im)

    # Top thin editorial bar & subtle sketchbook border frame
    draw.rectangle([0, 0, W, 14], fill=pal["accent"])
    draw.rounded_rectangle([24, 30, W - 24, H - 24], radius=24, outline=pal["border"], width=2)

    pad = 60
    y = 62
    is_fictional = bool(card.get("isFictionalCase"))
    badge_text = "虚构情景示例 · 懂行手绘卡" if is_fictional else "行家干货 · 手绘图解"
    f_badge = _pil_font(SANS_FONT_PATH, 25)
    bw = draw.textbbox((0, 0), badge_text, font=f_badge)[2] + 42
    draw.rounded_rectangle([pad, y, pad + bw, y + 48], radius=24, fill=pal["accentSoft"])
    draw.text((pad + 21, y + 10), badge_text, fill=pal["accent"], font=f_badge)

    industry_label = ((profile or {}).get("industry") or "").strip()
    if industry_label:
        f_ind = _pil_font(SANS_FONT_PATH, 24)
        iw_txt = draw.textbbox((0, 0), industry_label, font=f_ind)[2]
        draw.text((W - pad - iw_txt, y + 12), industry_label, fill=pal["muted"], font=f_ind)

    # Headline (left) + Hand-drawn Hero Illustration Frame (right)
    y += 72
    hero_w, hero_h = 196, 152
    hero_x = W - pad - hero_w
    hero_y = y - 4
    headline = (card.get("headline") or card.get("title") or "行家挑选指南").strip()
    pain = (card.get("painPoint") or card.get("audienceAngle") or "").strip()

    draw.rounded_rectangle(
        [hero_x, hero_y, hero_x + hero_w, hero_y + hero_h],
        radius=20,
        fill=pal["accentSoft"],
        outline=pal["border"],
        width=2,
    )
    hero_subject = _subject(headline, pain, "guide")
    _draw_sketch_art(draw, hero_subject, (hero_x + 12, hero_y + 10, hero_w - 24, hero_h - 20), pal["ink"])

    title_max_w = hero_x - pad - 24
    f_title = _pil_font(SERIF_FONT_PATH, 46)
    ty = y
    for ln in _wrap_px(headline, f_title, title_max_w, max_lines=3):
        draw.text((pad, ty), ln, fill=pal["ink"], font=f_title)
        ty += 60

    if pain:
        ty += 6
        f_sub = _pil_font(SANS_FONT_PATH, 25)
        for ln in _wrap_px(pain, f_sub, title_max_w, max_lines=2):
            draw.text((pad, ty), ln, fill=pal["muted"], font=f_sub)
            ty += 34

    y = max(ty + 18, hero_y + hero_h + 24)
    # Hand-drawn accent wave divider
    wave_pts = [
        (pad + i * 24, y + (4 if i % 2 == 0 else -4))
        for i in range(int((W - 2 * pad) // 24) + 1)
    ]
    if len(wave_pts) >= 2:
        draw.line(wave_pts, fill=pal["accent"], width=3, joint="curve")
    y += 28

    # Key points numbered cards — each with its own hand-drawn line-art illustration!
    points = card.get("keyPoints") or []
    if not points and card.get("socialPost"):
        points = [s.strip() for s in re.split(r"(?<=[。！？])", card["socialPost"]) if s.strip()][:3]
    points = [str(p).strip() for p in points if str(p).strip()][:3]

    f_num = _pil_font(NUM_FONT_PATH, 34)
    f_pt = _pil_font(SANS_FONT_PATH, 28)
    card_w = W - 2 * pad
    art_w = 152
    fallback_pool = ("lens", "notes", "compare", "tag", "cup", "leaf")
    used_subjects = {hero_subject}
    for idx, pt in enumerate(points):
        default_sub = next((s for s in fallback_pool if s not in used_subjects), fallback_pool[idx % len(fallback_pool)])
        pt_subject = _subject(pt, headline, default_sub)
        if pt_subject in used_subjects:
            pt_subject = default_sub
        used_subjects.add(pt_subject)

        text_max_w = card_w - 94 - art_w - 30
        lines = _wrap_px(pt, f_pt, text_max_w, max_lines=4)
        box_h = max(158, 42 + len(lines) * 40)
        if y + box_h > H - 156:
            break
        draw.rounded_rectangle([pad, y, W - pad, y + box_h], radius=22, fill=pal["card"], outline=pal["border"], width=2)
        draw.rounded_rectangle([pad + 20, y + 24, pad + 72, y + 76], radius=14, fill=pal["accent"])
        draw.text((pad + 46, y + 50), f"0{idx + 1}", fill=(255, 255, 255), font=f_num, anchor="mm")

        pty = y + 24
        for ln in lines:
            draw.text((pad + 90, pty), ln, fill=pal["ink"], font=f_pt)
            pty += 40

        # Right-side hand-drawn sketch box
        ax = W - pad - art_w - 16
        ay = y + 16
        ah = box_h - 32
        draw.rounded_rectangle(
            [ax, ay, ax + art_w, ay + ah],
            radius=16,
            fill=pal["accentSoft"],
            outline=pal["border"],
            width=1,
        )
        _draw_sketch_art(draw, pt_subject, (ax + 10, ay + 8, art_w - 20, ah - 16), pal["ink"])
        y += box_h + 20

    # Bottom takeaway / compliance footer
    footer_y = H - 138
    draw.line([pad, footer_y, W - pad, footer_y], fill=pal["border"], width=2)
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
        "theme": theme,
        "format": "knowledge_card",
        "formatLabel": "手绘干货卡",
        "width": W,
        "height": H,
        "headline": headline,
    }
