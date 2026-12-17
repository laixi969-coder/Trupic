"""One source for design consults and incremental poster/copy stage instructions."""

import json
import re
from pathlib import Path

from .design import visual_requests

ROOT = Path(__file__).resolve().parents[1] / ".agents/skills/trupic-creative-library/references/design"
METHODS = json.loads((ROOT / "methods.json").read_text())
VERSION = "1.0.0"
COPY = re.compile(r"(?:原文|原稿文字|逐行文案|定稿文案|(?<!状态)(?<!重试)文案)\s*[:：]\s*")
UI = "custom_ojo_interface_states"
TYPE = "custom_ojo_editable_type"
CJK = "custom_ojo_cjk_typesetting"
GRID = "custom_ojo_grid_reflow"


def interface_skill():
    item = METHODS[UI]
    return {
        "id": item["owner"],
        "name": item["name"],
        "category": "基础设计",
        "status": "integrated",
        "version": VERSION,
        "source": {"title": "TruPic Design Skills · 06", "kind": "公开方法适配", "definitionAvailable": True},
        "inputs": ["任务入口与目标", "可选界面截图"],
        "output": "六态审查与验收步骤",
        "instructions": {"copy": item["guide"], "image": "", "video": "", "qa": item["qa"]},
        "limits": "截图只支持可见事实，操作行为需实测。",
        "match": [],
        "workflow": None,
    }


def enabled(key, overrides):
    item = METHODS[key]
    deps = [key, item["owner"]]
    if item["kind"] == "poster":
        deps.append("poster_design")
    return all((overrides or {}).get(k, {}).get("enabled", True) for k in deps)


def picks(overrides):
    return [
        {"label": m["label"], "group": "设计校样", "query": m["example"], "draft": True}
        for key, m in METHODS.items()
        if enabled(key, overrides)
    ]


def intent(text):
    # A title, a verbatim price list or a rejected direction is data, never an activation.
    head = COPY.split(text, 1)[0]
    head = re.sub(r'「[^」]*」|“[^”]*”|"[^"]*"', "", head)
    head = re.sub(r"(?:但(?:是)?要|改用|换成)", "，", head)
    head = re.sub(r"(?:无需|不必|别做|别加|跳过|不做|取消|不考虑|不加)[^，,。；;！？\n]*", "", head)
    return visual_requests(head).lower()


def matches(text, kind=None):
    brief = intent(text)
    if re.search(r"(?:只|仅)(?:做|换|改|调整|看)?(?:配色|颜色|品牌一致性)", brief):
        return []
    return [
        k
        for k, m in METHODS.items()
        if (not kind or kind == m["kind"]) and any(word.lower() in brief for word in m["match"])
    ]


def review_request(text, kind=None):
    """Dedicated reports win over incidental wording, while real production stays in the studio."""
    keys = matches(text)
    if not keys or kind == "video":
        return []
    if TYPE in keys:
        return [TYPE]
    if UI in keys:
        return [UI]
    if re.search(r"只(?:要|做|给)(?:文字|建议|评审|校样)|不(?:出图|要生图)", text):
        return keys
    if kind in ("poster", "copy") or re.search(
        r"(?:制作|生成|做|出|画|设计|重做|修改|改成|来一张|要一张)[^，,。；;！？\n]{0,16}(?:海报|主图|封面|横幅|视频|套图)|直接出图",
        intent(text),
    ):
        return []
    return keys
