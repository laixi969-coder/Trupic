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
from .campaign import LOCKED
from .creative import copy_inputs, unsupported_copy
from .store import DATA
from .visual_review import compact_local_vision, preflight, source_images


def proposal_specs(quote):
    if quote.get("autoCreation"):
        return [item["spec"] for item in quote["items"]]
    if quote.get("bundle"):
        return quote["specs"]
    return [quote["spec"]]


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
        "已知事实": plan["facts"],
        "原图观察": wenan.photo_observation(plan),
    }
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
            paragraphs += [
                wenan.HEADLINE_BRIEF,
                next(
                    line
                    for line in wenan.FORMATS[wenan.SHARING].splitlines()
                    if line.startswith("选稿时")
                ),
            ]
        skill = "\n".join(paragraphs)
    named_subject = plan["profile"].get("name", "")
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

    def ask(task, payload, tokens, schema, *, review=False):
        instructions = task if review and not wenan.social_headline(plan) else skill + "\n" + task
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
    task = (
        '本次商家要亲自选稿。只返回 JSON {"options":[{"title":"一级主标题(社交钩子)","body":"二级副标题(卖点/事实)","cta":"三级行动收口","socialPost":"四级朋友圈/小红书配发正文","angle":"4字角度标签","visualIdea":"配套商业广告画面构思","shareTo":"会发给谁","reply":"对方会怎么接"}]}，'
        "写三组真正不同的完整中文海报多层级文案，各用一个角度。"
        "从原图可见细节和需求取材，保留项目或商品名、商业条件，各级文案分工明确、形成从钩子→信任→行动的闭环。"
        "没有指定联系渠道就沿用商家的邀约说法。指定标题逐字保留，通过副标题与配发正文区分选项。"
    )
    task += ("逐字使用商家给出的名称与价格，不纠正片名、不补全品牌。没有提供的档期、限时、"
             "库存、折扣、购票渠道一律不写。标题、副标题和末句合起来只写一次价格。")
    task += wenan.POSTER_HEADINGS
    sharing_required = wenan.social_headline(plan)
    creative_title = sharing_required
    single_price = re.fullmatch(r"\d+(?:\.\d+)?元", (base["offer"] or "").strip())
    if creative_title:
        inputs["三组选稿方向"] = [
            "① 关系嘴替（发给伴侣/闺蜜/家人/同事）：用当前商品的一个真实特征，替顾客说出一句俏皮、体贴或带点小挑衅的话，让对方看了能自然接梗或回嘴（严禁照抄「初恋」句式，须从眼前商品特性重新发明）。",
            "② 两人动作与分工（一起吃/带去串门/互相打趣）：把商品的真实特点写进两个人之间立刻能发生的小动作或分工里，拿掉这件商品特点就不成立。",
            "③ 实在生活观察（老客私下拍给朋友看）：说一句不吹不喊的真实观察或生活反差，让人顺手转给附近的人或引发评论区接话。最多一组在标题带价格，其余放副标题。",
        ]
    if wenan.social_headline(plan) or wenan.wants_social_currency(plan):
        task += (
            "三组主标题都必须像微信里能直接拍给朋友看的一句话，严禁写成商家单向叫卖口号（如“下班路过带一盒”“周末特惠等你来”“品质有底气”）。"
            "每组必须填写 shareTo（具体发给谁）和 reply（对方自然回一句有来有回的话，不得只是“看着不错/在哪买/广告写得好”，也不得重复标题）。"
            "先想读者在使用这件商品时，会实际做什么或在什么时候将它递给谁。优先写这个瞬间，少写抽象态度。"
            "body 用商品名加真实细节/已确认价格接住主标题（最多20字）；没有已知购买入口时 cta 可以为空；画面只使用资料支持的商品结构；"
            "有社媒发布需求时，socialPost 可补一段独立可用的配文；单张广告的分享理由应在主标题本身成立。"
        )
    fields = ("title", "body", "cta", "shareTo", "reply", "visualIdea") if sharing_required else ("title", "body", "cta")
    if not sharing_required:
        task = (
            '只返回 JSON {"options":[{"title":"","body":"","cta":""}]}。按本次物料写三种候选。'
            "有指定标题则逐字沿用，用副标题区分版本；规格页按已知商品事实与用途编排。"
            "价格、单位、适用条件和指定入口逐字核对。缺少的字段留空。"
        ) + wenan.POSTER_HEADINGS
    if plan.get("capability"):
        inputs["本次图文构思"] = {
            "商品": plan.get("promptBrief", {}).get("reading", {}).get("product"),
            "客群": plan.get("audience"), "切入角度": plan.get("angle"),
        }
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
            '仅返回 JSON {"approved":[0,1,2],"feedback":"未通过稿件需要修正的具体问题"}，数组只列通过的零起始序号。feedback 至多40字，不写逐稿分析，全部通过时留空。'
        )
        if creative_title:
            review_task += "逐组检查主标题是否提出了新的观察、动作、嘴替对话或购买理由。只复述品名和价格、单向商家叫卖口号（如“下班路过带一盒”“周末特惠等你来”）、只换词序或加泛用赞词的退稿；价格用数字和汉字写了两遍、给普通售价加上未说明的促销或上市状态，也要退稿。写“回归、重映、返场”等上市状态必须有明确依据。全稿应能读出宣传的商品和重要条件。几句围绕同一个动作换形容词或问句算同一角度，最多保留一条。在 feedback 点出要改哪里。"
        if wenan.social_headline(plan) or wenan.wants_social_currency(plan):
            review_task += "独立设想一个人会把标题发给谁，对方能接什么话。以可见商品和主标题本身判断，遮住正文和画面构思再读一次。只有材质形容、老板广播、泛用金句，或只有配文解释才读得出分享动机的，退稿。在 feedback 点名哪个标题缺少哪个动作或关系。另核对正文、收口和画面构思中的商品功能、附件和交易入口，资料没有的不得编造。"
        approved = []
        feedback = ""
        schema = option_schema(*fields)
        if plan.get("capability") and local_photo and not locked:
            headings = schema["properties"]["options"]["items"]["properties"]
            headings["title"].update(minLength=8, maxLength=18, description="一句给顾客看的主标题")
            headings["body"].update(maxLength=20, description="补充商品或经营事实的副标题")
        for attempt in range(2):
            drafts, sharing = [], []
            draft_error = ""
            result, engine = ask(
                task, inputs, 900 if local_photo else 1500, schema
            )
            rows = result.get("options")
            if not isinstance(rows, list):
                raise model.InvalidModelOutput("文案模型未返回候选稿，请重试。")
            for row in rows[:3]:
                if not isinstance(row, dict) or not all(
                    isinstance(row.get(k), str) for k in ("title", "body", "cta")
                ):
                    continue
                title, body, cta = (row[k].strip() for k in ("title", "body", "cta"))
                product_name = (plan["profile"].get("product") or "").strip()
                if (
                    named_subject
                    and named_subject not in title + body + cta
                    and (not product_name or product_name not in title + body + cta)
                ):
                    candidate_body = named_subject + (" · " + body if body else "")
                    if len("".join(candidate_body.split())) <= 20:
                        body = candidate_body
                if locked:
                    title = locked.group(1)
                if wenan.no_cta(plan):
                    cta = ""
                elif (
                    not re.search("不(?:能|要|限|在)?周末|周末不|除周末", plan["original"])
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
                    or len(title) > 40
                    or len(cta) > 60
                    or key in seen
                ):
                    continue
                if error := wenan.poster_length_error(title, body, locked):
                    draft_error = error
                    continue
                if error := wenan.cliche_error(f"{title} {body} {cta}", plan["original"]):
                    draft_error = error
                    continue
                if creative_title and (error := wenan.broadcast_error(title, plan["original"])):
                    draft_error = error
                    continue
                if creative_title and wenan.copied_headline(title, plan["original"]):
                    draft_error = "主标题照搬了需求，请从画面细节或顾客动机另写标题，品名和条件放副标题"
                    continue
                copy_text = f"{title} {body} {cta}"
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
                    draft_error = f"删掉资料未提供的{channel}入口，行动收口可以留空"
                    continue
                if sharing_required and not wenan.concrete_exchange(row, title):
                    draft_error = "重写主标题，让人能借去说一句话；shareTo 点明具体接收人，reply 给一句和商品动作有关的自然回应"
                    continue
                sharing.append({k: row[k] for k in ("shareTo", "reply") if k in row})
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
                draft_item = {"title": title, "body": body, "cta": cta, "angle": angle_tag}
                if visual_idea:
                    draft_item["visualIdea"] = visual_idea
                if social_post and not (unsupported_copy(social_post, known) or wenan.unconfirmed_channel(social_post, known) or wenan.cliche_error(social_post, plan["original"])):
                    draft_item["socialPost"] = social_post
                if isinstance(row.get("shareTo"), str) and row["shareTo"].strip():
                    draft_item["shareTo"] = row["shareTo"].strip()[:40]
                if isinstance(row.get("reply"), str) and row["reply"].strip():
                    draft_item["reply"] = row["reply"].strip()[:60]
                drafts.append(draft_item)
            if not drafts:
                inputs["改写要求"] = (draft_error or "缺少不同角度的合规候选") + "。请生成三组新的候选。"
                continue
            reviewed = {i: {k: v for k, v in d.items() if k not in ("shareTo", "reply", "angle")} for i, d in enumerate(drafts)}
            review_schema = object_schema(
                feedback={"type": "string", "maxLength": 80},
                approved={"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 2}},
            )
            review_input = {**inputs, "候选": reviewed}
            if approved:
                review_input["已保留，不再评序号"] = [item["title"] for item in approved]
            try:
                review, _ = ask(review_task, review_input, 768, review_schema, review=True)
            except model.InvalidModelOutput:
                review, _ = ask(review_task + " 只输出所需 JSON。", review_input, 1200, review_schema, review=True)
            passed = review.get("approved")
            if not isinstance(passed, list):
                passed = []
            approved.extend([
                {**base, "engine": engine}
                | draft
                | {
                    **({"sharingReview": sharing[i]} if sharing[i] else {}),
                    "detailLine": draft["body"],
                    "review": "商家候选文案已独立复核。",
                    "writingSkill": wenan.record(plan, "模型创作与复核"),
                }
                for i, draft in enumerate(drafts)
                if any(type(n) is int and n == i for n in passed)
            ])
            if len(approved) >= 2:
                return approved[:3]
            feedback = str(review.get("feedback", ""))[:240]
            inputs["改写要求"] = (feedback or draft_error or "依据商家原话写明商品、价格，避免补充未经证实的描述。") + " 请改写为三个新标题。"
            inputs["已写过的标题"] = [draft["title"] for draft in drafts]
        if approved and not sharing_required:
            return approved[:3]
        reason = feedback or draft_error
        raise ValueError("通过复核的不同文案不足两组。" + (reason + "。" if reason else "") + "请检查需求中的商品名和卖点后重试。")
    except model.InvalidModelOutput as exc:
        raise ValueError(f"文案模型回复格式异常：{exc} 请重新生成候选。") from exc
    except OSError as exc:
        raise ValueError(model.copy_failure_message(exc)) from exc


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
        [v[:40] for v in previous[:3] if isinstance(v, str)]
        if isinstance(previous, list)
        else []
    )
    for draft in write_options(spec, tenant, previous):
        humanizer.humanize_copy_draft(draft, locked_title=True)
        choice = quotes.dumps(
            {"quoteId": _quote_id(token), "draft": draft, "asset": spec.get("asset"),
             "sourceReview": spec["plan"].get("sourceReview")}, salt="trupic-copy-choice"
        )
        option = {k: draft[k] for k in ("title", "body", "cta")}
        for extra in ("angle", "shareTo", "reply", "socialPost", "visualIdea"):
            if draft.get(extra):
                option[extra] = draft[extra]
        if "spec" in q:
            from .prompt_agent import apply_poster_layout, full_poster_prompt

            apply_poster_layout(spec["plan"], draft)
            option["fullPosterPrompt"] = full_poster_prompt(spec["plan"], draft)
        options.append({**option, "token": choice})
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
