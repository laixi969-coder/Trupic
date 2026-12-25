"""Merchant-grounded copy directions and the timed lines delivered in a Trupic film."""

import json
import re

from .design import RULES
from .shot_detail import product_detail

ROUTES = json.loads(RULES.with_name("copy-directions.json").read_text())
UNSUPPORTED = re.compile(
    "不支持|不能|不可|不具备|不带|无法|并非|没有|暂不|不提供|无此|不含|别提|不要|不提|禁止|避免|未经|未确认|待确认|待核实|待定|尚未|没确认|是否|假设|比如|例如|参考|竞品|对手|别家|希望能|能否|可能|据说|如果|尚无|未核实|仅限|仅部分|部分型号|仅高配|选装|能不能|可不可以|竞对|友商|待查|暂未|不确定|不清楚|未知"
)


_PRIVATE = re.compile(
    r"进价|供货价|进货价|采购价|拿货价|成本价?|内部(?:价|资料|备注|使用|底价)|底价|毛利|净利|利润率?|员工提成|"
    r"不要外传|不对外|不公开|勿公开|仅供店内|不要告诉顾客|待确认价格|仅供内部|内部成本|禁止外传|不能对外"
)


def public_facts(text):
    """Only project public clauses into collateral. Leave the merchant profile intact."""
    if not text or not _PRIVATE.search(text):
        return text or ""
    parts = re.split(r"(?<=[，。；;！？\n])|(?<=,)(?!\d)", text)
    return "".join(p for p in parts if not _PRIVATE.search(p)).strip(" ，,。；;\n")


_UNVERIFIED = re.compile(
    r"待确认|未确认|没确认|未核实|待核实|没核实|未经核实|待定|不确定|暂不清楚|尚未验证|未授权|假设|参考价|例如|比如|举例|竞品|别家|顾客问|客户问"
)


def public_evidence(text):
    """Do not append draft notes or strip the caveat off a proposed offer."""
    return "".join(
        sentence for sentence in re.split(r"(?<=[。；;！？?\n])", public_facts(text))
        if not _UNVERIFIED.search(sentence) and not sentence.endswith(("?", "？"))
    ).strip()


def evidence_clauses(plan):
    sources = (
        plan["original"],
        plan.get("facts", ""),
        plan["profile"].get("facts", ""),
    )
    positive, excluded = [], []
    for source in sources:
        # Keep comma-delimited caveats with the feature they qualify.
        for sentence in re.findall(r"[^。；;！？?\n]+[！？?]?", public_facts(source)):
            if UNSUPPORTED.search(sentence) or sentence.rstrip().endswith(
                ("？", "?", "吗")
            ):
                excluded.append(sentence)
            else:
                positive.append(sentence)
    return positive, excluded


LOCKED = re.compile(
    r'(?:主标题|(?<![副级])标题)(?:逐字|原样)?(?:使用|写成|写作|定为|保留|用|是|为)?[：:\s]*[「“"]([^」”"]{1,360})[」”"]'
)
COPY_QUOTE = re.compile(r'(?:文案|(?:主|副)?标题)(?:逐字|原样)?(?:使用|写成|写作|定为|保留|用|是|为)?[：:\s]*[「“"]([^」”"]+)[」”"]')
NUMBER = r"\d+(?:\.\d+)?"
COUNT = r"[一二两三四五六七八九十0-9]+"
OFFER = re.compile(
    rf"(?:满|每满)\s*{NUMBER}(?:元|件|杯)?\s*(?:立减|减)\s*{NUMBER}(?:元)?"
    rf"|(?:满|任选){COUNT}(?:件|杯|份)\s*(?:享|打)?\s*{NUMBER}折"
    rf"|第{COUNT}(?:件|杯|份)(?:半价|(?:享|打)?{NUMBER}折)"
    rf"|买{COUNT}[赠送]{COUNT}|(?:立省|优惠|折扣)\s*{NUMBER}\s*[%％]"
    rf"|满\s*{NUMBER}\s*元(?:包邮|免运费|起送)|(?:双|单|{COUNT})人(?:套餐|份|餐|套票)\s*[¥￥]?{NUMBER}\s*元(?:起)?"
    rf"|(?:到店价|早市价|午市价|晚市价|每[杯份位人]|会员专享|会员价|低至|最低|最高|售价|优惠价|活动价|原价|现价|折后价|首单)?\s*[¥￥]?{NUMBER}\s*(?:元|折)(?:起)?(?:\s*[/／]\s*(?:杯|份|位|人|件|套|瓶|单|盒|双|条|桌|碗|斤))?(?:起)?"
    rf"|[¥￥]\s*{NUMBER}(?:\s*[/／]\s*(?:杯|份|位|人|件|套|瓶|单|盒|双|条|桌|碗|斤))?(?:起)?"
)
SPECIFICATION = re.compile(
    rf"(?:约|最高|最长|最低)?(?:续航|净含量|容量|重量|杯容|轴距|口径|直径)(?:约为|最长约|最高约|可达|约|最长|最高|为)?\s*{NUMBER}\s*(?:小时|分钟|毫升|升|毫米|厘米|公斤|千克|克|ml|mm|kg|cm|g)",
    re.I,
)


def quoted_specs(plan):
    facts = "。".join(
        (plan["original"], plan.get("facts", ""), plan["profile"].get("facts", ""))
    )
    return [
        m.group()
        for clause in re.split("[，。；;！?？\n]", public_facts(facts))
        if not re.search("不要|禁止|待定|未确认|不提|是否|未知|假设|比如|例如", clause)
        for m in SPECIFICATION.finditer(clause)
    ]


DECLARED = re.compile(
    r"(?:确认信息|已确认|商品特点|卖点|实物特点)[：:]\s*([^。；;\n]{2,70})"
)


def copy_route(plan):
    for source in (
        plan["original"],
        plan["profile"].get("product", ""),
        plan["subject"],
    ):
        for row in ROUTES:
            if re.search(row["match"], source, re.I):
                return row
    return None


def offer_and_terms(plan, conditions):
    known = "。".join(
        (plan["original"], plan.get("facts", ""), plan["profile"].get("facts", ""))
    )
    known = "，".join(part for part in re.split(r"[，,。；;！？?\n]", public_evidence(known))
                    if not re.search(r"示例|不要|不提|禁止|别写|不写|不展示|勿写|未定|暂定|不确定", part))
    prices = {}
    for match in OFFER.finditer(known):
        prefix = known[:match.start()]
        if re.search(r"(?:定金|订金|押金|运费|配送费|包装费|服务费|优惠券|代金券|抵用券|券面额)[：:\s]*$", prefix):
            continue
        # Skip spending thresholds like "满50元送豆浆" so offer never becomes "28元，50元".
        if re.search(r"(?:消费|单笔|实付|买|凑|堂食)?满[：:\s]*$", prefix):
            continue
        price = match[0].strip()
        # Title, source facts and a model brief may all refer to the same amount.
        if any(p.endswith(price) and re.fullmatch(r"[^\d.]*", p[:-len(price)]) for p in prices):
            continue
        for prev in list(prices):
            if price.endswith(prev) and re.fullmatch(r"[^\d.]+", price[:-len(prev)]):
                del prices[prev]
        prices[price] = None
    return "，".join(prices), conditions(COPY_QUOTE.sub("", known))


def separate_offer(copy):
    """Deal lines that still need to be shown alongside the approved headings."""
    shown = [copy.get("title", ""), copy.get("posterDeck", copy.get("body", "")), copy.get("cta", "")]
    extra = []
    for text in (copy.get("offer"), copy.get("terms")):
        if text and not any(text in line for line in [*shown, *extra]):
            extra.append(text)
    return extra


def published_text(copy, moment=False):
    fields = ("body", "cta") if moment else ("title", "body", "cta")
    lines = [copy[k] for k in fields if copy.get(k)]
    for key in ("offer", "terms"):
        value = copy.get(key)
        if value:
            missing = [part for part in re.split("[，；]", value) if part and not any(part in line for line in lines)]
            if missing:
                lines.append("，".join(missing))
    return "\n\n".join(lines)


def complete_body(plan, body, offer, terms):
    details = [plan.get("facts", ""), plan["profile"].get("facts", "")]
    if plan.get("autoCreation") and plan.get("facts", "").strip() == plan["original"].strip():
        # The one-line brief can include a price. Keep the separate offer and terms.
        details = [plan["profile"].get("facts", "")] if not re.search("仅|限|有效|起售|不与|不叠加|满减|每人|截止|会员|适用", plan["original"]) else details
    found = DECLARED.search(plan["original"])
    if found:
        details.insert(0, found.group(1))
    # Append confirmed facts and conditions after any stylistic shortening.
    lines = [body.strip()]
    for item in (*details, *quoted_specs(plan), offer, terms):
        # Only deduplicate complete statements. A price alone never replaces its conditions.
        for value in re.split(r"[。\n]", public_evidence(item)):
            value = value.strip(" ，。；")
            if value and value not in "。".join(lines):
                lines.append(value)
    return "".join(
        line if line.endswith(("。", "？", "！", "?", "!")) else line + "。"
        for line in lines
        if line
    )


def poster_footer(copy, *details):
    """Keep required deal details legible without repeating the approved headings."""
    lines = [copy.get("title", ""), copy.get("posterDeck", copy.get("body", "")), copy.get("cta", "")]
    extra = []
    for text in details:
        if text and not any(text in line for line in [*lines, *extra]):
            extra.append(text)
    cta = lines[-1]
    if cta and not any(cta in heading for heading in lines[:2]):
        extra.append(cta)
    return " · ".join(extra)


def storyboard(plan, copy, asset=None):
    if content := plan.get("knowledgeVisual"):
        from .knowledge_visuals import storyboard as knowledge_storyboard
        return knowledge_storyboard(content, copy, plan["output"]["duration"])
    if plan.get("bundleRole"):
        line = re.split(r"[。；;\n]", copy["body"], maxsplit=1)[0]
    else:
        line = copy.get("detailLine") or copy["body"].split("。")[0]
        if line.rstrip("。！？") == copy["title"].rstrip("。！？"):
            line = next(
                (part for part in re.split("[。！？]", copy["body"])
                 if part and part != line.rstrip("。！？")),
                plan["subject"],
            )
    closing = copy.get("cta") or plan["profile"].get("name") or copy["title"]
    if not copy.get("cta") and closing == copy["title"] and plan.get("posterArt", {}).get("composition") == "material":
        closing = plan.get("promptBrief", {}).get("reading", {}).get("product") or closing
    if not copy.get("cta") and plan.get("posterArt", {}).get("optics"):
        product = plan["profile"].get("product", "").strip()
        closing = re.sub(r"\s*(?:相机机身|单反机身|机身)$", "", product).strip() or closing
    shots = [
        dict(start=0, end=3, camera="近景切入", line=copy["title"], caption=""),
        dict(start=3, end=6, camera="推进细节", line=line, caption=""),
        dict(
            start=6,
            end=9,
            camera="全景收束",
            line=closing,
            caption=" · ".join(filter(None, (copy.get("offer"), copy.get("terms")))),
        ),
    ]
    art = plan.get("posterArt") or {}
    if art.get("concept"):
        shots[0]["purpose"] = art["concept"]
        shots[2]["purpose"] = "退回完整外形并停住，让观众读完「" + closing + "」。"
    if evidence := product_detail(plan, asset):
        label = evidence["label"]
        shots[1].update(
            line=evidence.get("claim") or label,
            camera="细节特写" if evidence["source"] in ("商家框选", "原图识别") else "原图慢推",
            evidence=evidence,
            purpose="从完整实拍画面缓慢推近。" if evidence["source"] == "完整原图" else f"先在「{label}」上停一拍，再向这处细节缓慢推近。",
        )
        if evidence["source"] == "原图取景":
            shots[1]["camera"] = "原图局部"
            shots[1]["purpose"] = "放大原图中纹理清楚的区域。如需指定部位，可在原图上框选。"
        elif plan.get("photoDetail") and evidence["source"] == "完整原图":
            shots[1]["purpose"] = "原图细节不够清楚，本镜保留全景。可补一张近照或框选要看的部位。"
    elif plan["profile"].get("shopShot"):
        shots[1].update(camera="手部特写", purpose=plan["profile"]["shopShot"])
    elif plan.get("visualSource") == "concept":
        shots[1]["purpose"] = "以场景承接开场，字幕沿用文案里的信息。"
    duration = plan.get("output", {}).get("duration", 9)
    # A longer film opens and closes differently from the fifteen-second cut.
    longer = copy.get("longForm") or {} if duration in (30, 45) else {}
    if longer.get("opening"):
        shots[0]["line"] = longer["opening"]
    if longer.get("closing"):
        shots[-1]["line"] = longer["closing"]
    if duration == 15:
        shots[1]["end"] = shots[2]["start"] = 10
        shots[2]["end"] = 15
    elif duration in (30, 45):
        segments = [s.strip() for s in re.split(r"[。！？；;，,\n]", copy["body"]) if s.strip()]
        facts = list(dict.fromkeys([*plan.get("coordination", {}).get("facts", []), *segments]))
        used = {shot["line"].strip("。！？") for shot in shots} | set(longer.values())
        extras = [f for f in facts if f not in used and len(f) > 2]
        needed = 2 if duration == 30 else 4
        if len(extras) < needed:
            raise ValueError(f"制作 {duration} 秒短片需要 {needed} 条不同的商品卖点或使用场景，请补充。")
        middle = [dict(camera=camera, line=fact, caption="", purpose="呈现商家提供的具体信息。")
                  for camera, fact in zip(("侧面观察","场景说明","局部展示","使用提示"), extras[:needed])]
        shots[2:2] = middle
        cuts = [0,3,10,18,25,30] if duration == 30 else [0,3,10,17,24,31,39,45]
        for shot, start, end in zip(shots, cuts, cuts[1:]):
            shot.update(start=start, end=end)
    reference = plan.get("videoReference")
    if reference and len(shots) == 3:
        shots[0]["purpose"] = "首镜交代商品所在的空间与方向。" + shots[0].get("purpose", "")
        shots[1]["purpose"] = "中镜呈现素材中可见的一处使用关系或细节。" + shots[1].get("purpose", "")
        shots[2]["purpose"] = "末镜收住运动，留下与行动句相关的可辨物件。" + shots[2].get("purpose", "")
    if reference and reference["cuts"]:
        # Keep titles readable. Move each inner cut to a nearby measured scene transition.
        scale = duration / reference["duration"]
        candidates = [round(t * scale) for t in reference["cuts"]]
        for index in range(len(shots)-1):
            end = shots[index]["end"]
            lower = max(shots[index]["start"] + 2, end - 2)
            upper = min(shots[index+1]["end"] - 2, end + 2, 3 if index == 0 else duration)
            nearby = [t for t in candidates if lower <= t <= upper]
            if nearby:
                shots[index]["end"] = shots[index+1]["start"] = min(nearby,key=lambda t: abs(t-end))
    if plan.get("productNarration"):
        # The reviewed copy stays authoritative even when preflight finds a more
        # precise product region and changes the visual description of shot two.
        request = "。".join((plan.get("original", ""), plan.get("facts", "")))
        styles = r"轻快|活泼|明亮|兴奋|温柔|温暖|亲切|克制|平静"
        direction = ""
        for clause in re.split(r"[，。；、,;\n]", request):
            if re.search(r"不要|不用|别用|不想|避免", clause):
                continue
            match = re.search(rf"(?:声音|口吻|口播|配音|语气|读得|说得|语调)(?:要|改成|更|再|稍微|可以|一点|\s)*({styles})"
                              rf"|({styles})(?:一点|一些)?的?(?:声音|口吻|口播|配音|语气|语调)", clause)
            if match:
                direction = match[1] or match[2]
        for shot, field in zip(shots, ("title", "detailLine", "cta")):
            shot["narration"] = copy.get(field, "").strip()
            evidence = shot.get("evidence") or {}
            if evidence.get("source") in ("完整原图", "原图取景") and shot["line"] == evidence.get("label"):
                shot["line"] = shot["narration"]
            if direction:
                shot["voiceStyle"] = "bright" if direction in ("轻快", "活泼", "明亮", "兴奋") else "warm"
        # Leave the merchant's own product name in view when the invitation
        # finishes. Offer conditions and signed lines always take precedence.
        product = (plan.get("profile", {}).get("product") or "").strip()
        if (plan.get("photoDetail") and not shots[-1]["caption"] and 1 < len(product) <= 18
                and public_evidence(product) == product and product not in closing
                and product != plan["profile"].get("name")):
            shots[-1]["caption"] = product
    from .montage import assign
    return assign(shots, plan.get("shotClips", []))


def long_form(plan, copy):
    """Opening hook and closing action for a 30 or 45 second film, distinct from the 15 second cut.

    Anything the merchant has not confirmed is dropped; the shared title and call to
    action remain when no text model is connected or the draft fails these checks.
    """
    if plan.get("output", {}).get("duration") not in (30, 45):
        return {}
    from . import model
    from .creative import RISK, unconfirmed_number

    if not model.route("text")["model"]:
        return {}
    known = " ".join(
        str(part)
        for part in (
            plan.get("original", ""),
            plan.get("facts", ""),
            plan["profile"].get("facts", ""),
            copy.get("offer"),
            copy.get("terms"),
        )
    )
    try:
        result, _ = model.ask(
            "你为同一条商品短片写更长版本的开场和结尾。只返回 JSON 对象，"
            "opening 是前三秒的开场钩子，closing 是结尾的行动引导。"
            "两者都要与已有标题和行动句不同，各不超过 18 个字，口语自然，"
            "不新增价格、优惠、数字、功效或承诺，不使用分号和换行。",
            {
                "标题": copy.get("title", ""),
                "正文": copy.get("body", ""),
                "行动句": copy.get("cta", ""),
                "商家已确认的信息": known,
            },
            max_tokens=200,
        )
    except (ValueError, OSError):
        return {}
    if not isinstance(result, dict):
        return {}
    kept = {}
    for key, current in (("opening", copy.get("title")), ("closing", copy.get("cta"))):
        value = result.get(key)
        if not isinstance(value, str):
            continue
        value = value.strip("“”「」 ")
        if (
            not 4 <= len(value) <= 18
            or value == (current or "").strip()
            or RISK.search(value)
            or unconfirmed_number(value, known)
            or any(mark in value for mark in "；;\n")
        ):
            continue
        kept[key] = value
    return kept
