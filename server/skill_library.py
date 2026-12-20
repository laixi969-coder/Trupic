"""Versioned local method library; reserved methods are never executable routes."""

import copy
import json
import re
from pathlib import Path

from . import business_skills, cinematic_ad, design_methods, design_proof, haibao
from .design import KEEP_SOURCE_LIGHT, direction, visual_requests

CATALOG_PATH = (
    Path(__file__).resolve().parents[1]
    / ".agents/skills/trupic-creative-library/references/catalog.json"
)
CATALOG = (
    json.loads(CATALOG_PATH.read_text())["skills"]
    + [design_methods.interface_skill()]
    + business_skills.catalog_entries()
)
BY_ID = {item["id"]: item for item in CATALOG}
COMMERCIAL_SKILL = "trupic-commercial-visuals"
COMMERCIAL_REFS = CATALOG_PATH.parents[2] / COMMERCIAL_SKILL / "references"
VISUAL_CRAFT_REFS = CATALOG_PATH.parents[2] / "trupic-visual-craft" / "references"
VISUAL_CRAFT_METHODS = json.loads((VISUAL_CRAFT_REFS / "craft_methods.json").read_text(encoding="utf-8"))
VISUAL_MODES = json.loads((COMMERCIAL_REFS / "production.json").read_text(encoding="utf-8"))
STUDIES = [case for case in json.loads((COMMERCIAL_REFS / "cases.json").read_text(encoding="utf-8"))
           if case["status"] == "tutorial"]
STUDY_ID = re.compile(r"(?:课程|课例|案例|教程)[#编号第：:\s]*(\d{4})(?!\d)")
FORMAT_TERMS = {"新品预热", "列表套图", "商品列表图", "电商套图", "商品详情长页", "详情长图",
                "卖点海报", "卖点图", "品牌物料", "品牌规范", "品牌识别", "产品片"}


def visual_craft_for(plan, kind):
    """Select one of the 6 visual craft methods when a brief matches affirmatively."""
    if kind != "poster":
        return None
    original = plan.get("original", "")
    positive = visual_requests(original)
    if not positive:
        return None
    rejected = re.findall(
        r"(?:不要|避免|禁止|不用|别用|不想|不需要|不使用|不采用)([^，,。；;！？\n]*)",
        original,
    )
    best, best_score = None, (0, 0)
    for method in VISUAL_CRAFT_METHODS.values():
        pattern = method.get("match", "")
        if not pattern:
            continue
        if any(re.search(pattern, clause, re.I) for clause in rejected):
            continue
        hits = re.findall(pattern, positive, re.I)
        if not hits:
            continue
        score = (len(hits), sum(len(h) for h in hits))
        if score > best_score:
            best, best_score = method, score
    return best or VISUAL_CRAFT_METHODS.get(plan.get("posterRecipe", {}).get("craftMethod"))


def study_for(plan, kind):
    media = {"poster": "image", "video": "video"}.get(kind)
    if not media:
        return None
    original = plan.get("original", "")
    positive = visual_requests(original)
    keep_light = KEEP_SOURCE_LIGHT.search(original)
    rejected = re.findall(r"(?:不要|避免|禁止|不用|别用|不想|不需要|不使用|不采用)([^，,。；;！？\n]*)", original)
    def normalize(value):
        return re.sub(r"\s+", "", value).casefold()

    brief = normalize(positive)
    exclusions = [normalize(v) for v in rejected]
    explicit = STUDY_ID.search(positive)
    detail = plan.get("markedDetail") or {}
    context = normalize("。".join(filter(None, [
        plan.get("promotedItem") or (plan.get("profile") or {}).get("product"),
        detail.get("label"),
    ])))
    best, best_score = None, (0, 0, 0)
    for study in STUDIES:
        if study["media"] not in (media, "both") or (keep_light and study.get("light")):
            continue
        title = normalize(study["title"])
        terms = [normalize(tag) for tag in study["keywords"]]
        if any(term in clause or (len(clause) >= 2 and clause in term)
               for clause in exclusions for term in [title, *terms]):
            continue
        if explicit:
            if study["id"] == explicit.group(1):
                return study
            continue
        # A named product or technique is more informative than the output format.
        hits = [term for term in terms if term in brief or term in context]
        score = (len(title) if title in brief else 0, sum(1 if t in FORMAT_TERMS else 5 for t in hits),
                 sum(len(t) for t in hits))
        if score > best_score:
            best, best_score = study, score
    return best


def commercial_mode(plan, kind, workflow, brief, study):
    """Prefer the requested deliverable. A course can refine it but cannot change the medium."""
    if kind not in ("poster", "video"):
        return None
    if not workflow and re.search(r"生日(?:邀请函|请柬)|婚礼请柬|家庭相册|家庭合照", brief) and not re.search(
        r"商品|产品|促销|品牌|广告|门店|课例|教程|课程", brief
    ):
        return None
    for mode, guide in VISUAL_MODES.items():
        if workflow in guide["workflows"]:
            if kind == "video":
                return "motion"
            return "product" if mode == "motion" else mode
    for mode, guide in VISUAL_MODES.items():
        if guide.get("match") and re.search(guide["match"], brief, re.I):
            return "motion" if kind == "video" else mode
    if study:
        if kind == "video":
            return "motion"
        return next(mode for mode, guide in VISUAL_MODES.items() if guide["label"] == study["categories"][0])
    if (re.search(r"商品|产品|新品|上新|推广|营销|宣传|广告|品牌|卖点|门店|顾客|带货", brief)
            or plan.get("promotedItem") or direction(brief, plan.get("profile") or {})[0] != "general"
            or (plan.get("profile") or {}).get("product")):
        return "motion" if kind == "video" else "advertising"
    return None


def packages(c):
    return {
        r["id"]: json.loads(r["definition"])
        for r in c.execute("SELECT * FROM skill_package")
    }


def import_package(c, actor, package):
    from .store import dump, now

    keys = {"id", "name", "kind", "match", "requires", "instructions", "reason"}
    if not isinstance(package, dict) or set(package) != keys:
        raise ValueError(
            "文件应包含技能标识、名称、媒介、匹配词、依赖、四项指导与修订原因。"
        )
    skill, name, kind = (package[k] for k in ("id", "name", "kind"))
    if isinstance(skill, str) and skill in design_methods.METHODS:
        owner = BY_ID[design_methods.METHODS[skill]["owner"]]["name"]
        raise ValueError(f"此方法已并入「{owner}」，无需重复上传。")
    if not isinstance(skill, str) or not re.fullmatch(r"custom_[a-z0-9_]{1,48}", skill):
        raise ValueError("技能标识须以 custom_ 开头，使用小写字母、数字和下划线。")
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 60
        or kind not in ("copy", "poster", "video")
    ):
        raise ValueError("请核对技能名称与适用媒介。")
    match, deps = package["match"], package["requires"]
    if (
        not isinstance(match, list)
        or not 1 <= len(match) <= 12
        or any(not isinstance(w, str) or not 1 <= len(w.strip()) <= 40 for w in match)
    ):
        raise ValueError("请提供 1–12 个匹配商家需求的关键词。")
    if (
        not isinstance(deps, list)
        or len(deps) > 8
        or any(
            not isinstance(d, str) or d not in BY_ID or BY_ID[d]["status"] == "reserve"
            for d in deps
        )
    ):
        raise ValueError("依赖须为已接入的内置技能。")
    existing = packages(c).get(skill)
    definition = dict(
        id=skill,
        name=name.strip(),
        media=kind,
        match=[w.strip() for w in match],
        requires=list(dict.fromkeys(deps)),
        status="integrated",
        version="1",
        category="上传技能",
        inputs=["商家需求"],
        output={"copy": "推广文案", "poster": "营销海报", "video": "宣传短片"}[kind],
        instructions=dict.fromkeys(("copy", "image", "video", "qa"), ""),
        limits="按关键词匹配已启用版本。",
        source=dict(
            title=name.strip(),
            kind="运营上传",
            observed=now()[:10],
            definitionAvailable=True,
        ),
    )
    if existing and any(
        existing[k] != definition[k] for k in ("name", "media", "match", "requires")
    ):
        raise ValueError("同一技能的适用范围和依赖须一致，变更时请使用新的技能标识。")
    if not existing:
        c.execute("INSERT INTO skill_package VALUES(?,?)", (skill, dump(definition)))
    manage_version(c, actor, {**package, "action": "test"})


def catalog(c=None, *, public=False):
    items = copy.deepcopy(CATALOG)
    if not public:
        for item in items:
            related = [m for m in design_methods.METHODS.values() if m["owner"] == item["id"]]
            if related:
                item["designMethods"] = copy.deepcopy(related)
    if c is not None:
        items.extend(packages(c).values())
        disabled = {
            r[0] for r in c.execute("SELECT skill FROM skill_switch WHERE enabled=0")
        }
        for item in items:
            item["enabled"] = item["id"] not in disabled
            versions = c.execute(
                "SELECT * FROM skill_version WHERE skill=? ORDER BY n DESC",
                (item["id"],),
            )
            item["versions"] = []
            for row in versions:
                version = dict(
                    row,
                    instructions=json.loads(row["instructions"]),
                    tests=json.loads(row["tests"]),
                )
                item["versions"].append(version)
                if version["status"] == "live":
                    item.update(
                        version=f"{item['version']}+{version['n']}",
                        instructions=version["instructions"],
                    )
    if public:
        return [{k: v for k, v in item.items() if k not in ("source", "version", "match", "requires")} for item in items]
    return items


def snapshot(ids, overrides=None):
    library = BY_ID | (overrides or {})
    selected = [library[key] for key in dict.fromkeys(ids)]
    selected = [item for item in selected if item.get("enabled", True)]
    if any(item["status"] == "reserve" for item in selected):
        raise ValueError("该技能目前只储备方法，尚未接入成品生成。")
    return {
        "version": 1,
        "skills": [
            {
                k: copy.deepcopy(item[k])
                for k in ("id", "name", "version", "source", "status")
            }
            for item in selected
        ],
        "instructions": {
            stage: [
                item["instructions"][stage]
                for item in selected
                if item["instructions"][stage]
            ]
            for stage in ("copy", "image", "video", "qa")
        },
        "limits": [item["limits"] for item in selected],
    }


def effective_versions(c, tenant):
    from .creative import uidnum

    pilot = uidnum(tenant) % 100 < 10
    result = {}
    library = BY_ID | packages(c)
    for row in c.execute(
        "SELECT * FROM skill_version WHERE status IN ('live','pilot') ORDER BY (status='pilot')"
    ):
        if row["status"] == "pilot" and not pilot:
            continue
        base = library[row["skill"]]
        result[base["id"]] = dict(
            base,
            version=f"{base['version']}+{row['n']}",
            instructions=json.loads(row["instructions"]),
        )
    for row in c.execute("SELECT skill FROM skill_switch WHERE enabled=0"):
        key = row["skill"]
        if key in library:
            result[key] = {**result.get(key, library[key]), "enabled": False}
    return result


def manage_version(c, actor, data):
    from .creative import RISK, UNKNOWN, prepare
    from .prompt_agent import optimize
    from .store import audit, dump, now

    skill = data.get("id")
    library = BY_ID | packages(c)
    if (
        not isinstance(skill, str)
        or skill not in library
        or library[skill]["status"] == "reserve"
    ):
        raise ValueError("请选择已接入的技能。")
    base = library[skill]
    action = data.get("action")
    if action in ("enable", "disable"):
        c.execute(
            "INSERT OR REPLACE INTO skill_switch VALUES(?,?)",
            (skill, int(action == "enable")),
        )
        audit(c, actor, "启用技能" if action == "enable" else "停用技能", skill)
        return
    if action == "test":
        reason, instructions = data.get("reason"), data.get("instructions")
        stages = base["instructions"]
        if (
            not isinstance(reason, str)
            or not reason.strip()
            or len(reason) > 220
            or not isinstance(instructions, dict)
            or set(instructions) != set(stages)
        ):
            raise ValueError("请填写更新原因和各阶段的方法。")
        if any(
            not isinstance(v, str)
            or len(v) > 900
            or (bool(stages[k]) and not v.strip())
            for k, v in instructions.items()
        ):
            raise ValueError("已接入阶段的方法不能为空，每项最多 900 字。")
        instructions = {k: v.strip() for k, v in instructions.items()}
        if (
            "media" in base
            and not instructions[
                {"poster": "image", "copy": "copy", "video": "video"}[base["media"]]
            ]
        ):
            raise ValueError("请填写与适用媒介对应的创作指导。")
        live = c.execute(
            "SELECT instructions FROM skill_version WHERE skill=? AND status='live'",
            (skill,),
        ).fetchone()
        current = json.loads(live[0]) if live else stages
        if current == instructions:
            raise ValueError("请先修改至少一项创作指导。")
        tests = [
            {
                "name": "真实性门槛",
                "ok": not any(
                    RISK.search(v) or UNKNOWN.search(v) for v in instructions.values()
                ),
            }
        ]
        candidate = dict(base, instructions=instructions)
        for brief, kind in (
            ("为台球室制作周末邀约海报", "poster"),
            ("用奶茶照片做一条上新短片", "video"),
            ("给火锅店老客写一封邀请", "copy"),
        ):
            plan = prepare(
                brief,
                {},
                [],
                {"id": "baseline", "method": "moment", "name": "固定测试"},
            )
            samples = []
            for variant in (dict(base, instructions=current), candidate):
                trial = copy.deepcopy(plan)
                trial["skillPlan"] = snapshot([skill], {skill: variant})
                optimize({"plan": trial, "kind": kind, "asset": ""}, infer=False)
                prompts = trial["promptBrief"]["prompts"]
                samples.append(prompts)
                if variant is candidate:
                    ok = bool(prompts) and all(
                        instructions[k] in v for k, v in prompts.items()
                    )
            tests.append(
                {
                    "name": brief,
                    "ok": ok,
                    "changed": [k for k in prompts if samples[0][k] != samples[1][k]],
                }
            )
        n = c.execute(
            "SELECT COALESCE(MAX(n),0)+1 FROM skill_version WHERE skill=?", (skill,)
        ).fetchone()[0]
        c.execute(
            "INSERT INTO skill_version VALUES(?,?,?,?,?,?,?,NULL)",
            (
                skill,
                n,
                dump(instructions),
                reason.strip(),
                dump(tests),
                "tested" if all(t["ok"] for t in tests) else "failed",
                now(),
            ),
        )
    elif action in ("pilot", "release", "rollback"):
        n = data.get("n")
        if type(n) is not int or n < 0 or (not n and action != "rollback"):
            raise ValueError("请选择要启用的版本。")
        if n:
            row = c.execute(
                "SELECT tests,status FROM skill_version WHERE skill=? AND n=?",
                (skill, n),
            ).fetchone()
            if (
                not row
                or row["status"] == "failed"
                or not all(t["ok"] for t in json.loads(row["tests"]))
            ):
                raise ValueError("此版本没有通过固定测试。")
            if action == "pilot" and row["status"] == "live":
                raise ValueError("此版本已全量启用。")
        if action == "pilot":
            c.execute(
                "UPDATE skill_version SET status='archived' WHERE skill=? AND status='pilot'",
                (skill,),
            )
        else:
            c.execute(
                "UPDATE skill_version SET status='archived' WHERE skill=? AND status IN ('live','pilot')",
                (skill,),
            )
        if n:
            c.execute(
                "UPDATE skill_version SET status=?,published=? WHERE skill=? AND n=?",
                ("pilot" if action == "pilot" else "live", now(), skill, n),
            )
    else:
        raise ValueError("请选择有效的版本操作。")
    audit(
        c,
        actor,
        {
            "test": "固定测试技能",
            "pilot": "灰度发布技能",
            "release": "发布技能",
            "rollback": "回退技能",
        }[action],
        f"{skill} · {n}",
    )


def knowledge_methods(animation, overrides, format_kind=None):
    if animation:
        ids = ("knowledge_motion", "knowledge_film_edit")
    else:
        ids = ("knowledge_drawing", "knowledge_vector")
    selected = snapshot(ids, overrides)
    if len(selected["skills"]) != len(ids):
        raise ValueError("此科普形式已在技能库停用，请选择其他形式。")
    return selected


def attach(plan, kind, workflow=None, overrides=None):
    if kind == "video" and plan.get("knowledgeVisual"):
        plan["skillPlan"] = knowledge_methods(True, overrides)
        return plan["skillPlan"]
    if workflow:
        ids = [workflow]
        if workflow in ("launch", "promotion", "social", "live", "motion"):
            ids.insert(0, "poster_design")
        if kind == "video":
            ids.extend(("video_storyboard", "openmontage-product-video"))
    else:
        ids = ["poster_design"] if kind in ("poster", "video") else []
        if kind == "video":
            ids.extend(("video_storyboard", "openmontage-product-video"))
        if kind == "poster":
            brief = visual_requests(plan.get("original", "")).lower()
            ids.extend(
                item["id"]
                for item in CATALOG
                if item["status"] == "integrated"
                and any(word.lower() in brief for word in item["match"])
            )
    brief = visual_requests(plan.get("original", "")).lower()
    craft = visual_craft_for(plan, kind)
    if craft:
        ids.append(craft["id"])
    study = study_for(plan, kind)
    mode = commercial_mode(plan, kind, workflow, brief, study)
    if mode:
        ids.append(COMMERCIAL_SKILL)
    cinematic_preset = cinematic_ad.select_preset(plan) if cinematic_ad.matches(plan, kind) else None
    if cinematic_preset:
        ids.append(cinematic_ad.SKILL_ID)
    if kind == "poster" and not plan.get("knowledgeVisual") and not plan.get("bundleRole"):
        ids.extend((haibao.ID, haibao.AESTHETIC))
    methods = []
    if kind in ("poster", "copy") and not plan.get("knowledgeVisual"):
        for key in design_methods.matches(plan.get("original", ""), kind):
            if not design_methods.enabled(key, overrides):
                continue
            item = design_methods.METHODS[key]
            ids.append(item["owner"])
            if kind == "poster":
                ids.append("poster_design")
                measured = design_proof.production_hint(key, plan["original"])
                guide = item["guide"] + (" 排版依据，勿印到图上。" + measured if measured else "")
                qa, version = item["qa"], design_methods.VERSION
            else:
                ui = (overrides or {}).get(item["owner"], BY_ID[item["owner"]])
                guide, qa, version = ui["instructions"]["copy"], ui["instructions"]["qa"], ui["version"]
            methods.append(dict(id=key, name=item["name"], version=version, guide=guide, qa=qa))
    for item in (overrides or {}).values():
        if item.get("id") in design_methods.METHODS:
            continue
        if (
            item.get("enabled", True)
            and item.get("media") == kind
            and all(
                (overrides or {}).get(dep, {}).get("enabled", True)
                for dep in item["requires"]
            )
            and any(word.lower() in brief for word in item["match"])
        ):
            ids.extend([*item["requires"], item["id"]])
    chosen = snapshot(ids, overrides)
    if methods:
        # Copy guidance belongs to the independently versioned interface skill.
        if kind == "poster":
            chosen["instructions"]["image"].extend(m["guide"] for m in methods)
            chosen["instructions"]["qa"].extend(m["qa"] for m in methods)
        chosen["designMethods"] = methods
    chosen_ids = [item["id"] for item in chosen["skills"]]
    library = BY_ID | (overrides or {})
    if haibao.AESTHETIC in chosen_ids:
        item = library[haibao.AESTHETIC]
        chosen["posterAesthetic"] = dict(id=item["id"], version=item["version"], image=item["instructions"]["image"],
                                         qa=item["instructions"]["qa"], layout=haibao.VISUAL_LAYOUT)
    if haibao.ID in chosen_ids:
        guide = library[haibao.ID]["instructions"]
        chosen["posterDesign"] = dict(
            id=haibao.ID, revision=haibao.REVISION, image=guide["image"], qa=guide["qa"],
            additional=[library[key]["instructions"]["image"] for key in chosen_ids
                        if key.startswith("custom_") and library[key]["instructions"]["image"]],
        )
    if craft and any(item["id"] == craft["id"] for item in chosen["skills"]):
        live_craft = (overrides or {}).get(craft["id"])
        live_inst = (live_craft or {}).get("instructions") or {}
        chosen["visualCraft"] = {
            "id": craft["id"],
            "name": craft["name"],
            "label": craft["label"],
            "pillar": craft["pillar"],
            "pillarLabel": craft["pillarLabel"],
            "styleHint": craft["styleHint"],
            "copy": live_inst.get("copy") or craft["copy"],
            "visual": live_inst.get("image") or craft["visual"],
            "qa": live_inst.get("qa") or craft["qa"],
            "source": copy.deepcopy(craft["source"]),
        }
    if mode and any(item["id"] == COMMERCIAL_SKILL for item in chosen["skills"]):
        guide = VISUAL_MODES[mode]
        role = guide.get("roles", {}).get(plan.get("bundleRole"), {})
        method = {key: role.get(key, guide[key]) for key in ("label", "copy", "visual", "qa")}
        if study and role.get("useCase", True):
            chosen["study"] = {k: study[k] for k in ("id", "title", "source", "direction", "light", "detail") if k in study}
            method["visual"] = study["direction"]
        elif mode == "product" and KEEP_SOURCE_LIGHT.search(plan.get("original", "")):
            method["visual"] = guide["sourceLight"]
        chosen["commercialVisuals"] = {"mode": mode, **method}
        stage = "image" if kind == "poster" else "video"
        chosen["instructions"]["copy"].append(method["copy"])
        chosen["instructions"][stage].append(method["visual"])
        chosen["instructions"]["qa"].append(method["qa"] + (method["visual"] if "study" in chosen else ""))
    if cinematic_preset and any(item["id"] == cinematic_ad.SKILL_ID for item in chosen["skills"]):
        chosen["cinematicAd"] = {
            "id": cinematic_preset["id"],
            "label": cinematic_preset["label"],
            "cameraStyle": cinematic_preset["cameraStyle"],
            "sweep": copy.deepcopy(cinematic_preset["sweep"]),
            "transitionFrames": cinematic_preset.get("transitionFrames", 6),
            "director": cinematic_ad.director_summary(cinematic_preset),
        }
        chosen["instructions"]["video"].append(chosen["cinematicAd"]["director"])
    plan["skillPlan"] = chosen
    return chosen
