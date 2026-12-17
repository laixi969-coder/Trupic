"""The pinned hiccai-haibao art direction used by the planner and image model."""

import re
from pathlib import Path

ID = "hiccai-haibao"
AESTHETIC = "aesthetic-upgrade"
REVISION = "1d66aec908cc15d469c247259bfe2349d997e299"
ROOT = Path(__file__).resolve().parents[1] / ".agents/skills" / ID


def section(file, heading, root=ROOT):
    text = (root / file).read_text(encoding="utf-8")
    return text.split("## " + heading + "\n", 1)[1].split("\n## ", 1)[0].strip()


# Reference material is for the planner. The image model receives its chosen direction.
PLANNING = re.sub(r"\[[^]]+\]\([^)]+\)", "", section("SKILL.md", "从简报排到画面")).replace("**", "")
PHOTO_LETTERING = section("SKILL.md", "独立标题和商家自己的照片")
TITLE_DRAWING = section("SKILL.md", "单独绘制标题字稿")
LAYOUT = section("references/layout.md", "用实稿定网格").split("\n|", 1)[0].strip()
COLOR = section("references/color.md", "起稿时做四个决定")
MECHANISMS = (ROOT / "references/mechanisms.md").read_text(encoding="utf-8")
EDITORIAL = section("references/editorial-kv.md", "1. 按主题选一种编辑原型（不混搭、不复刻上一轮）")
SKETCH = section("references/directions.md", "选择构图", ROOT.parent / AESTHETIC)
POSTER_BRIEF = section("references/posters.md", "生图提示词骨架", ROOT.parent / AESTHETIC)
VISUAL_LAYOUT = section("SKILL.md", "按画面选法", ROOT.parent / "trupic-visual-layout")


def planner_guidance(plan):
    guidance = [direction(plan), PLANNING, LAYOUT, COLOR, MECHANISMS]
    skills = plan["skillPlan"]
    if plan.get("artTitleModel") or (plan.get("posterRecipe") and plan.get("visualSource") == "photograph"):
        guidance.append(PHOTO_LETTERING)
    if re.search(r"杂志|编辑风|概念\s*(?:海报|KV)|展览|时装封面", plan["original"], re.I):
        guidance.append(EDITORIAL)
    if aesthetic := skills.get("posterAesthetic"):
        guidance.extend((aesthetic["image"], SKETCH, POSTER_BRIEF))
        if aesthetic.get("layout"):
            for key in ("commercialVisuals", "visualCraft"):
                if visual := (skills.get(key) or {}).get("visual"):
                    guidance.append(visual)
    guidance.extend(m["guide"] for m in skills.get("designMethods", []))
    return list(dict.fromkeys(guidance))


def selected(plan):
    return (plan.get("skillPlan") or {}).get("posterDesign") or {}


def direction(plan):
    guide = selected(plan)
    return guide.get("image", "")
