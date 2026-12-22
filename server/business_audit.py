"""On-demand copy review. Highlight source spans, never certify or publish a draft."""

import re
import unicodedata
from decimal import Decimal
from itertools import groupby
from typing import NamedTuple

from .sales_evidence import REMOVAL, SOUND

SKILL = "business_compliance_audit"
LABEL = "发布前检查"
CHANNELS = ("通用", "朋友圈", "小红书", "抖音", "视频号", "线下海报")
LIMIT = 1200
NOTICE = "仅检查常见文字风险，不代表法律意见或平台审核结果。"

# Detect an explicit review request, never just a risky word inside a normal sales question.
_REQUEST = re.compile(
    r"发(?:布|圈)前(?:检查|体检|审核)|(?:检查|排查|查一下|查查|检测)(?:这[条段份张])?(?:文案|广告)?(?:的)?(?:风险词|禁用词)|(?:营销|文案|广告|广告法|违禁词|极限词|敏感词)(?:合规)?(?:检查|体检|自查|审核|检测)"
    r"|(?:检查|看[看下]|审一?下|查查|查一?下|排查|检测|审核|自查|帮我查|有没有|有无|是否有|有没)[^：:\n]{0,26}?"
    r"(?:违禁词|违规词|敏感词|极限词|绝对化用语|违规|合规|违反广告法|能不能发|能发吗)"
    r"|(?:文案|广告|海报|宣传语|这段话|这句话)[^：:\n，,。]{0,9}?(?:合规吗|违规吗|能发吗|可以发吗|能不能发|违反广告法吗)"
    r"|(?:帮我|请|麻烦)?(?:检查|审核|审一审|过一遍|查一查)(?:下|一下)?(?:这[个条段份张句])?(?:朋友圈|抖音|小红书|视频号)?(?:广告文案|宣传文案|活动文案|文案|宣传语|促销规则|广告词)"
)
_NEGATED = re.compile(r"(?:不必|不要|不用|无需|别|不需要|跳过)(?:再|做|做个|帮我)?$")
_CHANNEL = re.compile(r"朋友圈|微信群|小红书|抖音|视频号|线下海报|门店海报")


_TRAILING = re.compile(
    r"(?:[，,。！？!?\n]|[”」](?=帮我|请|能发|可以发))\s*"
    r"(?:帮我|请|麻烦)?(?:检查一下|看看|查查|查一下)?(?:这段文案|这条文案|这段话|这句|这样写)?"
    r"(?:有没有违禁词|有没有违规|违规吗|合规吗|能发吗|可以发吗|能不能发|违反广告法吗)[?？。!！]*$"
)


def requested(query):
    text = (query or "").strip()
    match = _REQUEST.search(text)
    if (
        not match
        and _TRAILING.search(text)
        and re.search(r"文案|广告|海报|宣传|违禁词|违规|合规|朋友圈|小红书|抖音|视频号", text)
    ):
        return True
    if not match or _NEGATED.search(text[: match.start()]):
        return False
    if (
        match.start()
        and re.search(r"(?:做|生成|写|设计).{0,10}(?:海报|文案|视频)", text[: match.start()])
        and not re.search(r"检查|查查|帮我审", match[0])
    ):
        return False
    return True


def parse(query):
    """Separate instructions from the copy. A colon in the submitted copy belongs to it."""
    query = query.strip()
    if query.startswith((LABEL + "：", LABEL + ":")):
        return query[len(LABEL) + 1 :].strip(), "通用"
    match = _REQUEST.search(query)
    if (tail := _TRAILING.search(query)) and (not match or match.end() > tail.start()):
        body = query[: tail.start()].strip()
        source = re.sub(r"^(?:朋友圈|抖音|小红书|视频号)?(?:文案|广告|宣传语|海报)[：:]", "", body)
        if not re.fullmatch(
            r"(?:帮我|请|麻烦)?(?:检查|看看|查一下)(?:一下)?(?:这[条段句])?(?:文案|广告|海报)?", source
        ):
            return source.strip(' 「」“”"'), _channel(query)
    if not match:
        return "", "通用"
    prefix, suffix = query[: match.start()], query[match.end() :]
    before = prefix.strip(" \n，,。：:？?！!、")
    # A pasted text followed by a request, e.g. “...”，帮我查一下违禁词。
    if (
        before
        and not suffix.strip(" \n，,。？?！!")
        and (re.search(r"[。！!，,」”]", prefix) or len(before) > 12)
    ):
        source = re.sub(r"[，,。 ]*(?:请|麻烦|帮我|帮忙|请帮我)$", "", before)
        if not re.fullmatch(r"(?:这[段份条句]?)?(?:文案|广告|海报|宣传语)?", source):
            return source.strip('「」“”"'), _channel(query)
    delimiter = re.search(r"[:：\n]", suffix)
    if (
        delimiter
        and len(suffix[: delimiter.start()]) < 28
        and (
            not suffix[: delimiter.start()].strip()
            or re.fullmatch(
                r"[\s，,。?？]*(?:(?:这[段条句份]|发到|发|一下|用在|准备发|平台|的|在|我要发|有没有|是否|合规|违规|违禁词|敏感词|文案|广告|宣传语|活动规则|朋友圈|微信群|小红书|抖音|视频号|线下海报|门店海报)[\s，,。?？]*)+",
                suffix[: delimiter.start()],
            )
        )
    ):
        head, raw = query[: match.end() + delimiter.start()], suffix[delimiter.end() :]
    else:
        head, raw = query[: match.end()], suffix.lstrip(" ，,。？?！!：:\n")
    return raw.strip(), _channel(head)


def _channel(instruction):
    match = _CHANNEL.search(instruction)
    if not match:
        return "通用"
    return {"微信群": "朋友圈", "门店海报": "线下海报"}.get(match[0], match[0])


class Rule(NamedTuple):
    pattern: str
    label: str
    advice: str
    removable: bool = False
    kind: str = "edit"


RULES = (
    Rule(
        SOUND,
        "隔音效果",
        "带门只能说明空间条件。核对对应房间的测试条件和记录，不能保证门外听不到。",
        kind="verify",
    ),
    Rule(
        REMOVAL,
        "下架时限",
        "出炉标签只能证明标注时间。核对同一批次的上架、下架记录和实际执行范围。",
        kind="verify",
    ),
    Rule(
        r"(?:全网|全城|全国|全市|全球|全平台|史上|年度|行业|市场|本地)(?:最便宜|最低价(?:格)?|最低折扣|最低|最优惠|底价)(?:的)?",
        "价格比较",
        "去掉无法证明的比价，只写实际售价。",
        removable=True,
    ),
    Rule(
        r"(?:全网|全城|全国|全市|全球|全平台|行业|世界|年度|本地)?(?:最好(?!在|先|是|用来|不要|别|提前|能|把|等|多|少)(?:喝|吃|看|用|穿|卖)?|最佳(?!食用|饮用|观赏|赏味|使用|拍摄|储存|冲泡)|最高级|最强|最棒|最优质|最划算|最先进|最专业|顶级|顶尖|首屈一指|独一无二|极致完美|天下第一)(?:的)?",
        "绝对化宣传",
        "去掉最高评价，保留商品名称、规格等具体卖点。",
        removable=True,
    ),
    Rule(
        r"(?:全国|全市|全网|全球|全城|行业|世界|本地)(?:唯一|首家|第一(?!步|次|天|批))|国家级|世界级|唯一指定|权威认证|官方指定",
        "资质或排名",
        "核对称号原文、授权及适用范围。无法核实就删除。",
        kind="verify",
    ),
    Rule(
        r"(?:销量|销售额|人气|口碑|好评|市占率|市场占有率|排名)(?:全网|全国|全城|行业|连续\d+年)?(?:第[一1]名?|冠军|领先|top1|no\.?1)|(?:好评率|满意度|复购率)(?:达|高达)?\d+(?:\.\d+)?%",
        "数据依据",
        "补充数据来源、统计时间和范围，不能证明就不写排名或比例。",
        kind="verify",
    ),
    Rule(
        r"(?:一次|彻底|永久|快速|有效|保证|百分百|100%)?(?:根治|治愈|包治(?:百病)?|治好|药到病除|消除病根|代替药物|不用去医院)|(?:治疗|预防)(?:糖尿病|高血压|癌症|失眠|疾病)|(?:消炎|抗癌|防癌|抗肿瘤)|降(?:血糖|血压|血脂)",
        "疾病与疗效",
        "删掉疾病防治或治愈表述，改讲成分、使用方式或服务内容。",
    ),
    Rule(
        r"(?:保证|承诺|确保|一定|必定|百分百|100%|绝对|肯定)(?:能|会)?(?:理赔|赔付|获赔|能赔|赔|收益|赚钱|回本|保本|有效|见效|安全|无副作用|成功|通过|过关|考上|录取|上岸|瘦身|减肥|退款|退换|包退)|(?:保本保息|包赔|包过|包录取|稳赚(?:不赔)?|[零0]风险|无任何风险|无副作用|立竿见影|永不反弹|一次见效|保过)",
        "结果承诺",
        "删掉保证结果的话。可改为“欢迎先了解服务内容和适用条件”。",
    ),
    Rule(
        r"(?:原价|划线价|市场价|专柜价|日常价):?[¥￥]?\d+(?:\.\d+)?元?",
        "比较价格",
        "核实比较价的来源和依据，不能核实就只展示实际售价。",
        kind="verify",
    ),
    Rule(
        r"(?:最后|仅剩|只剩|还剩)\d+(?:件|份|套|个|席|单|张|杯|盒|名)|最后一天|马上涨价|全场最低价",
        "库存或时限",
        "核实剩余数量、范围和截止时间，过期文案及时撤下。",
        kind="verify",
    ),
)

SHARE = Rule(
    r"(?:分享|转发|集赞|点赞|拉人|邀请好友|关注|评论)[^。！？；,，\n]{0,12}?(?:领(?:取)?|得|送|返|减|抽奖|才可|才能|换赠|有礼|立享)",
    "互动换奖励",
    "不要把转发、点赞或拉人作为领奖条件。改成自愿参与并核对活动规则。",
)
OFFSITE = Rule(
    r"(?:加我?|私信加|添加|搜我?|看主页|联系)(?:的)?(?:微信(?:号)?|微号|微(?!量|博|信|小|型)|v信|vx|v(?!ip)|薇信|威信|w信|wechat)|(?:扫[描一]?码|站外|私下|去淘宝|去拼多多|加群|私信).{0,8}?(?:下单|付款|支付|转账|购买|交易)|微信号[:：]?[\w-]+",
    "站外引导",
    "去掉外部联系方式或私下交易指引，改用当前平台允许的咨询和购买入口。",
)
DISCLOSURE = Rule(
    r"(?:亲测|种草|自用|测评|使用体验|体验分享|好物分享|探店)(?=.{0,32}?(?:下单|购买|购物车|链接|商品卡|橱窗))",
    "商业推广标识",
    "若属商业推广，请核对广告标识和平台报备要求。",
    kind="verify",
)


def _normalized(raw):
    # Map matches back to the exact original string, including emoji, whitespace and full-width text.
    chars, positions = [], []
    for i, char in enumerate(raw):
        for unit in unicodedata.normalize("NFKC", char).lower():
            if unit in "\u200b\u200c\u200d\ufeff" or (unit.isspace() and unit != "\n"):
                continue
            chars.append(unit)
            positions.append(i)
    return "".join(chars), positions


def _rules(channel):
    yield from RULES
    if channel != "线下海报":
        yield SHARE
        if channel in ("通用", "小红书", "抖音", "视频号"):
            yield OFFSITE
        yield DISCLOSURE


def _promotion(text):
    if not re.search(
        r"满减|满赠|满送|满额(?:送|减)|满\d+(?:元)?[减送赠返]|买.{1,5}送|立减|打[一二三四五六七八九\d.]+折|[一二三四五六七八九]折|\d+(?:\.\d+)?折|限时(?:优惠|特价|秒杀)|秒杀价|领券|赠品|送券|第二件半价|优惠券|活动价|免费(?:送|领|试|体验)|折扣价",
        text,
    ):
        return []
    gaps = []
    if not re.search(
        r"今[天日晚]|明[天日晚]|本周|周末|星期|周[一二三四五六日]|\d月\d|[0-9]{1,2}[-/]\d{1,2}|(?:截至|截止).{0,4}\d|长期有效|每天\d",
        text,
    ):
        gaps.append("起止时间")
    if not re.search(
        r"全场|全店|适用|仅限(?!今日|明日|今天|明天|周|\d)|指定|参与门店|限线[上下]|本店|全品|所有商品|仅[售对供]",
        text,
    ):
        gaps.append("适用商品或人群")
    if not re.search(
        r"每(?:人|单|桌|位|笔|个账号|天|户)|限(?:领|购|用|量|次)|不限(?:量|次)|不可叠加|不叠加|不与.+同享|可叠加|不设上限|售完即止",
        text,
    ):
        gaps.append("限购或叠加条件")
    issues = []
    if gaps:
        issues.append(
            {
                "kind": "verify",
                "label": "促销条件",
                "excerpt": "",
                "advice": "请核对并补充" + "、".join(gaps) + "。",
            }
        )
    if re.search(r"满减|满赠|满送|满额(?:送|减)", text) and not re.search(r"满\d+", text):
        issues.append(
            {
                "kind": "verify",
                "label": "优惠门槛",
                "excerpt": "",
                "advice": "写清达到多少金额或数量可以参加，以及具体减免或赠品。",
            }
        )
    return issues


def _price_check(text):
    # Only compare a single explicitly linked list price, discount and current price.
    for clause in re.split(r"[。；;！!\n]", text):
        values = [
            re.findall(rx, clause)
            for rx in (
                r"原价[:¥]*([0-9]+(?:\.[0-9]+)?)",
                r"(?<![\d.零一二三四五六七八九])([1-9](?:\.\d+)?|[一二三四五六七八九]{1,2})折",
                r"(?:现价|折后价|到手价|活动价)[:¥]*([0-9]+(?:\.[0-9]+)?)",
            )
        ]
        if any(len(v) != 1 or len(v[0]) > 10 for v in values) or re.search(
            r"再减|叠加|券后|满减|另享|另减|起价", clause
        ):
            continue
        numeral = values[1][0]
        if not numeral.isascii():
            values[1][0] = ".".join(str("一二三四五六七八九".index(n) + 1) for n in numeral)
        old, discount, current = (Decimal(v[0]) for v in values)
        expected = old * discount / 10
        if abs(expected - current) >= Decimal("0.01"):
            return {
                "kind": "verify",
                "label": "折扣数字",
                "excerpt": "",
                "advice": f"按原价 {old} 元打 {discount} 折约为 {expected:.2f} 元，与标价 {current} 元不同。请核对优惠是否叠加。",
            }


def _draft(raw, removals):
    # Only touch the matched claims and their dangling separators. Preserve other lines, numbers
    # and punctuation, even if a sentence happens to repeat punctuation for emphasis.
    if not removals:
        return ""
    result = raw
    for start, end in reversed(removals):
        before, after = result[:start], result[end:]
        if not before.rstrip() or before.rstrip()[-1] in "，,。！!；;、：:" or before.endswith("\n"):
            after = re.sub(r"^[ \t]*[，,。！!；;、：:][ \t]*", "", after)
        result = before + after
    return result.strip() if re.search(r"\w", result) else ""


def _spans(raw, marks):
    offset = 0
    for kind, group in groupby(marks):
        end = offset + sum(1 for _ in group)
        yield {"start": offset, "text": raw[offset:end], "kind": kind}
        offset = end


def review(raw, channel):
    if channel not in CHANNELS:
        raise ValueError("请选择发布平台。")
    if not isinstance(raw, str) or not raw.strip() or len(raw) > LIMIT:
        raise ValueError("请粘贴 1 到 1200 个字的文案。")
    text, positions = _normalized(raw)
    if not text.strip():
        raise ValueError("请粘贴要检查的文字。")
    hits = []
    for rule in _rules(channel):
        for m in re.finditer(rule.pattern, text):
            if re.search(
                r"(?:并非|不是|不做|不说|不可|不能|不敢|不要|无法|杜绝|拒绝|不|非|无须|不要求|不承诺|不保证|不能承诺|不能保证|无法保证|不作|不存在|不含|无需|不需要)$",
                text[max(0, m.start() - 6) : m.start()],
            ):
                continue
            if rule == DISCLOSURE and re.search(r"(?:^|[【#\[])广告(?:[】#\]]|[:：])", text):
                continue
            start, end = positions[m.start()], positions[m.end() - 1] + 1
            hits.append((start, end, rule))
    channel_tip = {
        "小红书": "可引导读者在笔记下提问。",
        "抖音": "有商品卡时，可引导查看商品卡。",
        "视频号": "有合适的微信小店商品时，可引导查看商品详情。",
    }
    marks = [""] * len(raw)
    issues = []
    removals = []
    seen = set()
    for start, end, rule in sorted(hits, key=lambda h: (h[0], -h[1])):
        # A broader verification cue must never mask a specific edit inside the same sentence.
        for i in range(start, end):
            if marks[i] != "edit":
                marks[i] = rule.kind
        if rule.removable and (not removals or start >= removals[-1][1]):
            removals.append((start, end))
        token = raw[start:end]
        if rule.label not in seen:
            advice = rule.advice
            if rule == OFFSITE:
                advice += channel_tip.get(channel, "")
            if rule == SHARE and channel == "朋友圈":
                advice += "尤其要检查带外链或小程序的分享活动。"
            issues.append({"kind": rule.kind, "label": rule.label, "excerpt": token, "advice": advice})
            seen.add(rule.label)
    if price := _price_check(text):
        issues.insert(0, price)
    issues.extend(_promotion(text))
    issues.sort(key=lambda item: item["kind"] != "edit")
    edits = sum(item["kind"] == "edit" for item in issues)
    headline = (
        "未发现常见风险"
        if not issues
        else " · ".join(
            filter(
                None,
                [
                    f"建议修改 {edits} 类" if edits else "",
                    f"请核对 {len(issues) - edits} 项" if len(issues) > edits else "",
                ],
            )
        )
    )
    return {
        "text": raw,
        "channel": channel,
        "spans": list(_spans(raw, marks)),
        "issues": issues,
        "draft": _draft(raw, removals),
        "edits": edits,
        "summary": headline,
    }


def state(raw, channel):
    return {
        "kind": "audit",
        "revision": 0,
        "channels": CHANNELS,
        "channel": channel,
        "channelIndex": CHANNELS.index(channel),
        "notice": NOTICE,
        "original": raw,
        "report": review(raw, channel) if raw else None,
    }
