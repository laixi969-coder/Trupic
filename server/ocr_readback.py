"""Pixel-level OCR readback for delivered posters to catch price/date contradictions."""

import os
import re
from pathlib import Path
from threading import Lock

_ENGINE = None
_LOCK = Lock()

PRICE_RE = re.compile(r"(?:[¥￥]\s*([0-9]{1,6}(?:\.[0-9]{1,2})?)|([0-9]{1,6}(?:\.[0-9]{1,2})?)\s*元)")
WEEKDAY_RE = re.compile(r"(?:周|星期)([一二三四五六日天])")


def _norm_amount(raw):
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return ""
    if val <= 0:
        return ""
    s = f"{val:.2f}".rstrip("0").rstrip(".")
    return s


def _norm_weekday(raw):
    m = WEEKDAY_RE.search(str(raw or ""))
    if not m:
        return ""
    ch = "日" if m.group(1) == "天" else m.group(1)
    return "周" + ch


def _extract_prices(text):
    found = set()
    for a, b in PRICE_RE.findall(str(text or "")):
        norm = _norm_amount(a or b)
        if norm:
            found.add(norm)
    return found


def _extract_weekdays(text):
    found = set()
    for m in WEEKDAY_RE.finditer(str(text or "")):
        ch = "日" if m.group(1) == "天" else m.group(1)
        found.add("周" + ch)
    return found


def _get_engine():
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE
    with _LOCK:
        if _ENGINE is not None:
            return _ENGINE
        from rapidocr import RapidOCR
        _ENGINE = RapidOCR()
        return _ENGINE


def read_image_text(image_path):
    """Return list of recognized text lines from an image file using RapidOCR."""
    engine = _get_engine()
    res = engine(str(image_path))
    txts = getattr(res, "txts", None)
    if txts:
        return [str(t).strip() for t in txts if str(t).strip()]
    if isinstance(res, tuple) and res and res[0]:
        return [str(item[1]).strip() for item in res[0] if len(item) >= 2 and str(item[1]).strip()]
    return []


def expected_facts(spec, cp):
    plan = (spec or {}).get("plan") or {}
    offer = plan.get("merchantOffer") or {}
    prices = set()
    weekdays = set()
    if offer.get("amount"):
        norm = _norm_amount(offer["amount"])
        if norm:
            prices.add(norm)
    if offer.get("weekday"):
        wd = _norm_weekday(offer["weekday"])
        if wd:
            weekdays.add(wd)
    for field in ("dealLine", "offer", "terms"):
        val = (cp or {}).get(field)
        if val:
            prices |= _extract_prices(val)
            weekdays |= _extract_weekdays(val)
    return prices, weekdays


def verify_poster_pixels(poster_path, spec, cp, reader=None):
    """Verify rendered poster pixels do not contradict confirmed offer price or weekday."""
    if os.getenv("TRUPIC_OCR_READBACK", "1").lower() in ("0", "false", "off"):
        return {"status": "disabled", "reason": "像素读回已关闭", "observed": []}
    expected_prices, expected_days = expected_facts(spec, cp)
    if not expected_prices and not expected_days:
        return {"status": "skipped", "reason": "无活动价格或日期需像素读回", "observed": []}
    path = Path(poster_path)
    if not path.is_file():
        return {"status": "skipped", "reason": "未找到成品海报文件", "observed": []}
    try:
        lines = (reader or read_image_text)(path)
    except Exception as exc:
        return {"status": "unavailable", "reason": f"像素读回暂不可用：{str(exc)[:80]}", "observed": []}
    joined = " ".join(lines)
    observed_prices = _extract_prices(joined)
    observed_days = _extract_weekdays(joined)

    # Also catch bare decimal prices like "18.90" when an expected price has decimals.
    if not observed_prices and expected_prices:
        for num in re.findall(r"\b(\d{1,5}\.\d{1,2})\b", joined):
            norm = _norm_amount(num)
            if norm:
                observed_prices.add(norm)

    if expected_prices and observed_prices:
        if not (expected_prices & observed_prices):
            got = "、".join("¥" + p for p in sorted(observed_prices))
            want = "、".join("¥" + p for p in sorted(expected_prices))
            return {
                "status": "mismatch",
                "reason": f"成品图面读回价格为 {got}，与已确认价格 {want} 不一致。",
                "observed": lines[:20],
            }
    if expected_days and observed_days:
        if not (expected_days & observed_days):
            got = "、".join(sorted(observed_days))
            want = "、".join(sorted(expected_days))
            return {
                "status": "mismatch",
                "reason": f"成品图面读回日期为 {got}，与已确认日期 {want} 不一致。",
                "observed": lines[:20],
            }
    return {
        "status": "pass",
        "reason": "像素文字读回与已确认活动条件一致。",
        "observed": lines[:20],
    }
