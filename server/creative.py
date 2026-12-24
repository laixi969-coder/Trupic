"""Creative planning, licensed reference methods, and grounded copy generation."""

import datetime as dt
import hashlib
import json
import re

from . import humanizer, model, wenan
from .campaign import (
    LOCKED, OFFER,
    complete_body, public_evidence, public_facts,
    offer_and_terms,
)
from .design import GALLERY, direction
from .industry_notes import brief_for
from .sales_evidence import EXPERIENCE

CASES = [
    dict(id=key, title=GALLERY["photos"]["case-" + key]["title"], industry=industry, kind="营销海报",
         method=method, lesson=lesson, brief=GALLERY["photos"]["case-" + key]["brief"])
    for key, industry, method, lesson in (
        ("matcha", "茶饮咖啡", "让颜色先说话", "从饮品取一个主色，用流动的纹理带出标题。"),
        ("pool", "休闲娱乐", "从下班的瞬间切入", "让球杆斜线把视线引向白球，用一句邀请把下班与碰面连起来。"),
        ("citrus", "茶饮咖啡", "放大一个感官细节", "用杯中的螺旋线与气泡引导目光，标题沿杯口上方落位。"),
        ("bakery", "烘焙甜品", "把商品放回生活里", "以早餐桌面建立场景，靠近真实的切面和酥屑。"),
    )
]
# Visual categories supply a subject and camera cue for layout.
SCENES = [
    ('台球|桌球|球房', '台球', '撞球的一瞬'),
    ('火锅|锅底|涮肉', '火锅', '围桌的距离'),
    ('抹茶|奶茶|茶饮|咖啡|柑橘|饮品|果茶|饮料', '饮品', '手边的一杯'),
    ('面包|可颂|烘焙|甜品|蛋糕', '烘焙', '清晨的第一口'),
    ('美容|护肤|美甲|护理|美发', '日常护理', '日常的一刻'),
    ('花店|花束|鲜花|花艺', '花艺', '挑选花束的瞬间'),
    ('书店|图书|阅读', '阅读', '翻开一页'),
    ('服装|穿搭|衣服|穿搭', '穿搭', '出门前的搭配'),
    ('健身|瑜伽|运动', '运动', '出发前一刻'),
]
FALLBACK = ("", "门店", "日常的发现")
METHODS = {
    "moment": "从生活瞬间切入",
    "question": "用一个问题开场",
    "invite": "用邀请带出行动",
}
RISK = re.compile(
    r"全网第一|全市第一|100%有效|百分百有效|保证治愈|包治百病|永久治愈|零风险"
)
UNKNOWN = re.compile(
    r"(?:打折|折扣|优惠价|满减|优惠力度|价格|折数|售价).{0,7}(?:待定|随便编|你来定|没定|未定)|(?:编造|捏造|虚构).{0,12}(?:价格|折扣|优惠|功效|销量)"
)
NUMCLAIM = re.compile(
    r"\d+(?:\.\d+)?\s*(?:元|折|%|％|天|小时|年|分(?:钟)?\s*\d+\s*秒|分钟|秒|份|杯|位|人|家|店|斤|克)"
)


def scene_for(text, profile):
    for source in [
        text,
        " ".join(str(profile.get(k, "")) for k in ("product", "industry", "facts")),
    ]:
        for scene in SCENES:
            if re.search(scene[0], source):
                return scene
    return FALLBACK


def uidnum(value):
    return int(hashlib.sha256(value.encode()).hexdigest()[:10], 16)


def prepare(brief, profile, history, rule, reference="", facts=""):
    facts = public_evidence(facts)
    if profile.get("facts"):
        profile = {**profile, "facts": public_evidence(profile["facts"])}
    sector, art = direction(brief, profile)
    saved_sector = direction("", profile)[0]
    if sector != saved_sector and saved_sector != "general":
        profile = {
            k: v
            for k, v in profile.items()
            if k not in ("industry", "product", "facts")
        }
    context = " ".join([brief, facts, profile.get("facts", "")])
    if RISK.search(context):
        raise ValueError(
            "需求或商家档案里含有绝对化承诺。请换成有依据的经营信息，再开始创作。"
        )
    if UNKNOWN.search(context) and not facts.strip():
        raise ValueError("请把待定的优惠或价格改为已确认的具体信息，或先去掉促销要求。")
    sc = scene_for(brief, profile)
    if sc == FALLBACK and sector != "general":
        sc = (
            *sc[:1],
            art["name"],
            {
                "auto": "看见车身的线条",
                "commerce": "靠近，看见细节",
                "clean": "从一件日常小事开始",
                "home": "触摸日常的纹理",
                "retail": "走进今天的好发现",
                "beauty": "看见光落在瓶身",
            }.get(sector, sc[2]),
        )
    goal = next(
        (
            label
            for pattern, label in [
                ("新客|第一次|首次到店|初次体验", "邀请新客进店"),
                ("复购|回购|老客|回头客|再次到店", "邀请老客再次到店"),
                ("知识|科普", "分享实用知识"),
                ("预订|预约", "引导咨询预约"),
                ("上新|新品", "介绍新商品"),
                ("朋友|聚餐|组局", "邀请朋友相聚"),
            ]
            if re.search(pattern, brief)
        ),
        "介绍商品或活动",
    )
    audience = profile.get("audience") or next(
        (
            a
            for a in ["上班族", "年轻人", "学生", "朋友", "老顾客", "附近居民", "家庭"]
            if a in brief
        ),
        "附近可能对" + sc[1] + "感兴趣的人",
    )
    method = rule["method"]
    if "？" in brief or "悬念" in brief:
        method = "question"
    if goal in ("邀请朋友相聚", "邀请老客再次到店"):
        method = "invite"
    used = [w.get("method") for w in history[:3]]
    if method in used[:1]:
        method = next(m for m in METHODS if m != method and m not in used[:1])
    match = next((c for c in CASES if c["id"] == reference), None)
    if not match:
        match = CASES[(list(METHODS).index(method) + uidnum(sc[1]) % 3) % len(CASES)]
    return dict(
        sector=sector,
        scenePhoto="",
        method=method,
        angle=METHODS[method],
        goal=goal,
        briefGoal=goal,
        audience=audience,
        subject=sc[1],
        reference=match["method"],
        referenceId=match["id"],
        shot=sc[2],
        rule=rule["name"],
        ruleId=rule["id"],
        original=brief,
        facts=facts,
        profile=profile,
        recent=[x.get("title", "") for x in history[:3]],
    )


_DAY = r"(?:[本这下每]?(?:周|星期|礼拜)[一二三四五六日天末]|(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]|\d{4}[-/]\d{1,2}[-/]\d{1,2}|今天|明天|本周|工作日|节假日)"
_CLOCK = r"(?:\d{1,2}(?:[:：]\d{2}|[点时](?:半|\d{1,2}分?)?))"
_PERIOD = r"(?:午市|晚市|早市|上午|下午|晚上|中午|早上|晚间|早|晚)"
_RANGE = r"\s*(?:至|到|[-–—~～])\s*"
_WINDOW = re.compile(
    rf"(?:{_DAY}(?:{_RANGE}(?:{_DAY}|[一二三四五六日天]|\d{{1,2}}[日号]))?)?"
    rf"(?:{_PERIOD})?\s*{_CLOCK}(?:{_RANGE}(?:{_PERIOD})?{_CLOCK})?"
    rf"|{_DAY}(?:{_RANGE}(?:{_DAY}|[一二三四五六日天]|\d{{1,2}}[日号]))?(?:{_PERIOD})?"
)
_LIMIT = re.compile(
    r"^(?:仅(?:限|供|面向|适用|可|会员|新客|老客|到店|堂食|周|星期)|限(?:堂食|外带|本店|到店|每人|每桌|每单|购|用|量)|"
    r"每(?:位|人|单|桌|天|日|店|个账号)(?:仅|限|最多)|不可(?:叠加|同享|与|用)|"
    r"不(?:与|叠加|同享|适用|参与|含|可用)|活动(?:时间|日期|期间)|有效期|截至|截止|"
    r"(?:请|需要?|须|必须|务必)?提前|(?:需|须|需要)(?:到店|预约|预订|出示)|"
    r"定金|订金|押金|运费|配送费|包装费|服务费|优惠券|代金券|抵用券|预约制|售完即止|限时限量|适用(?:门店|范围|于)|节假日|周末除外|全店|全场|不限|无其他限制|长期)"
)


def promotion_terms(brief):
    """Keep the terms, even when a price and its validity share one clause."""
    terms = {}
    for part in re.split(r"[，,。；;！？\n]", brief):
        part = part.strip()
        if not part:
            continue
        price = OFFER.search(part)
        window = _WINDOW.search(part)
        if _LIMIT.match(part) and not (window and price and window.end() <= price.start()):
            terms[part] = None
            continue
        if window and not re.search(r"排期|拍摄|发布|发圈|发帖|出图|上线|文案用|标题用", part):
            text = window[0].strip()
            tail = part[window.end():].strip()
            ending = re.match(r"(?:有效|供应|适用|可用|限定|除外|截止|前|后)", tail)
            # A conversational opening such as 今天吃顿火锅 is not a validity date.
            if not tail or price or ending or re.search(_CLOCK, text):
                terms[text + (ending[0] if ending else "")] = None
        if price:
            tail = part[price.end():].strip()
            if _LIMIT.match(tail):
                terms[tail] = None
    return "，".join(terms)


def copy_inputs(plan):
    """Quote metadata and merchant-specified text, before a model writes any copy."""
    locked = LOCKED.search(plan["original"])
    offer, terms = offer_and_terms(plan, promotion_terms)
    return dict(title=locked.group(1) if locked else "", body="", cta="", detailLine="",
                offer=offer, terms=terms, angle=plan["angle"], method=plan["method"],
                shot=plan["shot"], engine="", review="")


def draft_copy(plan, variant=0):
    """Prepare a factual preview for older quote and internal preview callers."""
    draft = copy_inputs(plan)
    draft["title"] = draft["title"] or plan["profile"].get("product") or plan["subject"]
    draft["body"] = complete_body(plan, "", draft["offer"], draft["terms"])
    draft["detailLine"] = draft["body"]
    draft["engine"] = "商家资料预览"
    return draft


COMPARISON = re.compile(
    r"(?:比[^，。！？；\n]{1,14}?|翻了?)[零一二两三四五六七八九十百0-9]+(?:\.\d+)?(?:倍|圈|成|厘米|毫米)"
)
# An invitation is fine. A claimed past visit or endorsement needs evidence.
TESTIMONIAL = re.compile(
    r"(?:我(?:们)?|刚刚?|昨天|上次|这周末|今天)(?:刚|已经|亲自|特意|又)?"
    r"(?:去(?:了)?(?:这家店|店里|门店)|到店|进店|来店里)?(?:试|买|吃|喝|体验|用|去)(?:过|了)"
    r"|我(?:刚|又|已经)?(?:选了|入手了|下单了)|(?:顾客|客户|老客|大家)(?:一致|都说|都觉得|都夸|纷纷表示)"
    r"|(?:亲测|实测)(?:有效|好用|好喝|好吃|好评)|保证不翻车"
)


def unconfirmed_number(content, known):
    def claims(text):
        return {re.sub(r"\s+", "", match) for match in NUMCLAIM.findall(text) + COMPARISON.findall(text)}

    return bool(claims(content) - claims(known))


def unsupported_copy(content, known):
    # A private cost or a hypothetical price inside the brief is not a public claim.
    if public_facts(content) != content:
        return True
    known = public_evidence(known)
    guarded = (
        "免费",
        "导流顺畅",
        "零失败",
        "保温性",
        "全程带教",
        "体验课",
        "不限量",
        "无添加",
        "有机",
        "纯天然",
        "现做",
        "手工",
        "手作",
        "进口",
        "包邮",
        "限量",
        "当天送达",
        "医美级",
        "零糖",
        "正品保证",
        "隔音",
        "通过实测",
        "私密性良好",
        "彼此不打扰",
        "互不打扰",
        "不掉渣",
        "不粘手",
        "不烫手",
        "手绘",
        "刻字",
        "显腿长",
        "不勒腰",
        "外皮酥脆",
        "降噪",
        "隔绝",
        "蓝牙",
        "防水",
        "无线充电",
        "抗菌",
    )
    if re.search("包间|会议室|包厢", known):
        if any(m[0] not in known for m in re.finditer("私密|安静|静谧|隔音|保密|外面听不见", content)):
            return True
    if re.search(r"耳机|耳罩|耳塞", known):
        implied_effect = re.search(
            r"(?:世界|外界|周围|办公室|工位|人声|杂音|噪[声音])[^，。！？；\n]{0,8}(?:静音|消失|听不见)|"
            r"(?:屏蔽|挡住|听不见)[^，。！？；\n]{0,5}(?:人声|闲聊|杂音|噪[声音])", content,
        )
        if implied_effect and implied_effect.group() not in known:
            return True
    return (
        RISK.search(content)
        or any(m[0] not in known for m in re.finditer(EXPERIENCE, content))
        or unconfirmed_number(content, known)
        or any(m.group() not in known for m in TESTIMONIAL.finditer(content))
        or any(x in content and x not in known for x in guarded)
    )


def stated_positions(text):
    # “杯壁上有纹路” describes a surface; “抹茶在上” asserts where an ingredient sits.
    positions = re.findall(r"(?:在|位于)([上下左右])(?=[，。！？、,!?\s]|$)|([上下左右])(?:方|侧|层|部|边|面)", text)
    return {short or full for short, full in positions}


def add_poster_copy(plan, existing, request):
    """Draft only the additions and review them before the merchant sees the quote."""
    active = {**plan, "kind": "poster", "original": request}
    active["facts"] = "。".join(filter(None, (plan.get("facts"), plan["original"])))
    offer, terms = offer_and_terms(active, promotion_terms)
    deal = {k: existing.get(k) or v for k, v in (("offer", offer), ("terms", terms))}
    action = wenan.poster_action(active)
    replace_cta = bool(existing.get("cta") and wenan.refresh_closing(request))
    evidence = {
        "商家此次要求": request, "原简报": plan["original"], "商品资料": plan["profile"],
        "已知事实": plan.get("facts", ""), "原图观察": wenan.photo_observation(plan),
        "已有定稿": {k: existing.get(k, "") for k in ("title", "body", "cta")},
        "将独立排印的价格和条件": deal, "行动目标": action,
    }
    skill = wenan.instructions(active)
    task = (skill + "\n你给已经定稿的海报增加支持文案。只返回 JSON，body 是新增亮点文字，cta 是新增行动句。"
            "保留原稿，不重写、不复述已有标题或正文。可把真有区别的亮点分行列出。价格和条件将独立排印，不必重复。"
            "已有行动句、只要求亮点或没有行动依据时 cta 留空。用一个读者能做的动词和具体对象收尾。"
            "按资料区分能看见的东西和未经验证的品质、口感或工艺，不虚构渠道、地址、限时、折扣或功效。")
    if replace_cta:
        task += " 商家要求重写原有收尾。仅在 cta 提供新的行动钩子，body 留空。"
    known = "。".join((request, active["facts"], json.dumps(plan["profile"], ensure_ascii=False),
                      wenan.photo_observation(plan), *evidence["已有定稿"].values()))
    for _ in range(3):
        try:
            draft, engine = model.ask(task, evidence, 750)
        except OSError as exc:
            raise ValueError(model.copy_failure_message(exc)) from exc
        if not isinstance(draft, dict) or not all(isinstance(draft.get(k), str) for k in ("body", "cta")):
            continue
        body, cta = draft["body"].strip(), draft["cta"].strip()
        previous = existing.get("body", "")
        if body.startswith(previous) and previous:
            body = body[len(previous):].lstrip(" \n，。；")
        if replace_cta:
            body = ""
        elif existing.get("cta") or wenan.no_cta(active):
            cta = ""
        if (replace_cta and not cta) or wenan.generic_closing(cta, active):
            evidence["返修要求"] = "这句只交代购买动作。保留真实渠道，在行动句里给出与本品有关、顾客可以亲自验证或比较的理由。"
            continue
        text = body + " " + cta
        if (len(body) + len(previous) > wenan.POSTER_FIELD_LIMIT or len(cta) > wenan.POSTER_FIELD_LIMIT
                or unsupported_copy(text, known) or wenan.unconfirmed_channel(text, known)
                or any(m.group().strip() not in deal["offer"] + deal["terms"] for m in OFFER.finditer(text))
                or action and not (existing.get("cta") or cta)
                or not (body or cta or any(v and v != existing.get(k) for k, v in deal.items()))):
            evidence["返修要求"] = "请核对资料，仅补确有依据的新信息与商家要求的行动。"
            continue
        needs_hook = wenan.needs_closing_hook(cta, active)
        try:
            hook_review = ("遮住标题和正文单读行动句。对换同品类商品，若只是通用邀约、仅多了品名或复述主标题，退稿。"
                           "分别按字符串返回 hookFact 和 hookLine。hookFact 从资料原句中连续复制一个最短的实物名词或条件；"
                           "hookLine 从行动句连续复制能体现顾客所得的短语。禁止概括、拼接两段或给摘录加书名号。"
                           if needs_hook else "")
            review, _ = model.ask("独立复核新增文案与此次要求、原稿、商品和入口是否一致。"
                                  "逐项核查亮点根据、报价条件、行动是否有依据。仅返回 JSON，含 ok 和简短 reason。" + hook_review,
                                  {**evidence, "新增亮点": body, "新增行动": cta}, 350)
        except OSError as exc:
            raise ValueError(model.copy_failure_message(exc)) from exc
        if isinstance(review, dict) and review.get("ok") is True:
            if needs_hook and not wenan.hook_evidence(review, known, cta):
                evidence["返修要求"] = "审稿未从行动句读到和资料相连的具体理由。换一个顾客会在意的动作或选择。"
                continue
            receipt = wenan.record(active, "补充文案与复核")
            if needs_hook:
                receipt["closingHook"] = {key: review[key].strip() for key in ("hookFact", "hookLine")}
            return {**existing, **deal, "body": "\n".join(filter(None, (previous, body))),
                    "cta": cta or existing.get("cta", ""), "supplementSkill": receipt,
                    "supplementEngine": engine}
        evidence["返修要求"] = str((review or {}).get("reason", "核对事实和行动入口。"))[:180] if isinstance(review, dict) else "请核对事实和行动入口。"
    raise ValueError("这次补写未通过审稿。可重新生成，也可补充一项商品细节或希望顾客做的具体动作。")


def generate_copy(plan, variant=0, *, revision_note=""):
    base = copy_inputs(plan)
    if not model.engine_name():
        raise ValueError("请在模型平台启用文字模型后生成文案。")
    spec = wenan.spec_line(plan)
    narrated = plan.get("productNarration") is True
    if narrated:
        prompt = wenan.PRODUCT_NARRATION + (
            " 开场直接给顾客一个选择或动作，删掉只喊人看的开头。中镜指向一处能放大验证的差别，"
            "收尾接着这处差别说顾客可以怎么选、怎么试。只说来店里点一杯、来试试之类不算理由。"
            "已有指定台词按原句保留。"
        )
    else:
        prompt = (wenan.instructions(plan) + "\n按上述 Skill 和商家要求写成品。只返回 JSON 对象，含 title、body、cta、detailLine。"
                  "cta 在无需行动引导时可为空。detailLine 为可选的短片中段字幕。目标篇幅按用户要求和当前交付尺寸。"
                  " 根据素材重新创作，标题不要照抄整句需求，明确指定的标题和规格须逐字保留。")
    poster = plan.get("kind") == "poster"
    locked = LOCKED.search(plan["original"])
    action = wenan.poster_action(plan) if poster else wenan.conversion(plan)
    hook_required = plan.get("kind") in ("poster", "copy") and wenan.requires_closing(plan, action)
    creative_title = poster and wenan.social_headline(plan)
    if poster:
        prompt += wenan.POSTER_HEADINGS
    scene = wenan.scene_direction(plan) if not (narrated or spec or locked) else ""
    if scene:
        prompt += " 以本次写法为参考，服从用户要求，不能把选题或示例当作已发生的事实。"
    elif not narrated and (focus := brief_for(plan["profile"].get("industry"))):
        prompt += (f" 从顾客想要的感受或担心的代价中选一个。仅作选题参考，不能当顾客原话。“{focus.choice}”"
                   " 只选原始资料支持的细节。缺少条件不编优惠，不输出内部经营判断。")
        if plan.get("kind") == "video":
            prompt += " 开头让人认出商品，中段字幕说出一个镜头能验证的差别，片尾留给已确认的条件，三镜不重复。"
        if poster:
            prompt += " 标题和主图合起来只讲一个吸引点，保留完整的交易门槛、时段和例外条件。"
    if re.search("包间|包厢|会议室", plan["original"] + plan["facts"]):
        prompt += " 写谁和谁一起做什么，只描述已知布局。不要形容房间氛围，不推断环境效果。"
    if hook_required:
        prompt += " 本次需要闭环。末句写顾客能借商品细节验证、比较或回应的一步。"
    if not action and not poster and not narrated and not hook_required:
        prompt += " 本次没有指定交易动作，cta 留空。片名和商品名是资料，除非用户明确指定标题，否则可以另写创意标题。"
    elif action and not action["channel"] and not narrated:
        prompt += " 未提供渠道，不得写点击、私信、扫码或拨打电话。"
    if not narrated and plan.get("kind") == "copy":
        prompt += " 别添加工艺、关系或亲历。已确认的价格、条件与规格会另行补齐，正文用短句写一个具体选择或动作，不复述清单。"
    if revision_note:
        prompt += " 上一稿需要重写：" + revision_note
        prompt += ("。围绕原图重写三句台词，保留商家指定字句、价格和适用条件。"
                   if narrated else "。围绕用户提供的主题重新写标题和正文，保留明确指定的字句和交易条件。不要复述创作需求。")
    if spec:
        prompt += " 本次只交一行已给定的规格，放入 title，body 与 cta 留空。"
    try:
        directions = plan.get("promptBrief", {}).get("prompts", {})
        inputs = {
            "plan": {k: plan[k] for k in ("original", "facts", "profile", "sourceReview", "markedDetail", "goal", "kind") if k in plan},
            "writingBrief": directions.get("copy", ""),
            "filmBrief": directions.get("video", ""),
            "variation": variant,
        }
        if scene:
            inputs["本次写法"] = scene
            if plan.get("kind") == "copy" and not (action or hook_required or revision_note) and not re.search(
                r"\d|[一二三四五六七八九十两][句段行]|字数|字以内|长文|详细|改写|只要|只写|系列", plan["original"]
            ):
                prompt += " 只写标题和两句短正文，紧扣本次写法里的动作与选法，用建议语气。不要添加其他内容，cta 和 detailLine 留空。"
        if narrated:
            source = plan.get("sourceReview", {})
            inputs = {
                "商家需求": plan["original"], "商家补充": plan["facts"],
                "商品资料": {k: plan["profile"][k] for k in ("product", "facts") if plan["profile"].get(k)},
                "原图所见": source.get("reason", ""),
                "商品细节": (plan.get("markedDetail") or source.get("visualDetail") or {}).get("label", ""),
            }
            if study := plan.get("skillPlan", {}).get("study"):
                inputs["镜头安排参考"] = study["direction"]
        val, engine = model.ask(prompt, inputs)
        if not isinstance(val, dict):
            return {**base, "reviewFlag": "模型草稿格式异常"}
        if narrated:
            spoken_fields = {"title": "开场台词", "detailLine": "细节台词", "cta": "收尾台词", "body": "发布配文"}
            val = {key: val.get(label) for key, label in spoken_fields.items()}
        humanizer.humanize_copy_draft(val, locked_title=bool(locked or spec or poster))
        if poster and wenan.only_headline(plan):
            val["body"] = ""
        if plan.get("kind") == "copy" and not (narrated or spec or action or locked):
            # Preserve a complete confirmed schedule verbatim, including exceptions.
            if hours := wenan.hours_notice(plan):
                val.update(title="营业时间通知", body=hours, cta="", detailLine="")
        if locked:
            val["title"] = locked.group(1)
        limits = (("title", wenan.POSTER_FIELD_LIMIT), ("body", wenan.POSTER_FIELD_LIMIT), ("cta", wenan.POSTER_FIELD_LIMIT)) if poster else (
            ("title", max(len(locked.group(1)) if locked else 30, len(spec))), ("body", 260), ("cta", 40))
        for k, maxlen in limits:
            if (
                not isinstance(val.get(k), str)
                or not (0 if k == "cta" or ((poster or spec) and k == "body") else 1)
                <= len(val[k].strip())
                <= maxlen
            ):
                return {**base, "reviewFlag": "模型草稿格式异常"}
        if (not spec and not LOCKED.search(plan["original"]) and not wenan.factual_only(plan["original"])
                and val["title"].strip() == plan["original"].strip()):
            return {**base, "reviewFlag": "标题复述了输入需求"}
        if creative_title and wenan.copied_headline(val["title"], plan["original"]):
            return {**base, "reviewFlag": "海报主标题照搬了需求", "revisionNote": "请从素材或顾客动机另写主标题。"}
        if spec and (
            val["title"].strip() != spec or val["body"].strip() or val["cta"].strip()
        ):
            return {**base, "reviewFlag": "模型草稿格式异常"}
        if not action and not narrated and not hook_required and (not poster or wenan.no_cta(plan)):
            val["cta"] = ""
        elif not narrated and (literal := wenan.literal_closing(plan)):
            val["cta"] = literal
        detail = val.get("detailLine", "")
        if not isinstance(detail, str) or len(detail) > 32:
            return {**base, "reviewFlag": "模型草稿格式异常"}
        if locked:
            val["title"] = locked.group(1)
        if narrated:
            spoken = (val["title"], detail, val["cta"])
            if (any(not line.strip() or len(line.strip()) > limit for line, limit in zip(spoken, (15, 36, 24)))
                    or len({re.sub(r"\W", "", line) for line in spoken}) < 3):
                return {**base, "reviewFlag": "三镜口播稿不合时长",
                        "revisionNote": "请写三句简短口语，开场、中段、收尾均需有可朗读的定稿。"}
            if wenan.generic_closing(val["cta"], plan):
                return {**base, "reviewFlag": "口播收尾只有泛泛的邀请",
                        "revisionNote": "承接中镜可见的商品细节，邀请顾客做一次具体选择。保留已确认的活动条件。"}
        content = " ".join((val["title"], val["body"], val["cta"], detail))
        known = "。".join((plan["original"], plan["facts"], json.dumps(plan["profile"], ensure_ascii=False)))
        if unsupported_copy(content, known):
            return {**base, "reviewFlag": "模型草稿含未经确认的声明"}
        if narrated:
            observations = " ".join((known, inputs["原图所见"], inputs["商品细节"]))
            if stated_positions(content) - stated_positions(observations):
                return {**base, "reviewFlag": "口播增加了未经确认的商品位置",
                        "revisionNote": "只描述资料里确认的视觉细节。删去位置推断，尤其不要自行指定上下层或左右侧。"}
        if cliché := wenan.cliche_error(content, plan["original"]):
            return {**base, "reviewFlag": "文案含空泛AI套话", "revisionNote": cliché}
        if creative_title and (b_err := wenan.broadcast_error(val["title"], plan["original"])):
            return {**base, "reviewFlag": "主标题缺少社交货币", "revisionNote": b_err}
        if hook_required and not val["cta"].strip():
            return {**base, "reviewFlag": "海报缺少行动钩子", "revisionNote": "用本次商品的具体细节接住标题，补写顾客能做的一步。"}
        if (poster or hook_required or (plan.get("kind") == "copy" and action)) and wenan.generic_closing(val["cta"], plan):
            return {**base, "reviewFlag": "行动句缺少具体理由", "revisionNote": wenan.CLOSING_HOOK}
        headline_review = (
            " 单独遮住正文和行动号召审主标题：第一眼读懂了吗，商品和这句话有什么关系？"
            "请在心里指出哪条已知卖点或产品用途让哪种顾客情绪成立；移除卖点后若同一句还成立，退稿。资料不足时只允许有根据的用途。核对目标受众与情绪是否相符。"
            "独立判断顾客愿意借用哪句话、收件人会如何接话。通过返回 headlineOk 为 true。" + wenan.EXCHANGE_BRIEF +
            "靠正文解释、换个商品照样成立、只催转发的标题都应退稿。"
            if not narrated and wenan.social_headline(plan)
            else ""
        )
        if headline_review and plan.get("kind") == "copy" and scene:
            headline_review = (
                " 审核这条短文案的标题与正文。标题要有具体选择或让人记住的细节，正文要兑现标题，"
                "给出能照做的办法或有依据的场景。只有空话或冒充顾客体验则退稿。"
                "指出读者可能分享给谁、对方可能怎样回应，通过时 headlineOk 为 true。每项只写一句，理由不超过40字。"
            )
        action_review = (
            " 独立审末句，核对目标、与商品的关系、入口依据及动作是否唯一。通过时另返 closingOk 为 true。"
            if action
            else ""
        )
        if (poster or plan.get("kind") == "copy") and wenan.needs_closing_hook(val["cta"], plan):
            action_review += " 遮住标题与正文，分别指出哪条商品事实和哪几个字给顾客行动理由。只催到店或换个品名也成立，退稿并说明缺失的理由。"
        audit_hook = hook_required and wenan.needs_closing_hook(val["cta"], plan)
        if audit_hook:
            action_review += " 按字符串返回 hookFact 和 hookLine。分别从商品资料或原图观察、定稿末句连续摘录支撑行动的细节和顾客行动的理由。"
        review_prompt = (
            "核对草稿与商家明确要求、原始资料和原图观察。价格、片名、商品名和限制条件必须准确。"
            "逐句反查卖点。区分可见细节与效果，证据要对应同一对象和条件。邀请或表达心意可以，杜撰实测、体验或承诺须退稿。"
            "行动引导可提出询问，不得编造预约或购买渠道。返回 JSON，ok 为布尔值，reason 简短写出依据。"
            + (" 主标题仅重排品名和价格或加泛用赞词也应退稿。" if creative_title else "")
            + headline_review + action_review
        )
        evidence = {
            "source": known,
            "visual": plan["shot"],
            "上传图片可见内容": wenan.photo_observation(plan),
            "goal": plan["goal"],
            "closing": action,
            "draft": val,
        }
        if narrated:
            review_prompt = (
                wenan.FORMATS["短视频、品牌片、声音广告"] + "\n你是商品事实核对员。商家需求本身就是已经确认的资料，图上可见的细节也可采用。"
                "将三句台词和配文与这些资料比对。核对已写出的品名、数字、优惠、限制条件和购买途径。"
                "需求和草稿均未提价格或优惠时，这一项通过。若商家邀请到店，到店即为已有渠道。"
                "聊天式问句和邀请允许。若确有错误，请指出原句和与之冲突的资料。"
                "检查中镜是否回应了开场，收尾有没有接住这个细节。三句只是换词重复、只催到店或下单则退稿。"
                "返回 JSON：ok 为事实准确与否，closingOk 为收尾符合需求与已有渠道与否，reason 写简短依据。"
            )
            evidence = {**inputs, "待核对定稿": {label: val[key] for key, label in spoken_fields.items()}}
        if headline_review:
            review_prompt += " JSON 须分别给出 ok、headlineOk 两个布尔值，另填 shareTo、reply、reason。"
        review, _ = model.ask(review_prompt, evidence, 450)
        if audit_hook and not wenan.hook_evidence(review, known + "。" + wenan.photo_observation(plan), val["cta"]):
            return {**base, "reviewFlag": "行动钩子缺少依据", "revisionNote": "重写商品细节与顾客动作，在复核时分别摘出原句。"}
        if (
            review.get("ok") is not True
            or (headline_review and review.get("headlineOk") is not True)
            or (creative_title and not wenan.concrete_exchange(review, val["title"]))
        ):
            return {
                **base,
                "reviewFlag": "模型草稿复核未通过",
                "revisionNote": str(review.get("reason", ""))[:200],
            }
        if action and (
            review.get("closingOk") is not True
            or not val["cta"].strip()
            or (
                action["channel"]
                and action["channel"] not in val["cta"]
                and not (action["channel"] == "电话" and "来电" in val["cta"])
            )
            or wenan.unconfirmed_channel(val["cta"], known)
        ):
            return {**base, "reviewFlag": "行动引导未通过复核",
                    "revisionNote": "请按照商家要求写一个可执行的行动，只使用已提供的渠道。"}
        body = val["body"].strip()
        if not poster and not spec:
            body = complete_body(plan, body, base["offer"], base["terms"])
        return {
            **base,
            "title": val["title"].strip(),
            **({"sharingReview": {k: review[k].strip() for k in ("shareTo", "reply")}} if creative_title else {}),
            **({"closingReview": {k: review[k] for k in ("hookFact", "hookLine")}} if audit_hook else {}),
            "body": body,
            "cta": val["cta"].strip(),
            "detailLine": detail or base["detailLine"],
            "writingSkill": ({**wenan.record(plan, "逐镜口播创作与复核"),
                              "sections": ["短视频、品牌片、声音广告"]} if narrated else wenan.record(plan, "模型创作与复核")),
            "engine": engine,
            "review": str(review.get("reason", "已复核创意与经营事实。"))[:200],
        }
    except model.InvalidModelOutput:
        return {**base, "reviewFlag": "模型回复格式异常"}
    except Exception as exc:
        return {
            **base,
            "callError": model.copy_failure_message(exc),
            "reviewFlag": "模型调用未完成",
            "review": "模型未返回可用内容。",
        }


def recommendations(profile, history):
    today = dt.date.today()
    week = today.isocalendar()
    key = f"{week.year}-W{week.week:02d}"
    sc = scene_for("", profile)
    subject = profile.get("product") or (sc[1] if sc != FALLBACK else "店里的招牌")
    season = ["冬日", "春日", "夏日", "秋日"][(today.month % 12) // 3]
    entries = [
        (
            f"{season}里的一次碰面",
            "季节灵感",
            f"围绕{subject}，把{season}的相聚写成一句邀请。",
            "sun",
        ),
        (
            "把周末留给老朋友",
            "周末营销",
            f"为{subject}策划周末到店内容，面向结伴出行的朋友。",
            "calendar",
        ),
        (
            "给第一次来的顾客",
            "新客指南",
            f"为第一次了解{subject}的顾客做一份自然、亲切的介绍。",
            "spark",
        ),
    ]
    if sc[1] == "火锅":
        entries = [
            (
                season + "围炉，把朋友叫齐",
                "季节灵感",
                f"从{season}围桌聊天的瞬间宣传{subject}，邀请{profile.get('audience') or '朋友'}相聚。",
                "sun",
            ),
            (
                "今晚谁来下第一筷？",
                "聚餐邀约",
                f"用一个选菜问题为{subject}写一条朋友间的组局邀请。",
                "calendar",
            ),
            (
                "第一次涮，从哪一口开始",
                "新客指南",
                f"为初次来吃{subject}的人设计一次轻松的点菜对话。",
                "spark",
            ),
        ]
    elif sc[1] != "门店":
        entries[0] = (f"{season}里的{subject[:10]}", "季节灵感", entries[0][2], "sun")
        entries[2] = (
            f"第一次来，怎样选{subject[:8]}",
            "新客指南",
            entries[2][2],
            "spark",
        )
    rotation = (week.week + uidnum(subject)) % 3
    entries = entries[rotation:] + entries[:rotation]
    entries.sort(
        key=lambda e: (
            sum(e[0] in h.get("original", "") for h in history),
            -sum(h.get("preferredTag") == e[1] for h in history),
        )
    )
    return [
        dict(
            id=f"{key}-{e[3]}",
            title=e[0],
            tag=e[1],
            brief=e[0] + "。" + e[2],
            icon=e[3],
            week=key,
            recentUses=sum(e[0] in h.get("original", "") for h in history),
            relevance=f"结合{subject}与{profile.get('audience') or '目标顾客'}的{e[1]}。",
            basis="按本周日历与北半球季节推算，结合商家档案选题。",
        )
        for e in entries
    ]
