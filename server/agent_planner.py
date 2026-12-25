"""Translate a merchant's brief to the existing, allowlisted creative pipeline."""

import json
import re

from . import auto_creation, context_memory, providers, merchant_offer, shop_stories
from .formats import RATIOS, requested_ratio

KINDS = {"poster": "营销海报", "copy": "推广文案", "video": "宣传短片"}
ORDINAL = re.compile(
    r"^(?:就|请)?(?:选|选用|选择|用|做|要)?第?([一二三123])(?:个|项|条|组|版|张|种|款)(?:吧|方案|文案|主题)?[。！! ]*$"
)
OWN_COPY = re.compile(
    r'(?:已有文案|我的文案|(?:把|将)?(?:海报)?文案(?:改为|改成|换成|用|是|写成)|直接用这句|原文案)[：:\s]*[「“"]([^」”"]+)[」”"]'
    r'|(?:已有文案|我的文案|直接用这句|(?:把|将)?(?:海报)?文案(?:改为|改成|换成|用)|文案)[:：]\s*(.+)$',
    re.S,
)
COPY_FIELD_EDIT = re.compile(
    r"(?:把|将)?(?:海报)?(主标题|副标题|三级标题|标题|正文|行动句)(?:改为|改成|换成|用)[：:\s]*(.+)",
    re.S,
)
COPY_RESET = re.compile(
    r"(?:重写|重拟|重新写|换一批|换一组|换几条|另写|再写几条).{0,6}(?:文案|标题)|(?:文案|标题).{0,6}(?:太普通|不满意|不好|重来|重写|换一批|换一组)"
)


def _strip_quote_wrap(value):
    text = (value or "").strip()
    pairs = (("「", "」"), ("“", "”"), ('"', '"'), ("'", "'"), ("《", "》"))
    for left, right in pairs:
        if len(text) >= 2 and text.startswith(left) and text.endswith(right):
            return text[1:-1].strip()
    return text


def apply_copy_revision(values, locked, text):
    """Apply pre-approval chat copy edits (field edits, full ownCopy, or rewrite reset)
    so merchant wording changes take immediate effect on the quoted task."""
    raw = (text or "").strip()
    if not raw:
        return None, locked
    if m := OWN_COPY.search(raw):
        new_copy = _strip_quote_wrap(next(v for v in m.groups() if v))
        if new_copy:
            values["ownCopy"] = new_copy
            return "replace", None
    clauses = [s.strip() for s in re.split(r"[；;\n]", raw) if s.strip()]
    if clauses and all(COPY_FIELD_EDIT.fullmatch(cl) for cl in clauses):
        if isinstance(locked, dict):
            mapping = {
                "主标题": "title",
                "标题": "title",
                "副标题": "body",
                "正文": "body",
                "三级标题": "cta",
                "行动句": "cta",
            }
            updated = dict(locked)
            added_facts = []
            for cl in clauses:
                m = COPY_FIELD_EDIT.fullmatch(cl)
                field = mapping[m[1]]
                val = _strip_quote_wrap(m[2].rstrip("。"))
                if not val or len(val) > 360:
                    raise ValueError("修改后的文字请控制在 1–360 字以内。")
                updated[field] = val
                if field == "body":
                    updated["detailLine"] = val
                    if "posterDeck" in updated:
                        updated["posterDeck"] = val
                elif field == "title":
                    if updated.get("emphasis") and updated["emphasis"] not in val:
                        updated.pop("emphasis", None)
                added_facts.append(val)
            updated.pop("fullPosterPrompt", None)
            updated["engine"] = "商家定稿"
            # Drop stale ownCopy so build_plan() does not overwrite the edited locked copy.
            values.pop("ownCopy", None)
            values["facts"] = "；".join(filter(None, [values.get("facts"), *added_facts]))
            return "updated", updated
        # No locked copy yet (e.g. waiting_copy): preserve an explicit title lock for next options.
        if len(clauses) == 1:
            m = COPY_FIELD_EDIT.fullmatch(clauses[0])
            if m and m[1] in ("主标题", "标题"):
                val = _strip_quote_wrap(m[2].rstrip("。"))
                if val and len(val) <= 60:
                    from .campaign import LOCKED

                    base_brief = LOCKED.sub("", values.get("brief") or "").strip(" ，。")
                    values["brief"] = f"{base_brief}，主标题用「{val}」".strip("，")
                    return "reset", None
        return None, locked
    if COPY_RESET.search(raw):
        from .campaign import LOCKED

        values.pop("ownCopy", None)
        if values.get("brief"):
            values["brief"] = LOCKED.sub("", values["brief"]).strip(" ，。") or values["brief"]
        return "reset", None
    return None, locked
DELEGATE = re.compile(r"都由你决定|你来定|你来选|你决定|全权交给你")
OPTIONS = {
    "asset",
    "assetMode",
    "identityRegion",
    "assetConfirmed",
    "references",
    "videoReference",
    "shotClips",
    "videoMotion",
    "blindBriefId",
    "visualDetail",
    "ratio",
    "duration",
    "imageCount",
    "promotedItem",
    "businessGoal",
    "posterStyle",
    "recipeId",
    "fontId",
    "lettering",
    "source",
    "reference",
    "topicId",
    "kind",
    "ownCopy",
}
ANGLES = {"招聘", "促销", "开业", "上新", "招募", "团购"}


def ordinal(text):
    m = ORDINAL.fullmatch(text.strip())
    return ("一二三".index(m[1]) if m[1] in "一二三" else int(m[1]) - 1) if m else None


def explicit_kind(text):
    if medium := re.match(r"^创作形式[：:]\s*(文案|海报|视频)\s*(?:\n|$)", text):
        return {"文案": "copy", "海报": "poster", "视频": "video"}[medium[1]]
    if re.search(r"(只|仅)(做|写|要)?(一[份条段篇])?(文案|文字|口播稿)|(?:只要|写)(?:一[份条段篇])?.{0,12}口播稿|纯文案", text):
        return "copy"
    if re.search(r"视频|短片|动态海报|口播片|(?:做|拍|生成|制作).{0,16}口播|(?:竖屏|横屏|秒)口播", text):
        return "video"
    if re.search(r"海报|主图|封面|组图|图片|品牌物料|品牌规范卡|品牌应用卡|品牌横幅|品牌识别|详情[长页图]|列表套图|商品列表图|电商套图", text):
        return "poster"
    if COPY_RESET.search(text) or OWN_COPY.search(text) or COPY_FIELD_EDIT.fullmatch(text.strip()):
        return None
    if re.search(r"写.{0,12}(?:文案|朋友圈)|朋友圈配文|推广语", text):
        return "copy"


PRICE_EDIT = re.compile(
    r"(?:把|将)?(?:价格|售价)?(?:从)?\s*(\d+(?:\.\d+)?)\s*元?\s*(?:改为|改成|调为|换成)\s*(\d+(?:\.\d+)?)\s*元[。！]?"
)


def correct_price(values, locked, text):
    change = merchant_offer.parse_change(text)
    if change and (change["weekday"] or not PRICE_EDIT.fullmatch(text.strip())):
        offer = merchant_offer.confirmed_offer(values.get("brief"), values.get("facts"), values.get("promotedItem"))
        if not offer:
            raise ValueError("请先给出要修改的原活动日期和价格。")
        scoped = {"merchantOffer":offer, "original":values.get("brief", ""), "facts":values.get("facts", "")}
        merchant_offer.update_copy_and_plan(scoped, locked or {}, change)
        values.update(brief=scoped["original"], facts=scoped["facts"])
        if values.get("ownCopy"):
            values["ownCopy"] = merchant_offer.replace_amount(values["ownCopy"], change)
        return True
    correction = PRICE_EDIT.fullmatch(text.strip())
    if not correction:
        return False
    old, new = correction.groups()
    from .price_edit import check_price_scope, replace_price
    for key in ("brief", "facts", "ownCopy"):
        check_price_scope(values.get(key), old)
    found = False
    for obj, fields in (
        (values, ("brief", "facts", "ownCopy")),
        (locked, ("title", "body", "detailLine", "cta", "terms", "offer", "posterDeck", "posterFooter", "socialPost")),
    ):
        for key in fields:
            if obj and obj.get(key):
                updated = replace_price(obj[key], old, new)
                found = found or updated != obj[key]
                obj[key] = updated
    if not found:
        raise ValueError("当前任务中找不到这个原价，请核对要修改的金额。")
    return True


def task_input(text, options, previous=None):
    values = dict(previous or {})
    if not isinstance(options, dict) or options.keys() - OPTIONS:
        raise ValueError("创作选项无效，请重新选择。")
    for key, value in options.items():
        if key in ("duration", "imageCount"):
            if type(value) is not int:
                raise ValueError("请使用有效的数量和时长。")
        elif key == "assetConfirmed":
            if type(value) is not bool:
                raise ValueError("请核对素材。")
        elif key not in ("references", "identityRegion", "visualDetail", "shotClips") and (
            not isinstance(value, str) or len(value) > 400
        ):
            raise ValueError("创作选项格式无效。")
    values.update(options)
    if "blindBriefId" in options:
        from .merchant_blind import briefs
        if options["blindBriefId"] not in briefs():
            raise ValueError("请选择现有评审简报。")
    if "videoMotion" in options and options["videoMotion"] not in ("local", "cinematic", "economy"):
        raise ValueError("请选择本地商品运镜、广告大片运镜或 H3 经济动态背景。")
    if "videoMotion" not in options:
        from . import cinematic_ad

        if re.search(r"(?:不用|不要(?:使用|用)?|别用|无需(?:使用)?)\s*(?:海螺\s*)?H3(?![a-z0-9])", text, re.I):
            values["videoMotion"] = "local"
        elif re.search(r"(?:使用|用|选|采用)\s*(?:海螺\s*)?H3(?![a-z0-9])", text, re.I):
            values["videoMotion"] = "economy"
        elif cinematic_ad.explicitly_disabled(text):
            values["videoMotion"] = "local"
        elif cinematic_ad.matches({"original": text}, "video"):
            values["videoMotion"] = "cinematic"
    kind = options.get("kind") or explicit_kind(text) or values.get("kind") or "poster"
    if kind not in KINDS:
        raise ValueError("请选择文案、海报或视频。")
    if kind != values.get("kind") and "ratio" not in options:
        values.pop("ratio", None)
    if previous and kind != previous.get("kind") and kind != "poster" and "references" not in options:
        values.pop("references", None)
    if kind != "poster" and "recipeId" not in options:
        values.pop("recipeId", None)
    if kind != "video" and "shotClips" not in options:
        values.pop("shotClips", None)
    if previous and kind != previous.get("kind") and kind != "video" and "videoMotion" not in options:
        values.pop("videoMotion", None)
    values.update(kind=kind, brief=text if not previous else previous["brief"])
    if previous and text:
        values["facts"] = "；".join(filter(None, [values.get("facts"), text]))
        if len(values["facts"]) > 400:
            raise ValueError("补充内容超过 400 字，请精简本次补充。")
    if ratio := requested_ratio(text):
        values["ratio"] = ratio
    values.setdefault("ratio", "story" if kind == "video" else "portrait")
    if re.search(r"(?:两|二|2)张", text):
        values["imageCount"] = 2
    elif re.search(r"(?:一|1)张", text):
        values["imageCount"] = 1
    if match := re.search(r"(15|30|45)\s*秒", text):
        values["duration"] = int(match[1])
    if match := OWN_COPY.search(text):
        values["ownCopy"] = next(v.strip() for v in match.groups() if v)
    if DELEGATE.search(text):
        values["delegate"] = True
    return values


def provided_copy(text, plan):
    if not isinstance(text, str) or not text.strip() or len(text) > 360:
        raise ValueError("请填写 1–360 字的成稿。可换行区分标题和正文。")
    first, _, rest = text.strip().partition("\n")
    spec = plan["items"][0]["spec"]
    result = dict(spec["replacement"])
    if any(i["spec"]["plan"].get("productNarration") for i in plan["items"]):
        # Explicit line breaks are the merchant's shot boundaries. A paragraph
        # can also be supplied as ordinary punctuated sentences.
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if len(lines) == 1:
            lines = re.findall(r"[^。！？!?；;]+[。！？!?；;]*", lines[0]) or lines
        opening, *rest = lines
        closing = rest.pop() if rest else ""
        middle = "".join(rest)
        if not middle and not closing and len(opening) > 12:
            middle, opening = opening, ""
        if any(len(line.strip()) > limit for line, limit in zip((opening, middle, closing), (15, 36, 24))):
            raise ValueError("这段定稿放不进 15 秒。请把开场、商品细节和收尾各写一行短句，或选择较长的视频。")
        result.update(title=opening.strip(), body=middle.strip(), detailLine=middle.strip(),
                      cta=closing.strip(), engine="商家定稿")
        merchant_offer.bind_script(result, plan.get("shared", {}).get("merchantOffer"), supplied=True)
        return result
    # The poster editor promises the first line as the headline, including long titles.
    if len(first) > 40 and not any(item["spec"]["kind"] == "poster" for item in plan["items"]):
        first, rest = "", text.strip()
    result.update(
        title=first,
        body=rest.strip(),
        cta="",
        detailLine=rest.strip(),
        engine="商家定稿",
    )
    poster = next((i["spec"] for i in plan["items"] if i["spec"]["kind"] == "poster"), None)
    if poster:
        from . import creative, wenan
        request = poster["plan"]["original"]
        if wenan.wants_additions(OWN_COPY.sub("", request)):
            return creative.add_poster_copy(poster["plan"], result, request)
    return result


def assemble(c, tenant, project, values):
    profile = json.loads(
        c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0]
    )
    current_text = "；".join(
        filter(None, [values.get("brief"), values.get("facts"), values.get("ownCopy")])
    )
    # A verified public story carries its own subject and copy, independent of unrelated notes.
    if values.get("shopDraft"):
        selected, recalled, facts = [], [], []
    else:
        selected, recalled = context_memory.select_memories(c, tenant, project, current_text)
        facts = [profile.get("facts", "")]
    price = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*元")
    confirmed = re.search(
        r"本次(?:按|以|用)\s*(\d+(?:\.\d+)?)\s*元(?:为准)?", current_text
    )
    tones = [profile.get("tone", "")]
    source = values.copy()
    used_recalled = []
    for r, meta in zip(selected, recalled):
        if r["kind"] == "asset":
            source.setdefault("asset", r["value"])
            used_recalled.append(meta)
        else:
            if r["kind"] == "fact" and r["name"] in current_text:
                old_prices = set(price.findall(r["value"]))
                # Only compare a price explicitly associated with the same named fact.
                amounts = set(
                    re.findall(
                        re.escape(r["name"])
                        + r"[：:\s为是售价约]*(\d+(?:\.\d+)?)\s*元",
                        current_text,
                    )
                )
                if old_prices and amounts - old_prices:
                    if confirmed and confirmed[1] in amounts:
                        continue
                    raise ValueError(
                        f"记忆里的{r['name']}为{r['value']}，与本次金额不同。请回复「本次以具体金额元为准」。"
                    )
            target = tones if r["kind"] == "preference" else facts
            target.append(r["name"] + "：" + r["value"])
            used_recalled.append(meta)
    if values.get("shopShot") and not shop_stories.OVERRIDE.search(values.get("facts", "")):
        profile["shopShot"] = values["shopShot"]
        profile["shopVisual"] = values.get("shopVisual", "")
    elif not values.get("ownCopy") and re.search("本店特色|店里特色|来店理由|招牌服务|为什么选我", current_text):
        if habit := shop_stories.current(c, tenant, profile, current_text):
            facts.append(habit.choice.action)
            profile["shopShot"] = habit.choice.shot
            profile["shopVisual"] = habit.choice.visual
    profile.update(
        facts="；".join(filter(None, facts)), tone="；".join(filter(None, tones))
    )
    source["deliveryMode"] = {"poster": "image", "video": "video", "copy": None}.get(
        values.get("kind")
    )
    source.setdefault("assetMode", "original")
    source["_recalled"] = used_recalled
    return source, profile


def plan_task(services, c, tenant, project, values):
    source, profile = assemble(c, tenant, project, values)
    agent_context = dict(kind=values["kind"], profile=profile)
    if values["kind"] == "video" and values.get("knowledgeVisual"):
        # A remembered product photo does not belong in a drawing of a concept.
        source["asset"] = ""
        source["_recalled"] = [m for m in source["_recalled"] if m.get("kind") != "asset"]
        agent_context["knowledgeVisual"] = values["knowledgeVisual"]
    recalled = source.pop("_recalled", [])
    if values.get("facts"):
        combined = source["brief"] + "。" + values["facts"]
        if len(combined) > 1200:
            raise ValueError("完整需求超过 1200 字，请缩短补充内容。")
        source["brief"] = combined
    if (
        not profile.get("product")
        and not source.get("asset")
        and not values.get("ownCopy")
        and re.fullmatch(
            r"(?:请|帮我|我想|想要|给我|来|做|制作|生成|写|个|一|张|条|份|宣传|营销|推广|海报|视频|文案|短片|都由你决定|[，。！\s])+",
            source["brief"],
        )
    ):
        return dict(ready=False, message="这次想推广哪件商品、服务或活动？")
    if own := values.get("ownCopy"):
        # Treat explicit, supplied copy like the merchant's written brief for the factual checks.
        profile["facts"] = "；".join(filter(None, [profile.get("facts"), own]))
    result = auto_creation.coordinate(
        services,
        c,
        tenant,
        source,
        agent_context=agent_context,
    )
    if result.get("shared") is not None:
        result["shared"]["recalledMemories"] = recalled
        if any(i["spec"]["plan"].get("productNarration") for i in result["items"]):
            product = values.get("promotedItem") or profile.get("product") or result["shared"]["product"]
            offer = merchant_offer.confirmed_offer(values.get("brief"), values.get("facts"), product)
            if offer:
                result["shared"]["merchantOffer"] = offer
                for item in result["items"]:
                    item["spec"]["plan"]["merchantOffer"] = offer
    for entry in result.get("items", []):
        spec = entry["spec"]
        spec["plan"]["capability"] = CAPABILITIES[spec["kind"]]
        if values.get("blindBriefId"):
            spec["plan"]["blindBriefId"] = values["blindBriefId"]
    return result


def revision_request(text, base):
    if re.search(r"(?<![a-z0-9])H3(?![a-z0-9])", text, re.I) and "背景" in text:
        if re.search(r"(?:不用|不要(?:使用|用)?|无需(?:使用)?|别用)\s*H3", text, re.I):
            raise ValueError("本次操作会调用 H3，请确认需要替换动态背景。")
        if re.search(r"改价|调价|改为\s*\d|改成\s*\d|(?:更换|重录|重写|修改)(?:字幕|配音|口播|文案)", text):
            raise ValueError("背景对照会锁定原商品、台词与价格，请单独提交其他修改。")
        return dict(action="h3-background", base=base, instruction=text)
    if re.search(r"片尾|结尾|最后一[句镜]", text) and re.search(r"口吻|语气|读法|配音|试听", text):
        from .merchant_offer import parse_change
        price_clause = None
        product = ""
        for clause in re.split(r"[，,。；;\n]+", text):
            clause = clause.strip()
            if not clause:
                continue
            named = re.fullmatch(r"(?:把|将)?(.{1,60}?)的((?:周|星期|礼拜).+)", clause)
            candidate = named[2] if named else clause
            if parse_change(candidate):
                if price_clause:
                    raise ValueError("请一次修改一个活动价。")
                price_clause = candidate
                product = named[1] if named else ""
            elif not (re.fullmatch(r"(?:再|请|并|然后|只|把|将|帮我|让我|先|用|给我|想|听|试|换|改|成|为|的|一下|两种|两版|一个|更|一点|轻快|明亮|活泼|温暖|温和|亲切|自然|声音|片尾|结尾|最后一句|最后一镜|口吻|语气|配音|读法|试听|读|说)+", clause)
                      or re.fullmatch(r"保留原[画图]面?|保留前两镜|核对海报、口播、字幕和配文", clause)):
                raise ValueError("请写明原价、新价和片尾读法，其他修改可以单独提交。")
        return dict(action="edit" if price_clause else "ending", base=base,
                    instruction=price_clause, product=product, endingPreview=True)
    action = "edit"
    if re.search(r"太长|短一点|精简|缩短", text):
        action = "shorten"
    elif re.search(r"换一张|换张图|换图", text):
        action = "image"
    elif re.search(r"构图|排版|版式", text):
        action = "layout"
    elif re.search(r"换个创意|换个角度", text):
        action = "revision"
    if ratio := requested_ratio(text):
        return dict(action="ratio", base=base, ratio=ratio)
    return dict(
        action=action, base=base, instruction=text, duplicate="照这个再做" in text
    )


def revision_plan(services, c, tenant, values):
    ref = values["workRef"]
    work = services["owner"](c, "work", ref["id"], tenant)
    result = services["make_revision_quote"](tenant, work["id"], values["edit"])
    base = c.execute(
        "SELECT copy FROM version WHERE work=? AND n=?", (work["id"], ref["version"])
    ).fetchone()
    cp = json.loads(base[0])
    if result["changes"]:
        cp.update(result["changes"])
    locked = {k: cp.get(k, "") for k in ("title", "body", "cta", "offer", "terms")}
    brief = dict(deliveries=["作品修改"], facts=[], shortOptions=result["options"])
    if result.get("filmScope"):
        brief.update(result["filmScope"])
    return result, brief, locked


# These adapters route only to the versioned, in-process production engines. An uploaded
# reference can supply creative material but cannot register tools or choose a billing action.
CAPABILITIES = {
    "copy": dict(
        id="merchant.copy",
        name="营销文案",
        version=1,
        fallbackVersion=1,
        supportedTasks=["copy", "poster", "video"],
        dependencies=["hiccai-wenan", "copy_choices"],
        routes=["text"],
        inputs=["brief", "facts"],
        inputSchema={"brief": "string(1..1200)", "facts": "string(0..400)"},
        output="copy.txt",
        outputSchema={"title": "string", "body": "string", "cta": "string"},
        timeoutSeconds=45,
        costCap=10,
        permission="merchant:approved_quote",
    ),
    "poster": dict(
        id="merchant.poster",
        name="海报设计",
        version=1,
        fallbackVersion=1,
        supportedTasks=["poster", "revision"],
        dependencies=["hiccai-haibao", "visual_review"],
        routes=["text", "image", "vision"],
        inputs=["brief", "lockedCopy", "assets"],
        inputSchema={"brief": "string", "ratio": "enum", "imageCount": "int(1..2)", "lockedCopy": "object"},
        output="poster.png",
        outputSchema={"png": "binary/png", "copy": "object", "review": "object"},
        timeoutSeconds=120,
        costCap=40,
        permission="merchant:approved_quote",
    ),
    "video": dict(
        id="merchant.video",
        name="短片制作",
        version=1,
        fallbackVersion=1,
        supportedTasks=["video"],
        dependencies=["video_storyboard@1.2.0", "openmontage-product-video@1.0.0", "film_timing", "film_edit", "visual_review"],
        routes=["text", "video", "vision"],
        inputs=["brief", "facts", "duration", "assets", "shotClips"],
        inputSchema={"brief": "string", "ratio": "enum", "duration": "enum(15,30,45)", "shotClips": "optional array"},
        output="video.mp4",
        outputSchema={"mp4": "binary/mp4", "storyboard": "array", "review": "object"},
        timeoutSeconds=300,
        costCap=120,
        permission="merchant:approved_quote",
    ),
    "knowledge_and_sales": dict(
        id="merchant.knowledge_and_sales",
        name="知识与销售辅导",
        version=1,
        fallbackVersion=1,
        supportedTasks=["sales_coach", "knowledge", "playbook", "content_plan"],
        dependencies=["knowledge_asset", "context_memory", "compliance_guardrails"],
        routes=["text"],
        inputs=["mode", "query", "industry", "businessRole"],
        inputSchema={"mode": "enum(sales_coach,knowledge,playbook)", "query": "string(1..1200)"},
        output="consult_card.json",
        outputSchema={"card": "object", "riskLevel": "enum(L1,L2,L3)", "complianceNotice": "string"},
        timeoutSeconds=20,
        costCap=0,
        permission="merchant:consult_quota",
    ),
    "daily_recommender": dict(
        id="merchant.daily_recommender",
        name="每日选题",
        version=1,
        fallbackVersion=1,
        supportedTasks=["recommendations"],
        dependencies=["knowledge_asset", "topics"],
        routes=["text"],
        inputs=["industry", "businessRole", "offset"],
        inputSchema={"industry": "string", "businessRole": "enum(store_owner,staff_sales,solo_advisor)"},
        output="recommendations.json",
        outputSchema={"items": "array"},
        timeoutSeconds=10,
        costCap=0,
        permission="merchant:free_recommend",
    ),
    "campaign_playbook": dict(
        id="merchant.campaign_playbook",
        name="活动策划",
        version=1,
        fallbackVersion=1,
        supportedTasks=["campaign_confirm"],
        dependencies=["knowledge_asset", "agent_project", "agent_memory"],
        routes=["text"],
        inputs=["title", "rules", "selectedMaterials"],
        inputSchema={"title": "string", "rules": "object", "selectedMaterials": "array"},
        output="campaign_bundle.json",
        outputSchema={"project": "object", "createdTasks": "array", "materialQuotes": "array"},
        timeoutSeconds=30,
        costCap=0,
        permission="merchant:confirmed_rules",
    ),
    "offline_material": dict(
        id="merchant.offline_material",
        name="线下物料",
        version=1,
        fallbackVersion=1,
        supportedTasks=["offline_material"],
        dependencies=["material_spec", "print_material", "fontTools", "qrcode", "cv2"],
        routes=["local"],
        inputs=["specKind", "widthMm", "heightMm", "title", "qrUrl", "asset"],
        inputSchema={"specKind": "enum(x_stand,rollup,board,wall_sticker,floor_sticker,table_card)", "widthMm": "int", "heightMm": "int"},
        output="material.pdf",
        outputSchema={"pdf": "application/pdf", "preview": "image/png", "report": "object"},
        timeoutSeconds=30,
        costCap=20,
        permission="merchant:approved_quote",
    ),
}


def capability_registry(c):
    """Return registered capabilities enriched with live provider health status (PRD §22)."""
    overview = providers.overview(c)
    breakers = set(overview.get("openBreakers") or [])
    items = []
    for cap in CAPABILITIES.values():
        degraded = [r for r in cap["routes"] if any(b.endswith(":" + r) or b == r for b in breakers)]
        entry = {key: value for key, value in cap.items() if key != "dependencies"}
        items.append({**entry, "health": "degraded" if degraded else "healthy", "degradedRoutes": degraded})
    return items
