"""Product views of creation records. Signed production snapshots keep their full routing data."""

import re


_LEGACY_COPY_CREDIT = re.compile(
    r"(?<=仅以原需求和商家资料作为经营事实依据。) 按 hiccai-wenan v[\d.]+ 的「[^」\n]*」要求成稿并核对。"
)


def method_names(methods):
    return [
        {"name": "静态海报精修" if method.get("id") == "aesthetic-upgrade" else method["name"],
         "status": method["status"]}
        for method in methods if isinstance(method, dict) and method.get("name") and method.get("status")
    ]


def creation_plan(plan):
    view = dict(plan)
    if methods := plan.get("skillPlan"):
        view["skillPlan"] = {"skills": method_names(methods.get("skills", []))}
        if guide := methods.get("commercialVisuals"):
            view["skillPlan"]["commercialVisuals"] = guide
        if craft := methods.get("visualCraft"):
            view["skillPlan"]["visualCraft"] = {key: craft[key] for key in ("label", "name", "pillarLabel", "visual") if key in craft}
    if cap := plan.get("capability"):
        view["capability"] = {key: value for key, value in cap.items() if key != "dependencies"}
    if art := plan.get("posterArt"):
        view["posterArt"] = {key: val for key, val in art.items() if key not in ("skill", "methods", "revision", "reference")}
    if bp := plan.get("autoBlueprint"):
        view["autoBlueprint"] = {key: bp[key] for key in ("id", "name", "category", "tag", "image") if key in bp}
    if brief := plan.get("promptBrief"):
        prompts = brief.get("prompts") or {}
        if "copy" in prompts:
            view["promptBrief"] = {**brief, "prompts": {**prompts, "copy": _LEGACY_COPY_CREDIT.sub("", prompts["copy"])}}
    return view


def work_copy(draft):
    view = dict(draft)
    for field in ("writingSkill", "supplementSkill"):
        if receipt := draft.get(field):
            view[field] = {k: receipt[k] for k in ("mode", "closingHook") if k in receipt}
    return view


def quality_checks(checks):
    """Older work versions stored credit lines together with their user-visible checks."""
    result = []
    for row in checks:
        label, detail = row.get("label"), row.get("detail")
        if label not in ("文案 Skill", "海报美术指导", "商业视觉制作方法") or not isinstance(detail, str):
            result.append(row)
            continue
        parts = detail.split(" · ", 2)
        if label == "文案 Skill":
            row = {**row, "label": "文案核对", "detail": parts[1] if len(parts) > 1 else "已核对文案。"}
        elif label == "海报美术指导" and parts[0].startswith("hiccai-poster") and len(parts) > 1:
            row = {**row, "detail": " · ".join(parts[1:])}
        elif label == "商业视觉制作方法" and len(parts) == 3 and re.search(r"（\d{4}）$", parts[1]):
            row = {**row, "detail": parts[0] + " · " + parts[2]}
        result.append(row)
    return result


def audit_entry(row, method_labels):
    if row["action"] in ("启用技能", "停用技能", "固定测试技能", "灰度发布技能", "发布技能", "回退技能"):
        method, _, revision = row["target"].partition(" · ")
        if method in method_labels:
            label = method_labels[method]
            return {**row, "target": f"{label} · 修订 {revision}" if revision.isdigit() else label}
    return row
