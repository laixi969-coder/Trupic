"""All advertised raster sizes use an exact aspect ratio and even dimensions."""

import re

RATIOS = {
    "portrait": (3, 4),
    "square": (1, 1),
    "story": (9, 16),
    "feed": (4, 5),
    "landscape": (16, 9),
}
SHORT_EDGES = (720, 1080, 2160)
PRINT_DPI = (72, 150, 300)


def requested_ratio(text):
    """Read the last affirmative delivery size, including a change from an old size."""
    aliases = {"方形海报": "square", "方版": "square", "方图": "square", "正方形海报": "square"}
    aliases.update({f"{w}:{h}": key for key, (w, h) in RATIOS.items()})
    pattern = r"(?<![0-9])(?:" + "|".join(aliases) + r")(?![0-9])"
    result = None
    for clause in re.split(r"[，。；,;！？\n]", text.replace("：", ":")):
        for match in re.finditer(pattern, clause):
            if not re.search(r"(?:不要|不用|别用|无需|不做|不改成|避免)(?:再|用|做成|使用)?\s*$", clause[:match.start()]):
                result = aliases[match.group()]
    return result


def output_spec(kind, ratio, resolution=None, dpi=None):
    if ratio not in RATIOS:
        raise ValueError("请选择支持的画幅。")
    edge = resolution if resolution is not None else (720 if kind == "video" else 1080)
    if isinstance(edge, bool) or str(edge) not in {str(n) for n in SHORT_EDGES}:
        raise ValueError("请选择支持的导出分辨率。")
    dpi = 300 if dpi is None else dpi
    if str(dpi) not in {str(n) for n in PRINT_DPI}:
        raise ValueError("请选择支持的印刷精度。")
    a, b = RATIOS[ratio]
    unit = int(edge) // min(a, b)
    return {
        "ratio": ratio,
        "resolution": int(edge),
        "width": a * unit,
        "height": b * unit,
        "dpi": int(dpi),
    }
