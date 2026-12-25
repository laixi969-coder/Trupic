"""Reviewed poster copy, bound to the merchant's signed production quote."""

import hashlib
import json
import os
import re
from difflib import SequenceMatcher
from pathlib import Path

from flask import abort
from itsdangerous import BadSignature

from . import humanizer, model, wenan
from .campaign import LOCKED, evidence_clauses, public_facts, separate_offer
from .creative import copy_inputs, unsupported_copy
from .store import DATA
from .visual_review import compact_local_vision, preflight, source_images


def proposal_specs(quote):
    if quote.get("autoCreation"):
        return [item["spec"] for item in quote["items"]]
    if quote.get("bundle"):
        return quote["specs"]
    return [quote["spec"]] if "spec" in quote else []


def poster_for_copy(quote):
    posters = [spec for spec in proposal_specs(quote) if spec["kind"] == "poster"]
    return next((spec for spec in posters if spec["plan"].get("bundleRole") not in ("listing_main", "listing_info", "guideline")),
                next(iter(posters), None))


def _quote_id(token):
    return hashlib.sha256(token.encode()).hexdigest()


def object_schema(**fields):
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def string_fields(*names):
    return object_schema(**{name: {"type": "string"} for name in names})


def option_schema(*fields):
    return object_schema(
        options={
            "type": "array",
            "minItems": 3,
            "maxItems": 3,
            "items": string_fields(*fields),
        }
    )


def edit_photo_lines(rows, inputs, ask):
    """Edit the conversation, never the merchant facts. A separate reader judges the result."""
    lines = {str(i): {k: row[k][:160] for k in ("shareTo", "title", "reply") if isinstance(row.get(k), str)}
             for i, row in enumerate(rows[:3]) if isinstance(row, dict) and isinstance(row.get("title"), str)}
    if not lines:
        return []
    brief = {k: inputs[k] for k in ("需求", "副标题品名", "已知事实", "原图观察", "行动目标", "上图行动原句", "改写要求", "已写过的标题",
                                    "上一组已展示标题，请换切口") if k in inputs}
    schema = object_schema(lines=object_schema(**{k: string_fields("shareTo", "reply", "title") for k in lines}))
    result, _ = ask(
        "你是最后改稿的中文广告主笔。初稿只是素材，里面的主张不能当依据。保留好的，平庸的从头想。\n"
        + wenan.LINE_EDIT + "\n"
        "把初稿里的操作说明、劝人购买、报参数和品牌独白全部推倒重写。读者看不到 shareTo 和 reply。"
        "先写给谁，再写他收到消息时的俏皮回应，最后把对话里最有意思的部分写成独立完整的 title。"
        "试三种瞬间：替人说出一句心里话、跟熟人开个有分寸的玩笑、用商品独有的动作约朋友一起做一件事。"
        "别把一句好话拆成两半。标题独立读，朋友也该听得出这句里的情意、笑点或意外发现。"
        "不猜测大小差距、厚度、材料或使用效果，所有数字与比较关系必须来自事实。"
        "不要把操作步骤或计时口诀当作巧思。读完像柜台店员教你做事就重写成朋友发来的消息。"
        "不要写‘别…了’、‘试试看’、‘原来’、‘真的’、‘刚好’等填充语。不要把产品参数、活动规则、到店指令抄到标题里。"
        "标题宜在6到16个汉字，句子读完就停。不要另造故事、口味、功效、客人评价或人身标签。"
        "最有意思的半句话必须出现在 title。shareTo 是具体接收人，reply 是一句能接住标题的日常回应。"
        '只交 JSON，按初稿编号逐条返回，如 {"lines":{"0":{"shareTo":"…","reply":"…","title":"…"}}}。不要写理由。',
        {**brief, "初稿": lines}, 850, schema, edit=True,
    )
    edits = result.get("lines") if isinstance(result, dict) else None
    if not isinstance(edits, dict):
        raise model.InvalidModelOutput("改稿缺少按编号返回的标题。")
    edited = []
    for key in lines:
        row = edits.get(key)
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip()
                                                 for k in ("title", "shareTo", "reply")):
            continue
        edited.append({**rows[int(key)], **{k: row[k].strip() for k in ("title", "shareTo", "reply")}})
    return edited


def write_options(spec, tenant, previous=()):
    plan = spec["plan"]
    cfg = model.route("text")
    local_photo = compact_local_vision(cfg)
    if not cfg.get("model") and not model.engine_name():
        weights = Path(
            os.getenv(
                "TRUPIC_VISION_MODEL_DIR",
                Path(__file__).resolve().parents[1]
                / ".trupic/models/Qwen3-VL-2B-Instruct",
            )
        )
        if (
            cfg.get("provider") == "local-rules"
            or not (weights / "Qwen3VL-2B-Instruct-Q4_K_M.gguf").is_file()
        ):
            raise ValueError("请连接文案模型，再获取经过复核的候选文案。")
        port = int(os.getenv("TRUPIC_LOCAL_VISION_PORT", "7395"))
        cfg = {
            "model": "Qwen3-VL-2B-Instruct",
            "url": f"http://127.0.0.1:{port}/v1/chat/completions",
            "provider": "local",
            "key": "",
        }
        local_photo = True

    asset_dir = DATA / tenant / "assets"
    if not local_photo:
        preflight(spec, asset_dir)
    inputs = {
        "需求": plan["original"],
        "商家资料": plan["profile"],
        "已知事实": public_facts(plan["facts"]),
        "原图观察": wenan.photo_observation(plan),
    }
    if recipe := plan.get("posterRecipe"):
        inputs["同款创意参考"] = {
            "文案切口": recipe.get("copyDirection") or "从本店商品可确认的一个细节写出顾客的动作。",
            "图文关系": recipe.get("layout") or recipe["prompt"],
        }
    elif bp := plan.get("autoBlueprint"):
        inputs["自动匹配版式创意参考"] = {
            "版式名称": bp.get("name", ""),
            "文案切口": bp.get("copyDirection") or "围绕商品真实口感、体验或场景写精炼有记忆点的商业主标题。",
            "图文结构": bp.get("structure", ""),
        }
    if (plan.get("sourceReview") or {}).get("sampleCopyFits") is False:
        inputs["实拍换款"] = "样张里的物件或细节已经改变。依据本次原图观察重新写标题与收尾，沿用样张的阅读节奏。"
    if method := plan.get("skillPlan", {}).get("commercialVisuals"):
        inputs["本件物料的选稿要求"] = method["copy"]
    if craft := plan.get("skillPlan", {}).get("visualCraft"):
        inputs["视觉质感与文案结构要求"] = craft["copy"]
    if study := plan.get("skillPlan", {}).get("study"):
        inputs["画面构思可用的取景方法（商品事实仍取自商家资料）"] = study["direction"]
    if plan.get("moment"):
        inputs["朋友圈选稿要求"] = plan.get("skillPlan", {}).get("instructions", {}).get("copy", [])
    photos = (
        source_images(asset_dir / spec["asset"] / "original.png", None)
        if local_photo and spec.get("asset")
        else []
    )
    skill = wenan.instructions(plan)
    if local_photo:
        # Small device models copy examples from long references verbatim. Keep the
        # active skill's instructions and sharing test, without its worked examples.
        paragraphs = [
            line
            for line in wenan.CORE.splitlines()
            if line.startswith(
                (
                    "- **目标**",
                    "- **依据**",
                    "- **图文分工**",
                    "- **结尾有任务**",
                    "简单改句",
                )
            )
        ]
        if wenan.social_headline(plan):
            paragraphs.append(wenan.HEADLINE_BRIEF)
        if wenan.CLOSING in wenan.sections(plan):
            paragraphs.append(wenan.CLOSING_HOOK)
        paragraphs.append(wenan.FORMATS["广告语、海报、系列"])
        skill = "\n".join(paragraphs)
    named_subject = ""
    if local_photo and photos and not (plan.get("moment") and inputs["原图观察"]):
        try:
            observation = model.chat_request(
                {**cfg, "responseSchema": string_fields("observation", "subject")},
                cfg["model"],
                [
                    {
                        "role": "system",
                        "content": "请用一句话说明这是什么场所或商品，并指出一处最醒目的外观细节。不要写宣传文案，不推测性能。observation 写可见外观。subject 逐字摘录商家需求里项目或商品的名称，没有名称留空。只返回 JSON。",
                    },
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": plan["original"]},
                            *photos,
                        ],
                    },
                ],
                140,
                "vision",
            )
        except (OSError, IndexError, KeyError, ValueError) as exc:
            raise ValueError("暂时无法读取原图，请检查本机模型服务后重试。") from exc
        subject = observation.get("subject")
        if (
            isinstance(subject, str)
            and 1 < len(subject) <= 30
            and subject in plan["original"]
        ):
            named_subject = subject
        inputs["原图观察"] = "。".join(filter(None, (inputs["原图观察"], str(observation.get("observation", ""))[:240])))

    def ask(task, payload, tokens, schema, *, review=False, edit=False):
        instructions = task if edit or (review and (not creative_title or factual_deck)) else skill + "\n" + task
        if review:
            payload = {**payload, "审稿返回格式": response_format}
        elif creative_title and not edit:
            payload = {**payload, "写作顺序": (
                "交三条不同的 options。每条先写 shareTo 所指的人和习惯，再写 title 与 reply 两句对话。"
                "从商品的具体动作出发。尝试熟人间的默契、一个可以兑现的约定、能帮人判断的窍门。"
                "把卖点藏进动作。不要编邀约、活动、口感或功效，不把品牌当地点。"
            )}
        if not local_photo:
            return model.ask(instructions, payload, tokens)
        messages = [
            {"role": "system", "content": instructions},
            {
                "role": "user",
                "content": json.dumps(payload, ensure_ascii=False) + "\n" + task,
            },
        ]
        return model.routed_chat({**cfg, "responseSchema": schema}, messages, tokens, "text")

    base = copy_inputs(plan)
    for key in ("offer", "terms"):
        if value := spec.get("replacement", {}).get(key):
            base[key] = value
    if previous:
        inputs["上一组已展示标题，请换切口"] = previous
    inputs.update(优惠=base["offer"], 条件=base["terms"])
    action = wenan.poster_action(plan)
    if action:
        inputs["行动目标"] = action
    archetype = wenan.poster_archetype(plan, action)
    inputs["海报原型与字数预算"] = {
        "原型": archetype["label"],
        "主标题字数预算": archetype["titleBudget"],
        "文案原则": archetype["copyGuide"],
        "画面原则": archetype["visualGuide"],
    }
    creative_title = wenan.social_headline(plan)
    single_price = re.fullmatch(r"\d+(?:\.\d+)?元", (base["offer"] or "").strip())
    fields = ("title", "body", "cta", "visualIdea", "emphasis", "englishAccent")
    if creative_title:
        fields = ("shareTo", "title", "reply", *fields[1:])
    bp = plan.get("autoBlueprint") or {}
    full_bleed = not plan.get("posterRecipe") and (not bp or bp.get("fullBleed", True))
    visual_idea_guide = (
        "visualIdea 用一句话说明满版商业摄影的构图、光影、道具材质与负空间怎样承接这句文案（严禁纯色纸底贴矩形方框图；"
        "只写画面与布光，严禁在 visualIdea 中编写任何额外字样、价签文字、时间标牌或未定稿标语）。"
        if full_bleed
        else "visualIdea 用一句话说明拍摄光影、主体取景和色温怎样配合本次版式结构承接这句文案（只写画面与布光，严禁在 visualIdea 中编写任何额外字样或价签文字）。"
    )
    task = (
        "返回 JSON " + json.dumps({"options": [dict.fromkeys(fields, "")]}, ensure_ascii=False) + "。"
        "按本次海报原型写三种有区别的商业候选。指定标题逐字沿用，用正文或画面区分。"
        + visual_idea_guide +
        "emphasis 标出 title 里最值得放大的 2–4 个核心字（无须强调或长标题可留空，不要把一句话拆成碎行）。"
        "englishAccent 给一句极简英文刊头或品类词作杂志排版点缀（如 FIRST POUR / OOLONG LATTE / NEW SEASON，不得编造品牌名或卖点，不适用可留空）。"
        "body 只写材质、工艺、风味或可见细节，严禁重复抄写「条件」或「cta」；"
        + ("请把已确认的价格按原样只在 body（或 title）写一次，切勿多处重复。" if single_price and creative_title else "不要重复抄写已单独标注的「优惠」。")
        + "逐字核对商品名、价格、适用条件和指定入口。"
    ) + wenan.POSTER_HEADINGS
    if creative_title:
        inputs["海报原型与字数预算"].update(
            主标题字数预算="优先一句自然口语，允许两行。不要为了字数把有意思的那半句删掉。",
            文案原则="想象两个熟人在聊天。把发起人想说的原句写进 title。body 只补产品依据，cta 说下一步做什么，三者不复读。"
        )
        task += wenan.EXCHANGE_BRIEF
    else:
        task += " 品牌广告、通知与商品资料按各自的阅读目标写。"
    # A single verified product photo already tells us what the item is. Let the
    # writer concentrate on the line people will want to share. Keep the deck factual.
    product = (plan["profile"].get("product") or "").strip()
    edit_photo = (creative_title and spec.get("asset") and not base["offer"] and not base["terms"]
                  and not any(plan.get(k) for k in ("posterRecipe", "moment", "bundleRole")))
    factual_deck = (
        edit_photo and 1 < len(product) <= 30 and product in plan["original"]
        and not wenan.wants_additions(plan["original"])
        and not re.search("副标|正文|卖点|介绍|对比|说明|讲解|文案用", plan["original"])
    )
    visit = ""
    if factual_deck:
        facts, _ = evidence_clauses(plan)
        # Reuse a public, self-contained visit instruction verbatim. A new
        # invitation from the model must never replace the merchant's terms.
        if action and action["goal"] == "到店" and not action.get("channel") and not wenan.no_cta(plan):
            lines = (s.strip().removeprefix(product + "，") for s in facts if s in plan["facts"])
            visit = next((line for line in lines
                          if re.fullmatch(r"(?:可|可以|欢迎)?(?:到店|进店|来店里).{4,32}", line)
                          and not wenan.generic_closing(line, plan)), "")
        if visit:
            inputs["上图行动原句"] = visit
        # Keep unrelated formats and example offers out of a single-product brief.
        if not local_photo:
            skill = "\n".join((wenan.HEADLINE_BRIEF, wenan.FORMATS[wenan.SHARING], wenan.STORE_CLOSING if action else ""))
        inputs["副标题品名"] = product
        task = ("根据实拍商品写三句有不同洞察的海报标题，给顾客一个值得转述的理由。"
                "从一个已知的具体动作出发，分别试生活中的反差、关系里的心意、实用的选择窍门。"
                "不要给人上课，不要编性能、感官体验、时间或库存。"
                "返回 JSON " + json.dumps({"options": [dict.fromkeys(fields, "")]}, ensure_ascii=False) + "。"
                "body 由系统排品名，只填一条从已知事实中连续摘录的短原文，可留空。"
                "cta 取已确认的具体动作，visualIdea 只说明构图与光影关系、不写任何画面内文字或价签。" + wenan.EXCHANGE_BRIEF)
    if plan.get("capability"):
        inputs["本次图文构思"] = {
            "商品": plan.get("promptBrief", {}).get("reading", {}).get("product"),
            "客群": plan.get("audience"), "切入角度": plan.get("angle"),
        }
    task += (
        "只有需求、已知事实、商家资料和原图观察能作证。不要引用技能里的案例、交易入口、日期和活动。"
        "没有给预约方式、时长、免费或优惠条件就完全不提，不能让顾客做店里没承诺的事。"
        "严禁在对话里补造活动。"
    )
    try:
        locked = LOCKED.search(plan["original"])
        seen = set(previous)
        known = "。".join(
            (
                plan["original"],
                plan["facts"],
                json.dumps(plan["profile"], ensure_ascii=False),
            )
        )
        review_task = (
            "你是独立审稿人。逐组检查事实、商家要求、项目名称、行动。商家原话是名称和价格的依据，按字面核对，不根据常识纠正商家片名或补充品牌。不同角度可以共享同一事实和商品名。"
            "仅返回 JSON，approved 数组只列通过的零起始序号。feedback 至多40字，写未通过稿件需要修正的问题，全部通过时留空。"
        )
        review_task += "核对标题下面的亮点是否来自商家资料、价格和限制是否配套、行动句能否按现有入口执行。另列的优惠和条件也会上图。"
        review_task += "如有创作的行动句，单读收尾要能指出这件商品给顾客的具体行动理由。只催到店、套在同类商品上也成立，退稿并点出缺失的理由。商家指定原句和交易通知按原要求核对。"
        if creative_title:
            review_task += (
                "先遮住收尾，单看 title，必须能说出顾客把它发给谁，借它表达什么，凭哪几个字才认得出是这件商品。"
                "再看整稿，若有到店目标，行动必须回应标题的动机。核对动作的执行人、对象、时间点与顺序，"
                "不得把商家协助写成代办、把品牌当店名或把未提供的物理属性当卖点。"
            )
        hook_required = wenan.requires_closing(plan, action)
        if visit:
            review_task += (
                "另返回 exchanges 数组。每份通过的海报都模拟一个真实读者，指出从 title 原样摘出的分享动机原文 quote、"
                "具体接收人 shareTo 和对方能自然接的一句话 reply。若分享理由只能从模拟对话找到，或回复只是附和，退稿。"
                "核对到店动作能兑现这个动机；不能让幽默替商家编出未提供的数量、属性或比较结果。"
            )
            task += " 已锁定上图行动原句，cta 按原句填写。只发挥标题，不复述原句。"
        elif hook_required:
            task += " 每组 cta 必填。仅从已知事实中选择一个已确认的动作，不得加预约、福利或扫码等未确认的条件。"
        else:
            task += " 如无明确促销或转化入口，cta 可直接留空，保持高审美商业海报的克制感。"
        # An exact public visit clause is its own source. Ask for an evidence
        # span only when the model actually writes the closing.
        audit_hooks = hook_required and not visit and not wenan.literal_closing(plan)
        response_format = {"approved": [0, 1], "feedback": "未通过的理由，全部通过留空"}
        if visit:
            response_format["exchanges"] = [{"index": 0, "quote": "标题连续原文", "shareTo": "具体的接收人", "reply": "对方的回应"}]
        if audit_hooks:
            response_format["hooks"] = [{"index": 0, "hookFact": "原资料连续原文", "hookLine": "cta 中连续原文"}]
            inputs["收尾依据"] = inputs["原图观察"] or plan.get("posterRecipe", {}).get("photoDirection") or plan["original"]
            known += "。" + inputs["收尾依据"]
            review_task += (' 必须返回 hooks 数组，每个通过的序号对应一条，包含 index、hookFact、hookLine。'
                            'hookFact 从已知事实或原图观察原样摘录2到10个连续字，不能从候选稿摘录；hookLine 只从该序号的 cta 原样摘录实际动作，不得取自 title 或 body。')
        if creative_title:
            review_task += "逐组检查主标题是否提出了新的观察、动作、嘴替对话或购买理由。只复述品名和价格、单向商家叫卖口号（如“下班路过带一盒”“周末特惠等你来”）、只换词序或加泛用赞词的退稿；价格用数字和汉字写了两遍、给普通售价加上未说明的促销或上市状态，也要退稿。写“回归、重映、返场”等上市状态必须有明确依据。全稿应能读出宣传的商品和重要条件。几句围绕同一个动作换形容词或问句算同一角度，最多保留一条。在 feedback 点出要改哪里。"
            review_task += (
                "逐组反问：如果仅仅在复述步骤、提醒计时、介绍服务、给参数或发号施令，退稿。"
                "模拟对话中好笑或有用的半句必须出现在标题里。删掉配文仍有人愿意转述，且收尾可信，才可入选。"
                "不为凑数放宽要求。approved 先列最有记忆点、最能让人行动的一稿。"
            )
        approved = []
        feedback = ""
        schema = option_schema(*fields)
        for attempt in range(2):
            drafts = []
            draft_error = ""
            result, engine = ask(
                task, inputs, 900 if local_photo else 1500, schema
            )
            rows = result.get("options")
            if not isinstance(rows, list):
                raise model.InvalidModelOutput("文案模型未返回候选稿，请重试。")
            if edit_photo:
                rows = edit_photo_lines(rows, inputs, ask)
            for row in rows[:3]:
                if not isinstance(row, dict) or not all(
                    isinstance(row.get(k), str) for k in ("title", "body", "cta")
                ):
                    continue
                title, body, cta = (row[k].strip() for k in ("title", "body", "cta"))
                if visit:
                    cta = visit
                if factual_deck:
                    detail = body.strip(" 。，")
                    if detail.startswith(product):
                        detail = detail[len(product):].lstrip(" ·，、")
                    body = product
                    if (detail and len(detail) <= 32 and detail not in cta and product not in detail
                            and detail in plan["facts"] and any(detail in fact for fact in facts)):
                        body += " · " + detail
                if (
                    named_subject
                    and named_subject != plan["profile"].get("name")
                    and named_subject not in title + body + cta
                    and (not product or product not in title + body + cta)
                ):
                    candidate_body = named_subject + (" · " + body if body else "")
                    if len(candidate_body) <= wenan.POSTER_FIELD_LIMIT:
                        body = candidate_body
                if locked:
                    title = locked.group(1)
                if wenan.only_headline(plan):
                    body = ""
                if wenan.no_cta(plan):
                    cta = ""
                elif literal := wenan.literal_closing(plan):
                    cta = literal
                elif (
                    not visit and not re.search("不(?:能|要|限|在)?周末|周末不|除周末", plan["original"])
                    and cta
                    and "周末" not in title + body + cta
                    and re.search(
                        r"周末[^，。；]{0,30}(?:约个时间|预约|约看)", plan["original"]
                    )
                ):
                    cta = "周末" + cta
                key = (title, body) if locked else title
                if not locked and any(
                    SequenceMatcher(None, title, prior).ratio() >= 0.83 for prior in seen
                ):
                    continue
                if (
                    not title
                    or any(len(field) > wenan.POSTER_FIELD_LIMIT for field in (title, body, cta))
                    or key in seen
                ):
                    continue
                if error := wenan.cliche_error(f"{title} {body} {cta}", plan["original"]):
                    draft_error = error
                    continue
                if not locked and (error := wenan.archaic_couplet_error(title, plan["original"], archetype["id"])):
                    draft_error = error
                    continue
                if creative_title and (error := wenan.broadcast_error(title, plan["original"])):
                    draft_error = error
                    continue
                if creative_title and wenan.copied_headline(title, plan["original"]):
                    draft_error = "主标题照搬了需求，请从画面细节或顾客动机另写标题，品名和条件放副标题"
                    continue
                copy_text = f"{title} {body} {cta}"
                if (action or hook_required) and not cta:
                    draft_error = "请在 cta 补出与本次行动目标对应的一句话。"
                    continue
                if wenan.generic_closing(cta, plan):
                    draft_error = "补出顾客值得去做这一步的理由，只催到店或加上品名还不够。"
                    continue
                if wenan.wants_additions(plan["original"]) and not body and not base["offer"] and not cta:
                    draft_error = "在原标题下补写本次所需的亮点或行动，使用已有事实。"
                    continue
                if creative_title and single_price and not wenan.no_cta(plan):
                    amount = single_price.group()
                    price_count = len(re.findall(r"(?<![\d.])" + re.escape(amount), re.sub(r"\s+", "", copy_text)))
                    if price_count != 1:
                        draft_error = f"请把已确认的价格{amount}按原样写一次，方便商家核对"
                        continue
                    if amount in title and any(amount in item["title"] for item in [*drafts, *approved]):
                        draft_error = "已有一组在标题强调价格。请换一个顾客视角，在副标题标价"
                        continue
                if unsupported_copy(copy_text, known):
                    draft_error = "删掉未经确认的性能、数量或交易承诺。副标题只用已知事实或原图可见细节"
                    continue
                if channel := wenan.unconfirmed_channel(copy_text, known):
                    draft_error = f"删掉资料未提供的{channel}入口，行动只选已确认的动作"
                    continue
                if creative_title and not wenan.concrete_exchange(row, title):
                    draft_error = "重写主标题，让人能借去说一句话；shareTo 点明具体接收人，reply 给一句和商品动作有关的自然回应"
                    continue
                seen.add(key)
                default_angles = ("画面切入", "顾客邀约", "卖点理由")
                angle_tag = (
                    row.get("angle", "").strip()[:12]
                    if isinstance(row.get("angle"), str) and row.get("angle").strip()
                    else default_angles[len(drafts) % len(default_angles)]
                )
                visual_idea = (
                    row.get("visualIdea", "").strip()[:120]
                    if isinstance(row.get("visualIdea"), str)
                    else ""
                )
                if visual_idea and unsupported_copy(visual_idea, known + inputs["原图观察"]):
                    visual_idea = ""
                social_post = (
                    row.get("socialPost", "").strip()[:260]
                    if isinstance(row.get("socialPost"), str)
                    else ""
                )
                draft_item = {
                    "title": title,
                    "body": body,
                    "cta": cta,
                    "angle": angle_tag,
                    "archetype": archetype["id"],
                    "archetypeLabel": archetype["label"],
                }
                if visual_idea:
                    draft_item["visualIdea"] = visual_idea
                emphasis = (
                    row.get("emphasis", "").strip()[:12]
                    if isinstance(row.get("emphasis"), str)
                    else ""
                )
                if emphasis and emphasis in title:
                    draft_item["emphasis"] = emphasis
                english_accent = (
                    row.get("englishAccent", "").strip()[:36]
                    if isinstance(row.get("englishAccent"), str)
                    else ""
                )
                if english_accent and wenan.allows_english_accent(plan) and re.fullmatch(r"[A-Za-z0-9\s/&·\-+.]+", english_accent):
                    draft_item["englishAccent"] = english_accent
                if social_post and not (unsupported_copy(social_post, known) or wenan.unconfirmed_channel(social_post, known) or wenan.cliche_error(social_post, plan["original"])):
                    draft_item["socialPost"] = social_post
                if creative_title:
                    draft_item["shareTo"] = re.sub(r"^(?:发给|转给|分享给)", "", row["shareTo"].strip())
                    draft_item["reply"] = row["reply"].strip()
                drafts.append(draft_item)
            if not drafts:
                inputs["改写要求"] = (draft_error or "缺少不同角度的合规候选") + "。请生成三组新的候选。"
                continue
            # The reader only sees what will be printed, without the writer’s rationale.
            reviewed = {i: {k: d[k] for k in ("title", "body", "cta")} for i, d in enumerate(drafts)}
            review_schema = object_schema(
                feedback={"type": "string", "maxLength": 80},
                approved={"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 2}},
            )
            review_input = {**inputs, "候选": reviewed}
            if visit:
                review_schema["properties"]["exchanges"] = {"type": "array", "items": object_schema(
                    index={"type": "integer", "minimum": 0, "maximum": 2},
                    quote={"type": "string"}, shareTo={"type": "string"}, reply={"type": "string"})}
                review_schema["required"].append("exchanges")
            if audit_hooks:
                review_schema["properties"]["hooks"] = {"type": "array", "items": object_schema(
                    index={"type": "integer", "minimum": 0, "maximum": 2}, hookFact={"type": "string"}, hookLine={"type": "string"})}
                review_schema["required"].append("hooks")
            if approved:
                review_input["已保留，不再评序号"] = [item["title"] for item in approved]
            try:
                review, _ = ask(review_task, review_input, 768, review_schema, review=True)
            except model.InvalidModelOutput:
                review, _ = ask(review_task + " 只输出所需 JSON。", review_input, 1200, review_schema, review=True)
            passed = review.get("approved")
            if not isinstance(passed, list):
                passed = []
            if visit:
                # For a locked invitation, the missing proof is in the headline.
                # The reader never saw the writer's intended audience or reply.
                exchanges = review.get("exchanges")
                confirmed = set()
                for exchange in (exchanges if isinstance(exchanges, list) else []):
                    i = exchange.get("index") if isinstance(exchange, dict) else None
                    if type(i) is not int or not 0 <= i < len(drafts):
                        continue
                    quote = exchange.get("quote")
                    title = drafts[i]["title"]
                    if (isinstance(quote, str) and len(quote.strip()) >= 2 and quote.strip() in title
                            and wenan.concrete_exchange(exchange, title)
                            and not unsupported_copy(exchange["reply"], known)
                            and not wenan.unconfirmed_channel(exchange["reply"], known)):
                        drafts[i].update(shareTo=exchange["shareTo"].strip(), reply=exchange["reply"].strip())
                        confirmed.add(i)
                passed = [i for i in passed if type(i) is int and i in confirmed]
            hooks = {}
            if audit_hooks and isinstance(review.get("hooks"), list):
                hooks = {entry["index"]: entry for entry in review["hooks"]
                         if isinstance(entry, dict) and type(entry.get("index")) is int}
            approved.extend([
                {**base, "engine": engine}
                | drafts[i]
                | {
                    **({"sharingReview": {k: drafts[i][k] for k in ("shareTo", "reply")}} if creative_title else {}),
                    "detailLine": drafts[i]["body"],
                    "review": "商家候选文案已独立复核。",
                    "writingSkill": wenan.record(plan, "模型创作与复核"),
                    **({"closingReview": hooks[i]} if audit_hooks else {}),
                    **({"closingReview": {"hookFact": visit, "hookLine": visit}}
                       if visit and drafts[i]["cta"] == visit else {}),
                }
                for i in dict.fromkeys(n for n in passed if type(n) is int and 0 <= n < len(drafts))
                if not audit_hooks or wenan.hook_evidence(hooks.get(i), known, drafts[i]["cta"])
            ])
            if len(approved) >= 2:
                return approved[:3]
            feedback = str(review.get("feedback", ""))[:240]
            if audit_hooks and passed and not approved:
                feedback += " 让行动指向已确认的事实或原图细节，方便核对原句。"
            inputs["改写要求"] = (feedback or draft_error or "依据商家原话写明商品、价格，避免补充未经证实的描述。") + " 请改写为三个新标题。"
            inputs["已写过的标题"] = [draft["title"] for draft in drafts]
        if approved and not re.search(r"接话|怎么回|对话|一问一答", plan["original"]):
            return approved[:3]
        reason = feedback or draft_error
        detail = reason.rstrip("。，；") + "。" if reason else ""
        raise ValueError("通过复核的不同文案不足两组。" + detail + "可重新生成，也可补充商品的具体卖点。")
    except model.InvalidModelOutput as exc:
        raise ValueError(f"文案模型回复格式异常：{exc} 请重新生成候选。") from exc
    except OSError as exc:
        raise ValueError(model.copy_failure_message(exc)) from exc


def display_copy(draft, *extras):
    option = {key: draft.get(key, "") for key in ("title", "body", "cta")}
    option.update({key: draft[key] for key in extras if draft.get(key)})
    if deal := separate_offer(draft):
        option["dealLine"] = " · ".join(deal)
    return option


def recipe_draft(spec):
    if not spec or not (recipe := spec["plan"].get("posterRecipe")):
        return None
    plan = spec["plan"]
    base = copy_inputs(plan)
    locked = base["title"]
    fits_photo = (plan.get("sourceReview") or {}).get("sampleCopyFits") is not False
    title = locked or (recipe.get("sampleTitle") if fits_photo else None)
    if not title or wenan.wants_additions(plan["original"]):
        return None
    closing = wenan.literal_closing(plan) or (recipe.get("sampleClosing", "") if fits_photo else "")
    if wenan.no_cta(plan) or wenan.factual_only(plan["original"]):
        closing = ""
    if wenan.requires_closing(plan) and (not closing or wenan.generic_closing(closing, plan)):
        return None
    label = "商家指定标题" if locked else "样张定稿"
    archetype = wenan.poster_archetype(plan)
    return {**base, **spec.get("replacement", {}), "title": title, "cta": closing, "angle": label, "engine": label,
            "archetype": archetype["id"], "archetypeLabel": archetype["label"],
            "recipeCopy": True, "writingSkill": wenan.record(plan, label)}


def signed_option(quotes, token, spec, draft, single):
    choice = quotes.dumps(
        {"quoteId": _quote_id(token), "draft": draft, "asset": spec.get("asset"),
         "sourceReview": spec["plan"].get("sourceReview")}, salt="trupic-copy-choice"
    )
    option = display_copy(draft, "angle", "archetype", "archetypeLabel", "emphasis", "englishAccent", "recipeCopy", "shareTo", "reply", "socialPost", "visualIdea")
    if single:
        from .prompt_agent import apply_poster_layout, full_poster_prompt

        apply_poster_layout(spec["plan"], draft)
        option["fullPosterPrompt"] = full_poster_prompt(spec["plan"], draft)
    return {**option, "token": choice}


def recipe_option(quotes, token, spec, *, single=False):
    if draft := recipe_draft(spec):
        return signed_option(quotes, token, spec, draft, single)
    return None


def choices_for_quote(quotes, token, tenant, previous=None):
    try:
        q = quotes.loads(token, max_age=1800)
    except BadSignature:
        raise ValueError("创作方案已过期，请重新分析需求。")
    if q.get("tenant") != tenant:
        abort(403)
    spec = poster_for_copy(q)
    if not spec:
        raise ValueError("这份方案没有海报。")
    options = []
    previous = (
        [v[:wenan.POSTER_FIELD_LIMIT] for v in previous[:3] if isinstance(v, str)]
        if isinstance(previous, list)
        else []
    )
    for draft in write_options(spec, tenant, previous):
        humanizer.humanize_copy_draft(draft, locked_title=True)
        options.append(signed_option(quotes, token, spec, draft, "spec" in q))
    return options


def selected_copy(quotes, request):
    token = request.get("copyChoice")
    if not isinstance(token, str) or not token or not request.get("quote"):
        raise ValueError("请先选择文案，再制作图片。")
    try:
        choice = quotes.loads(token, salt="trupic-copy-choice", max_age=1800)
    except BadSignature:
        raise ValueError("文案选项已失效，请重新获取。")
    if choice["quoteId"] != _quote_id(request["quote"]):
        raise ValueError("需求已更新，请重新选择本次文案。")
    draft = dict(choice["draft"])
    if choice.get("asset") and choice.get("sourceReview"):
        draft["_source"] = (choice["asset"], choice["sourceReview"])
    return draft


def apply_choice(spec, draft):
    from .catalog_photos import clean_listing_copy
    role = spec["plan"].get("bundleRole")
    prior = spec.get("replacement", {})
    result = {**prior, **draft}
    source = result.pop("_source", None)
    if source and source[0] == spec.get("asset"):
        spec["plan"]["sourceReview"] = source[1]
    if role in (
        "scene",
        "white",
        "livebackground",
        "front",
        "side",
        "back",
        "box",
        "bag",
        "card",
    ):
        result["title"] = ""
    elif role == "price":
        result["title"] = draft["offer"] or draft["title"]
    elif role == "closing":
        result["title"] = draft["cta"] or draft["title"]
    elif role == "guideline":
        result["body"] = prior["body"]
    clean_listing_copy(spec, result)
    spec["replacement"] = result
    spec["copySelected"] = True
