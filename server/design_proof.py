"""Source-pixel geometry and verbatim copy for design reports and editable SVG."""

import json
import math
import re
import subprocess

from .design_methods import CJK, COPY, GRID, ROOT
from .typography import CLOSING, SANS, Typesetter

DIMENSIONS = re.compile(r"(?<![.\d-])(\d{1,5})\s*(?:px)?\s*[×xX*＊]\s*(\d{1,5})(?![.\d])")
GUARD = re.compile(r"(?:禁入(?:框|区)|保护区|保护框|avoid)\s*[:：=]?\s*", re.IGNORECASE)
AMOUNT = r"[¥￥$€]?\d+(?:[.,:]\d+)*(?:\s*(?:元|折|%|％|毫升|克|公斤|件|杯|ml|kg|g|L))?(?:[/／][\w]+)?"
UNIT = re.compile(
    r"[A-Za-z][A-Za-z0-9'’.\-]*(?: [A-Za-z0-9][A-Za-z0-9'’.\-]*)*|" + AMOUNT + r"|\s+|.", re.IGNORECASE
)
OPENING = "（【《「“‘([{"
INVALID = re.compile(r"[\x00-\x1f\u2028\u2029\ufffe\uffff\ud800-\udfff]")


def inputs(query):
    """Separate the locked original before extracting any numbers."""
    marker = COPY.search(query)
    head, raw = (query[: marker.start()], query[marker.end() :]) if marker else (query, "")
    if raw.startswith("["):
        try:
            lines = json.loads(raw)
        except (ValueError, RecursionError):
            raise ValueError('请把原文放在最后，例如 原文：["冰拿铁","¥28"]') from None
    else:
        lines = raw.splitlines()
    if not isinstance(lines, list) or any(
        not isinstance(s, str) or not s.strip() or INVALID.search(s) for s in lines
    ):
        raise ValueError("逐条提供非空原文，每条只能有一行。")
    return head, lines


def number(text, label, default=None):
    m = re.search(r"(?:" + label + r")\s*(?:为|是|=|[:：])?\s*(-?\d{1,6})(?![.\d])", text)
    return int(m[1]) if m else default


def frames(head):
    pairs = [tuple(map(int, pair)) for pair in DIMENSIONS.findall(head)]
    if (
        not pairs
        and (width := number(head, r"画布宽度?|总宽度?|最窄(?:展示|显示)?宽度?|(?<![沟列区格])宽度?")) is not None
    ):
        pairs.append((width, number(head, "高度?")))
    if any(not 1 <= x <= 32768 for pair in pairs for x in pair if x is not None):
        raise ValueError("画幅宽高须为 1 到 32768 的整数像素。")
    return pairs


def margins(head, default):
    both = number(head, "左右(?:边距)?各?|(?<![左右])边距", default)
    left = number(head, "左边距", both)
    right = number(head, "右边距", both)
    if min(left, right) < 0:
        raise ValueError("边距不能为负数。")
    return left, right


def avoid_boxes(head, width, height):
    boxes = []
    for match in GUARD.finditer(head):
        try:
            value, _ = json.JSONDecoder().raw_decode(head[match.end() :])
        except (ValueError, RecursionError):
            raise ValueError("禁入框请用 [左,上,宽,高]，多框用嵌套数组。") from None
        if not isinstance(value, list):
            raise ValueError("禁入框须为坐标数组。")  # noqa: TRY004 - HTTP input validation
        boxes.extend([value] if value and not isinstance(value[0], list) else value)
    for box in boxes:
        if (
            not isinstance(box, list)
            or len(box) != 4
            or not all(type(n) in (float, int) and 0 <= n <= 32768 for n in box)
        ):
            raise ValueError("每个禁入框需要四个非负数。")
        x, y, w, h = box
        if not w or not h or x + w > width or y + h > height:
            raise ValueError("禁入框越界或没有面积，请核对画幅。")
    return boxes


def columns(width, left, right, count, gutter, span):
    if not 1 <= span <= count or min(left, right, gutter) < 0:
        raise ValueError("请核对边距、沟宽、列数与跨列数。")
    col = (width - left - right - gutter * (count - 1)) / count
    if col <= 0:
        raise ValueError("边距和沟宽已占满画幅。")
    return col, col * span + gutter * (span - 1)


def title_width(width, left, right, price, gap):
    space = width - left - right - price - gap
    if min(left, right, price, gap) < 0 or space <= 0:
        raise ValueError("标题区不足，请减小边距或让价格另起一行。")
    return space


def em(text):
    return sum(0.7 if c in "0123456789" else 0.4 if c == " " else 1 for c in text)


def wrap(text, size, width, ts, *, conservative=True):
    """Keep currency, mixed model names and punctuation together, including literal spaces."""
    groups = []
    for part in UNIT.findall(text):
        if groups and (part[0] in CLOSING or part.isspace() or groups[-1][-1] in OPENING):
            groups[-1] += part
        else:
            groups.append(part)
    rows = []
    row = []
    units = 0
    capacity = width / (size * 1.05)
    for i, group in enumerate(groups):
        advance = em(group) if conservative else ts.width(group, size, "sans") / size
        if advance > capacity:
            return []
        if units + advance > capacity:
            # Balance the final line instead of leaving one ideograph alone.
            if i == len(groups) - 1 and len(group) == 1 and len(row) > 1 and em(row[-1]) + advance <= capacity:
                group = row.pop() + group
            rows.append("".join(row))
            row, units = [], 0
        row.append(group)
        units += advance
    rows.append("".join(row))
    if any(ts.width(line, size, "sans") * 1.05 > width for line in rows):
        return []
    return rows


def free_regions(width, height, avoid, left, right, pad):
    """Return clear horizontal bands and full-height columns alongside protected subjects."""
    for rotate in (False, True):
        start, end = (left, width - right) if rotate else (pad, height - pad)
        prev = start
        for box in sorted(avoid, key=lambda b: b[0 if rotate else 1]) + [[end, end, 0, 0]]:
            at, length = (box[0], box[2]) if rotate else (box[1], box[3])
            edge = min(end, math.floor(at))
            if edge > prev:
                yield (
                    (prev, pad, edge - prev, height - 2 * pad)
                    if rotate
                    else (left, prev, width - left - right, edge - prev)
                )
            prev = max(prev, math.ceil(at + length))


def editable(query):
    head, originals = inputs(query)
    dims = frames(head)
    if len(dims) != 1 or not dims[0][1] or not originals:
        raise ValueError(
            '请提供一个画布的像素宽高和逐条原文，例如 1080×1440，禁入框[520,380,500,820]，原文：["冰拿铁","¥28"]'
        )
    if len(originals) > 24:
        raise ValueError("最多 24 层，请分幅排样。")
    width, height = dims[0]
    avoid = avoid_boxes(head, width, height)
    scale = min(width, height)
    pad = round(scale * 0.06)
    left, right = margins(head, pad)
    if left + right >= width:
        raise ValueError("左右边距已占满画幅。")
    regions = sorted(set(free_regions(width, height, avoid, left, right, pad)), key=lambda b: (b[1], b[0], -b[2]))
    ts = Typesetter()
    # Price lists share a right edge. Compare this with stacked text on the same safe area.
    prices = {
        i
        for i, t in enumerate(originals)
        if i and re.fullmatch(AMOUNT, t, re.IGNORECASE) and re.search(r"[¥￥$€元折]", t)
    }
    pairable = {i for i in prices if i - 1 not in prices}
    # Keep a numbered menu entry together, with the larger gap before its index.
    indices = {i - 2 for i in pairable if i >= 2 and re.fullmatch(r"\d{1,3}[.、]?", originals[i - 2])}
    best = None
    for x, y, w, h in regions:
        for percent in range(12, 1, -1):
            base = round(scale * percent / 100)
            if base < 10 or (best and base <= best[0]):
                break
            for paired in [True, False] if pairable else [False]:
                price_size = max(10, round(base * 0.82))
                reserve = max((math.ceil(em(originals[i]) * price_size * 1.05) for i in pairable), default=0)
                top, layers = y, []
                for i, text in enumerate(originals):
                    is_title = i + 1 in pairable or (not pairable and not i)
                    size = price_size if i in prices else base if is_title else max(10, round(base * 0.52))
                    inline = paired and i in pairable
                    if i and (i in indices or (is_title and i - 1 not in indices)):
                        top += round(base * 0.45)
                    line_width = (
                        w - reserve - round(base * 0.4) if paired and is_title else reserve if inline else w
                    )
                    lines = wrap(text, size, line_width, ts)
                    row_top = layers[-1]["y"] + base - size if inline else top
                    step = math.ceil(size * 1.2)
                    if not lines or len(layers) + len(lines) > 24 or row_top + len(lines) * step > y + h:
                        break
                    for line in lines:
                        layers.append(
                            {
                                "text": line,
                                "x": x + w - reserve if inline else x,
                                "y": row_top,
                                "w": line_width,
                                "size": size,
                                "color": "#9B4526" if i in prices else "#123F39",
                            }
                        )
                        row_top += step
                    if not inline:
                        top = row_top + round(base * 0.22)
                else:
                    score = base / (1 + 0.55 * (len(layers) - len(originals)))
                    if not best or score > best[0]:
                        # Place short blocks in the upper third of the available space.
                        offset = max(0, (y + h - top) // 3)
                        for layer in layers:
                            layer["y"] += offset
                        best = score, layers
    if not best:
        raise ValueError("留白不足以完整排下原文。请扩大画幅、调整保护区或拆页。")
    layout = {"width": width, "height": height, "background": "#F6F1E6", "avoid": avoid, "layers": best[1]}
    # Use the portable verifier itself. No shared filenames or user-supplied command arguments.
    try:
        proc = subprocess.run(
            ["node", str(ROOT / "proof.cjs"), "--stdin"],
            input=json.dumps({"layout": layout, "originals": originals}),
            text=True,
            check=False,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("排样校验工具不可用，请检查服务端 Node.js 环境。") from None
    if proc.returncode:
        raise ValueError("排样未通过校验，请核对文字宽度与保护区。")
    return {"layout": layout, "svg": proc.stdout}


def cjk_report(query):
    head, originals = inputs(query)
    dims = frames(head)
    if not dims:
        return [
            ("相对字阶", "请补最窄展示宽度和像素单位。先用标题、价格、说明三档，价格带币种与条件整体另起一行。")
        ]
    width = number(head, "最窄(?:展示|显示)?宽度?", min(w for w, _ in dims))
    if not 1 <= width <= 32768:
        raise ValueError("请核对最窄宽度。")
    left, right = margins(head, round(width * 0.05))
    price = number(head, "价格区(?:宽度?)?|价格宽度?", 0)
    gap = number(head, "间隙|间隔", 0)
    space = title_width(width, left, right, price, gap)
    unit = "CSS px" if re.search(r"网页|界面|CSS", head, re.IGNORECASE) else "源图 px"
    result = [
        (
            "最窄版",
            f"按 {unit} 计算。总宽 {width} − 左 {left} − 右 {right} − 价格 {price} − 间隙 {gap}，标题可用 {space} px。未指定的边距为建议值。",
        )
    ]
    if not originals:
        return result + [("待核字", "请在最后补充原文数组，才能检查断行、价格和标点。")]
    ts = Typesetter()
    size = number(head, "标题字号|字号", max(16, round(width * 0.078)))
    if not 1 <= size <= 32768:
        raise ValueError("请核对字号。")
    amounts = [text for text in originals if re.fullmatch(AMOUNT, text, re.IGNORECASE)]
    required = max((math.ceil(ts.width(text, size, "sans") * 1.05) for text in amounts), default=0)
    minimum = math.ceil(ts.width(originals[0], size, "sans") * 1.05) + left + right + max(price, required) + gap
    font_name = "思源黑体" if ts.sans == SANS else "服务端配置字体"
    result.append(
        (
            "并排估算",
            f"首行标题与价格并排至少需 {minimum} px。按{font_name}测宽并留 5% 余量，换字体或缩放后请按实际显示尺寸复核。",
        )
    )
    for i, text in enumerate(originals):
        amount = bool(re.fullmatch(AMOUNT, text, re.IGNORECASE))
        role, font, weight, ink = (
            ("价格", size, 600, "强调色")
            if amount
            else ("标题", size, 600, "主色")
            if not i
            else ("说明", max(10, round(size * 0.65)), 400, "正文色")
        )
        available = price if amount else (space if not i else width - left - right)
        if amount and required > price:
            available = 0
        rows = wrap(text, font, available, ts, conservative=False) if available else []
        align = "靠右，首行基线对齐" if amount else "左对齐"
        if not rows:
            align = "另起一行，左对齐"
            rows = wrap(text, font, width - left - right, ts, conservative=False)
        if not rows:
            raise ValueError(f"「{text}」在建议字号下无法完整容纳，请扩大画幅或指定较小字号。")
        result.append(
            (
                role,
                f"{font}/{math.ceil(font * 1.3)} px · 字重 {weight} · {ink} · {align} · 段前 {0 if not i else round(size * 0.4)} px\n"
                + "\n".join(rows),
            )
        )
    return result


def grid_report(query):
    head = COPY.split(query, 1)[0]
    dims = frames(head)
    if not dims:
        return [
            (
                "待核尺寸",
                "建议先留两侧各 6%，标题与价格共用左边线，主体保留完整轮廓。请补各幅宽高、列数、边距、沟宽及遮挡区。",
            )
        ]
    chinese = "零一二三四五六七八九十"
    normalized = re.sub(
        r"十二|十[一二三四五六七八九]|[一二三四五六七八九十](?=\s*列)",
        lambda m: str(10 + chinese.index(m[0][1]) if len(m[0]) > 1 else chinese.index(m[0])),
        head,
    )
    count = number(normalized, "列数", None)
    match = re.search(r"(?<!跨)(?<!\d)(\d+)\s*列", normalized)
    count = count if count is not None else int(match[1]) if match else 6
    gutter = number(normalized, "沟宽|列间距|列沟", round(dims[0][0] * 0.02))
    span = number(normalized, "跨", max(1, count // 2))
    result = []
    marks = list(DIMENSIONS.finditer(head))
    for index, (width, height) in enumerate(dims):
        left, right = margins(head, round(width * 0.06))
        col, wide = columns(width, left, right, count, gutter, span)
        label = f"{width}×{height}" if height else f"宽 {width}"
        result.append(
            (
                label + " · 源图 px",
                (
                    f"单列 {col:.4g} px，跨 {span} 列 {wide:.5g} px（含 {span - 1} 道沟）。"
                    f"反算 {left} + {count} × {col:.6g} + {count - 1} × {gutter} + {right} ≈ {width}。"
                ),
            )
        )
        if not height:
            result.append(("待核高度", "补充高度后可校验坐标和保护区。"))
            continue
        frame = head
        if len(marks) > 1:
            frame = (
                head[: marks[0].start()]
                + head[marks[index].end() : marks[index + 1].start() if index + 1 < len(marks) else None]
            )
        avoid = (
            avoid_boxes(frame, width, height)
            if re.search(r"(?:禁入框|禁入区|保护区|保护框|avoid)\s*[:：=]?\s*\[", frame, re.IGNORECASE)
            else []
        )
        pad = round(min(width, height) * 0.06)
        horizontal = width > height
        x = round(width - right - (width - left - right) * 0.48)
        subject = avoid or (
            [[x, pad, width - right - x, height - 2 * pad]]
            if horizontal
            else [[left, round(height * 0.35), width - left - right, height - pad - round(height * 0.35)]]
        )
        usable = [
            r
            for r in free_regions(width, height, subject, left, right, pad)
            if min(r[2:]) >= 2 * pad and r[3] >= 4
        ]
        if not usable:
            raise ValueError(f"{label} 保护区占满可用空间，请为文字另留区域。")
        a, b, w, h = max(usable, key=lambda r: min(wide, r[2]) * r[3])
        block = min(w, math.floor(wide))
        if block <= 0:
            raise ValueError("列宽不足，请降低列数。")
        title = [a, b, block, int(h * 0.45)]
        price = [a, b + int(h * 0.53), block, int(h * 0.28)]
        result.append(
            (
                "左上原点 · [左,上,宽,高]",
                (
                    f"{'指定保护区' if avoid else '建议主体区'} {subject}\n标题 {title}\n价格与条件 {price}\n"
                    f"左边线 x={a}，{'横幅优先左右并排' if horizontal else '竖幅优先上下分区'}。文字框已避开保护区，只裁背景。"
                ),
            )
        )
    return result + [
        (
            "重排建议",
            "未给定的参数为建议值。逐幅保留主体和完整金额，最长品名放不下时先按语义断行，再把价格移到标题下方。组内间距小于组间间距。",
        )
    ]


def production_hint(key, query):
    """Only hand off measured constraints. Never print the report or source copy on artwork."""
    if key not in (CJK, GRID):
        return ""
    head = COPY.split(query, 1)[0]
    if not frames(head):
        return ""
    if key == CJK:
        return cjk_report(head)[0][1]
    return " ".join(f"{label} {note}" for label, note in grid_report(head) if "源图 px" in label)
