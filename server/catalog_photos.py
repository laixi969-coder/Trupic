"""Apply the same raster contract to the bundle form and the merchant's written brief."""

import re

from .design import visual_requests


SHOP_PAGES = {"ecommerce_listing", "detail_page"}
PIXELS = re.compile(r"(?:导出|输出|出图|每张|画布|像素尺寸)[为按至到成：:\s]*(\d{3,5})\s*[×xX*]\s*(\d{3,5})(?!\d)|(?<!\d)(\d{3,5})\s*[×xX*]\s*(\d{3,5})\s*(?:像素|px)", re.I)


def listing_size(brief):
    match = PIXELS.search(visual_requests(brief))
    if match:
        w, h = map(int, (match.group(1) or match.group(3), match.group(2) or match.group(4)))
        if not (320 <= min(w, h) and max(w, h) <= 4320 and .5 <= w / h <= 2):
            raise ValueError("列表单图短边至少 320 像素，长边最多 4320 像素，宽高比支持 1:2 到 2:1。")
        return w, h


def prepare_page(spec, workflow, role, brief, facts):
    plan = spec["plan"]
    plan["bundleSkill"] = workflow
    plan["productFacts"] = list(dict.fromkeys(v.strip() for v in facts if v.strip()))
    out = plan["output"]
    if workflow == "detail_page" and role == "longpage":
        # Three square screens scroll as a single image. Preserve the chosen short edge.
        width = out["resolution"]
        out.update(width=width, height=3 * width)
    elif workflow == "ecommerce_listing" and spec["kind"] == "poster":
        if target := listing_size(brief):
            out.update(width=target[0], height=target[1])


def clean_listing_copy(spec, draft):
    if spec["plan"].get("bundleRole") == "listing_main":
        draft.update(title="", body="", cta="", offer="", terms="")
