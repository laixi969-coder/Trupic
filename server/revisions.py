"""Quoted changes to a single immutable work version."""

import re

from .creative import RISK, NUMCLAIM
from .design import layout_alternative, next_style
from .formats import RATIOS, output_spec
from .prompt_agent import optimize


def change_picture(spec, cp, keep_sample):
    from . import poster_blueprint
    from .poster_recipes import selected_layout
    plan = spec["plan"]
    if spec["kind"] == "copy":
        raise ValueError("纯文案作品无需换图。")
    if keep_sample and selected_layout(plan):
        plan["revisionInstruction"] = "沿用选定样张的图文分区和标题层级，重新安排商品取景与局部细节。"
        return
    plan.pop("posterRecipe", None)
    if spec["kind"] == "poster" and poster_blueprint.eligible(plan):
        used = list(plan.get("usedBlueprints") or [])
        if current := (plan.get("autoBlueprint") or {}).get("id"):
            if current not in used:
                used.append(current)
        next_bp = poster_blueprint.select_blueprint(plan, copy=cp, exclude=used)
        if next_bp:
            plan["usedBlueprints"] = used
            plan["autoBlueprint"] = next_bp
            plan["revisionInstruction"] = f"改用「{next_bp['name']}」的平面构图与字重层级重新设计整张海报，呈现新的视觉风格。"
            return
    design = layout_alternative(plan, cp, spec["kind"])
    plan["design"] = {k: v for k, v in design.items() if k not in ("buttonLabel", "layoutIntent")}
    plan["layoutOverride"] = True


def short_options(cp):
    sentences = [
        s.strip() for s in re.split(r"(?<=[。！？；])|\n", cp["body"]) if s.strip()
    ]
    required = [
        s for s in sentences if re.search(r"\d|仅限|有效|限量|除外|不叠加|买.*送", s)
    ]
    offers = [v for v in (cp.get("offer"), cp.get("terms")) if v]

    def version(lines):
        kept = list(dict.fromkeys(lines + required))
        text = "".join(kept)
        return " ".join([text, *(v for v in offers if v not in text)]).strip()

    first = version(sentences[:1])
    second = version(sentences[-1:])
    if first == second:
        second = (
            " ".join(filter(None, [cp["title"], first]))
            if cp["title"] not in first
            else version(required) or cp["title"]
        )
    return sorted(dict.fromkeys([first, second]), key=len)


def edit_request(spec, cp, instruction, field):
    """Apply scoped edits to merchant-supplied facts and text; keep the untouched version intact."""
    if isinstance(instruction, dict) and "approvedAddition" in instruction:
        cp.update(instruction["approvedAddition"])
        cp["detailLine"] = cp["body"]
        if "posterDeck" in cp:
            cp["posterDeck"] = cp["body"]
        spec["plan"]["facts"] = "。".join(filter(None, (spec["plan"].get("facts"), instruction["request"])))
        spec["plan"]["revisionInstruction"] = instruction["request"]
        return
    if not isinstance(instruction, str) or not 1 <= len(instruction.strip()) <= 400:
        raise ValueError("请写下要改的内容。")
    plan = spec["plan"]
    changed = False
    clauses = [s.strip() for s in re.split(r"[；;\n]", instruction) if s.strip()]
    for clause in clauses:
        from . import merchant_offer
        if plan.get("merchantOffer") and (change := merchant_offer.parse_change(clause)):
            merchant_offer.update_copy_and_plan(plan, cp, change)
            changed = True
            continue
        price = re.fullmatch(
            r"(?:把|将)?(?:价格|售价)?(?:从)?\s*(\d+(?:\.\d+)?)\s*元?\s*(?:改为|改成|调为|调整为|换成|改到)\s*(\d+(?:\.\d+)?)\s*元[。！]?",
            clause,
        )
        if price:
            old, new = price.groups()
            from .price_edit import check_price_scope, replace_price
            check_price_scope(plan.get("original"), old)
            check_price_scope(cp.get("body"), old)
            fields = ("title", "body", "detailLine", "cta", "terms", "offer", "posterDeck", "posterFooter", "socialPost")
            if not any(cp.get(k) and replace_price(cp[k], old, new) != cp[k] for k in fields):
                raise ValueError("作品中找不到这个原价，请核对后再改。")

            def replace(value):
                if isinstance(value, str):
                    return replace_price(value, old, new)
                if isinstance(value, list):
                    return [replace(x) for x in value]
                if isinstance(value, dict):
                    return {k: replace(v) for k, v in value.items()}
                return value

            for k in fields:
                if k in cp:
                    cp[k] = replace(cp[k])
            for k in ("facts", "productFacts", "profile", "coordination", "original", "promptBrief", "requiredDeal"):
                if k in plan:
                    plan[k] = replace(plan[k])
            cp.pop("fullPosterPrompt", None)
        elif clause in ("换一张", "换个画面", "换版式"):
            change_picture(spec, cp, keep_sample=clause != "换版式")
        else:
            match = re.fullmatch(
                r"(?:把|将)?(?:海报)?(主标题|副标题|三级标题|标题|正文|文案|行动句)(?:改为|改成|换成|用)[：:\s]*(.+)",
                clause,
            )
            if match:
                label = match[1]
                value = match[2].strip()
                for ql, qr in (("「", "」"), ("“", "”"), ('"', '"'), ("'", "'")):
                    if len(value) >= 2 and value.startswith(ql) and value.endswith(qr):
                        value = value[1:-1].strip()
                        break
                if label == "文案":
                    target = "title" if len(value) <= 24 else "body"
                else:
                    target = {
                        "主标题": "title",
                        "副标题": "body",
                        "三级标题": "cta",
                        "标题": "title",
                        "正文": "body",
                        "行动句": "cta",
                    }[label]
            elif field in ("title", "body", "cta"):
                target, value = field, clause
            else:
                raise ValueError(
                    "请写明要改的部分，例如“标题改为周末来组局”或“48元改成38元”。多处修改可用分号分开。"
                )
            if RISK.search(value):
                raise ValueError("请核实并调整效果或绝对化声明。")
            cp[target] = value
            cp.pop("fullPosterPrompt", None)
            if target == "title" and cp.get("emphasis") and cp["emphasis"] not in value:
                cp.pop("emphasis", None)
            if target == "body":
                cp["detailLine"] = value
                if "posterDeck" in cp:
                    cp["posterDeck"] = value
            plan["facts"] = (plan.get("facts", "") + "；" + value).strip("；")
        changed = True
    if not changed:
        raise ValueError("请填写修改需求。")
    plan["revisionInstruction"] = instruction


def resolve_instruction(spec, cp, instruction, field):
    """Resolve a free-form copy request once, before the merchant confirms the quote."""
    import copy
    from . import creative, model, wenan
    if not isinstance(instruction, str) or not 1 <= len(instruction.strip()) <= 400:
        raise ValueError("请写下要改的内容。")
    if spec["kind"] == "poster" and not field and wenan.wants_additions(instruction):
        cp_with_additions = creative.add_poster_copy(spec["plan"], cp, instruction)
        return {"request": instruction, "approvedAddition": {key: cp_with_additions[key]
                for key in ("body", "cta", "offer", "terms", "supplementSkill", "supplementEngine")}}
    try:
        edit_request(copy.deepcopy(spec), copy.deepcopy(cp), instruction, field)
        return instruction
    except ValueError as exc:
        if not str(exc).startswith("请写明要改的部分") or not model.route("text")["model"]:
            raise
    result, _ = model.ask("你修改已有商家文案。仅返回需要替换的字段，可用字段为 title/body/cta。"
        "保留未要求修改的内容及全部交易事实，禁止新增优惠、价格、疗效或承诺。",
        {"instruction":instruction, "existing":{k:cp.get(k,"") for k in ("title","body","cta","offer","terms")},
         "facts":spec["plan"].get("facts","")})
    names={"title":"标题","body":"正文","cta":"行动句"}
    known=" ".join(str(s) for s in [instruction,spec["plan"].get("facts",""),*cp.values()])
    if not result or set(result)-names.keys():
        raise ValueError("无法明确所需的文案修改，请指出要改的文字。")
    clauses=[]
    for key,text in result.items():
        if not isinstance(text,str) or not text.strip() or any(mark in text for mark in ("；",";","\n")):
            raise ValueError("修改稿需要重新整理，请换个说法。")
        if RISK.search(text) or any(claim not in known for claim in NUMCLAIM.findall(text)):
            raise ValueError("修改稿含有未经确认的经营声明。")
        if text != cp.get(key):
            clauses.append(names[key]+"改为"+text)
    resolved="；".join(clauses)
    if not resolved or len(resolved)>400:
        raise ValueError("没有可确认的简短修改，请写明要改的部分。")
    return resolved


def prepare(spec, cp, action, ratio=None, option=0, instruction=None, field=None, region=None):
    plan = spec["plan"]
    if action == "h3-background":
        if (spec["kind"] != "video" or not spec.get("asset") or not plan.get("productNarration")
                or plan.get("output", {}).get("duration") != 15 or not cp.get("narration")):
            raise ValueError("请选择已交付的 15 秒商品口播短片作为背景对照。")
        if instruction and (offer := plan.get("merchantOffer")):
            from .merchant_offer import _written_facts
            days, prices = _written_facts(instruction)
            if days - {offer.get("weekday")} or prices - {offer.get("amount")}:
                raise ValueError("背景对照的活动日期和价格必须与选定版本一致，请先选择正确的版本。")
        plan["videoMotion"] = "economy"
        plan.pop("videoHeroFrames", None)
        if isinstance(plan.get("skillPlan"), dict):
            plan["skillPlan"].pop("cinematicAd", None)
        spec["replacement"] = cp
        spec["copySelected"] = True
        return
    if action in ("layout","image","ratio","redesign"):
        plan.pop("backgroundPatches", None)
        plan.pop("videoHeroFrames", None)
    if action in ("layout", "image", "redesign"):
        plan.pop("photoDirection", None)
    if action == "region":
        from .region_edit import validate
        if spec["kind"] != "poster":
            raise ValueError("请选择海报作品。")
        validate(region, instruction, cp.get("protectedAreas",[]))
    elif action in ("layout", "image"):
        change_picture(spec, cp, keep_sample=action == "image")
    elif action == "ratio":
        if ratio not in RATIOS or ratio == spec["ratio"] or spec["kind"] == "copy":
            raise ValueError("请选择其他画幅。")
        previous = plan["output"]
        spec["ratio"] = ratio
        plan["output"] = {
            **previous,
            **output_spec(spec["kind"], ratio, previous["resolution"], previous["dpi"]),
        }
        if direction := plan.get("photoDirection"):
            out = plan["output"]
            if (previous["width"] > previous["height"]) != (out["width"] > out["height"]):
                direction["textEdge"] = {"top": "left", "bottom": "right", "left": "top", "right": "bottom"}[direction["textEdge"]]
        if plan.get("bundleRole") == "longpage":
            plan["output"]["height"] *= 3
    elif action == "edit":
        edit_request(spec, cp, instruction, field)
    elif action == "moment-copy" and "moment" in plan:
        from .moments import drafts
        choices = drafts(plan)
        if type(option) is not int or not 0 <= option < len(choices):
            raise ValueError("请选择这条朋友圈的文案。")
        if stored := plan["moment"].get("drafts"):
            cp.pop("sharingReview", None)
            cp.pop("motif", None)
            cp.pop("posterDeck", None)
            cp.update(stored[option])
        else:
            cp.update(choices[option])
    elif action == "shorten":
        values = short_options(cp)
        if type(option) is not int or not 0 <= option < len(values):
            raise ValueError("请选择有效的精简文案。")
        cp.update(body=values[option], detailLine=values[option])
        if "posterDeck" in cp:
            cp["posterDeck"] = values[option]
    elif action == "ending":
        if spec["kind"] != "video" or not plan.get("productNarration") or not cp.get("narration"):
            raise ValueError("请选择一条已交付的逐镜口播商品短片。")
    elif action in ("revision", "redesign"):
        if action == "redesign":
            from . import poster_blueprint
            if spec["kind"] == "poster" and poster_blueprint.eligible(plan):
                change_picture(spec, cp, keep_sample=False)
            elif design := spec["plan"].get("design"):
                plan.pop("posterRecipe", None)
                spec["plan"]["design"] = next_style(design)
    else:
        raise ValueError("请选择有效的修改方式。")
    if not plan.get("posterRecipe") and plan.pop("artTitleModel", None):
        plan["posterOutput"] = "layered"
        plan.pop("artTitleRequested", None)
        cp.pop("titleArtReview", None)
    spec["replacement"] = cp
    spec["copySelected"] = True
    optimize(spec, infer=False, previous=plan.get("promptBrief"))
