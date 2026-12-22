"""Evidence used in customer-facing replies. Never turn a comparison into our offer."""

import re
from decimal import Decimal
from typing import NamedTuple

from .campaign import UNSUPPORTED, public_evidence, public_facts

_PRIVATE = re.compile(
    r"保密|内部|不能对外|不可外传|别发给|不许公开|仅限店内|不要发|不外传|不透露|未授权|别告诉|不要透露|不能透露"
)
_PENDING = re.compile(
    r"上次|之前|原来|曾经|计划|拟定|预计|预算|暂定|希望|假如|还没|不确定|未定|没写|没核实|未注明|不包|未核对|待核|店员说|听说|以前|原价|暂时|不再|满\d|会员|限时|仅限|另议|对方|同行|网上|别[店人]|顾客|客户|客人|[?？]|吗$"
)
_SHOP = re.compile(r"^(?:我们店?|我店|本店|店里|我家|本公司|我司|咱店|门店)")
_AMOUNT = re.compile(r"(?<![\d.])(\d{1,10}(?:\.\d{1,4})?)\s*(万元|元|块|折|%|％|天|个月|年)")
_RATE = re.compile(r"每(?:平方米|平米|公斤|小时|分钟|[斤车人件次份个套箱晚位米天张盒杯台])")
_LIMIT = re.compile(r"仅含|只含|不含|不包括|限于|起步|另收|起价|起售|起订|另计|另算|元起|按量|加收|仅对|仅供")


def publishable(part):
    return bool(
        part
        and public_evidence(part) == part.strip()
        and not (_PRIVATE.search(part) or UNSUPPORTED.search(part) or _PENDING.search(part))
    )


def merchant_facts(query, profile, recalled):
    """Keep the speaker, negative context and scope local to each statement."""
    sources = [(query, True), ((profile or {}).get("facts", ""), False)]
    sources += [(r.get("value"), False) for r in recalled or [] if r.get("kind") == "fact"]
    for source, require_shop in sources:
        if not isinstance(source, str):
            continue
        for sentence in re.split(r"[。；;！？!?\n]", source):
            if re.search("转述|听说|据说|别家说|对方说|问过|顾客说|客户说", sentence) and not _SHOP.match(
                sentence.strip()
            ):
                continue
            if (
                _PRIVATE.search(sentence)
                or public_facts(sentence) != sentence
                or _LIMIT.search(sentence)
                or re.search(r"首\d|超出|超过|达到|起订|阶梯|满\d|不足\d|限购|折后|\d+件起", sentence)
                or re.search(
                    r"暂不|仅限|如果|会员|限时|满\d|没确认|未确认|没核实|未核实|待核实|待确认|不确定|仅供|假设",
                    sentence,
                )
            ):
                continue
            for part in re.split(r"[，,]", sentence):
                part = part.strip()
                if require_shop and not _SHOP.match(part):
                    continue
                if publishable(part):
                    yield _SHOP.sub("", part)


class Price(NamedTuple):
    item: str
    rate: str
    value: Decimal
    unit: str


def price(clause, match):
    before = _SHOP.sub("", clause[: match.start()].strip())
    rate = _RATE.search(before)
    suffix = re.match(
        r"[/／](平方米|平米|公斤|小时|分钟|[斤车人件次份个套箱晚位米天张盒杯台])", clause[match.end() :]
    )
    item = re.sub(r"(?:的|费用|价格|售价|报价|单价|为|是|卖|收|[：:\s])+$", "", _RATE.sub("", before))
    return Price(
        item,
        "每" + suffix[1] if suffix else rate[0] if rate else "",
        Decimal(match[1]),
        "元" if match[2] == "块" else match[2],
    )


def difference(text):
    if public_facts(text) != text or _PRIVATE.search(text) or re.search("预算|未确认|不确定|假设|如果", text):
        return None
    if not re.search("对方|别家|网上|对比|相似款|两款", text):
        return None
    amounts = [price(p, m) for p in re.split(r"[，,。；;]", text) for m in _AMOUNT.finditer(p)]
    if len(amounts) == 2:
        a, b = amounts
        if a.unit == b.unit and a.unit in ("元", "万元") and a.rate == b.rate:
            return abs(a.value - b.value), a.unit


def supported_amount(clause, match, facts, query):
    claim = price(clause, match)
    if re.search(r"(?:相差|差了?|差价为?|差额为?)$", claim.item):
        return (claim.value, claim.unit) == difference(query)
    if not claim.item or re.search("已过期|已取消|未确认|不确定|没核实|已改价", query):
        return False
    candidates = {price(fact, m) for fact in facts for m in _AMOUNT.finditer(fact)}
    return {p for p in candidates if p.item == claim.item and p.rate == claim.rate} == {claim}


_SALES_PROMISE = re.compile(
    r"全包|包(?:送货|配送|安装|邮|退换|退|换|修|售后)|"
    r"免费(?:送货|配送|安装|退换|退货|维修|保修|试用)|"
    r"(?:终身|永久|\d+年|\d+个月)(?:保修|质保|包换)|"
    r"(?:保证|承诺)(?:退款|退货|换货|理赔|有效|治愈)|"
    r"(?:咱店|咱们|我们|本店|店里|我家)(?:[^。！？!?，,]{0,8})(?:提供|包含|负责|支持|赠送)(?:送货|配送|安装|退货|换货|保修|维修)|"
    r"(?:网上|别家|同行|其他商家)(?:[^。！？!?，,]{0,8})(?:都|很多|大多|通常)(?:[^。！？!?，,]{0,8})(?:不含|不包|没有|不提供)|"
    r"随时(?:退货|退款|换货)|(?:本店|店里|我们|咱们)(?:[^。！？!?，,]{0,8})(?:有现货|现货充足)"
)
SOUND = r"隔音(?:很|特别|非常)?(?:好|不错|一般)|(?:完全|绝对|肯定)(?:听不到|听不见|没声音)"
REMOVAL = r"[一二两三四五六七八九十\d]+(?:小时|分钟)(?:内|就|后)?下架"
EXPERIENCE = SOUND + "|" + REMOVAL
_CLAIM = re.compile(
    EXPERIENCE + r"|(?:免费|免收|包)(?:清运|运费|体验|上门)|(?:不再|无需|不用)(?:另|额外)?收费|"
    r"(?:清运|安装|配送|上门|拆除)(?:费)?(?:也|已|是)?(?:包含在内|免费|算在内|另收|另外收)|"
    r"(?:含|包括|包含)(?:清运|安装|配送|上门|拆除)|"
    r"(?:仅剩|只剩|还剩|最后)[一二两三四五六七八九十\d]+[份个套张席件名]|限量|优先名额|截止明晚|"
    r"(?:我们|本店|店里)(?:也|还)?(?:可以|能)(?:免费|为您|帮您)?(?:加点|加上|增加|赠送|提供|定制|送到|用一些)|"
    r"不(?:会)?(?:掉渣|粘手|掉满身)|私密性良好|更安静|通过实测|我(?:常去|经常买|亲测|用过|买过)|全网第一|好评率|复购率高达|销量第一|肯定有效"
)


def ground(text, query, profile, recalled):
    if not isinstance(text, str):
        return ""
    facts = tuple(merchant_facts(query or "", profile, recalled))
    kept = []
    for sentence in re.split(r"(?<=[。！？!?；;])", text):
        if not sentence.strip() or public_facts(sentence) != sentence or _PRIVATE.search(sentence):
            continue
        if any(
            not any(_SHOP.sub("", m[0]) in fact for fact in facts)
            for pattern in (_SALES_PROMISE, _CLAIM)
            for m in pattern.finditer(sentence)
        ):
            continue
        if all(
            supported_amount(part, m, facts, query or "")
            for part in re.split(r"[，,]", sentence)
            for m in _AMOUNT.finditer(part)
        ):
            kept.append(sentence)
    return "".join(kept).strip()


# Prices here describe an inclusive base allowance and a marginal rate, never a
# volume discount. Only a complete merchant statement can establish the formula.
_TIER = re.compile(
    r"(?P<item>[\u4e00-\u9fffA-Za-z]{1,18}?)首(?P<base>[1-9]\d{0,5})(?P<unit>小时|公里|平方米|车|件|箱|人|次)"
    r"(?:共|合计)(?P<fee>\d{1,7}(?:\.\d{1,2})?)元[，,](?:超出|超过)(?:部分)?每(?P=unit)"
    r"(?P<extra>\d{1,7}(?:\.\d{1,2})?)元"
)


def tiered_quote(query):
    """Return a calculation or an explicit clarification, never apply one tier to all units."""
    if not re.search(r"首\d+.{1,10}元", query) or not re.search("超出|超过", query):
        return
    if not re.search("多少钱|怎么算|怎么收费|怎么计价|报价跟进", query):
        return
    unclear = "先核对本店的起步费用、包含数量、超出部分的单价和另收费项目，再按实际用量算。"
    lines = [s.strip() for s in re.split(r"[。；;！？!?\n]", query) if s.strip()]
    lines = [re.sub(r"^报价跟进[，,：:]\s*", "", line) for line in lines]
    offers = [_SHOP.sub("", line) for line in lines if _SHOP.match(line)]
    if len(offers) != 1 or len(lines) != 2 or not publishable(offers[0]):
        return unclear
    tier = _TIER.fullmatch(offers[0])
    if not tier:
        return unclear
    item, unit = tier["item"], tier["unit"]
    question = re.compile(
        r"(?:顾客|客户|客人)问[：:\s]*"
        + re.escape(item)
        + rf"(?:(\d{{1,6}}){unit})?(?:多少钱|怎么算|怎么收费|怎么计价)"
    )
    ask = next((m for line in lines if (m := question.fullmatch(line))), None)
    if not ask:
        return unclear
    rate = offers[0]
    if not ask[1] or not int(ask[1]):
        return f"{rate}。您这次预计需要多少{unit}？"
    quantity, base = int(ask[1]), int(tier["base"])
    if quantity < base:
        return f"{rate}。不足{base}{unit}怎么计费还需确认，先不估总价。"
    extra = quantity - base
    amount = Decimal(tier["fee"]) + extra * Decimal(tier["extra"])
    total = format(amount, ".2f").rstrip("0").rstrip(".")
    return f"{rate}。按{quantity}{unit}算，超出{extra}{unit}，这项合计{total}元。"


def quoted_rate(query):
    """Only repeat a complete, explicitly priced line for the service being asked about."""
    question = re.search(
        r"(?:顾客|客户|客人)问[：:\s]*([^，,。？?]{1,22}?)(?:多少钱|怎么收费|怎么计价)", query
    )
    if (
        not question
        or _PRIVATE.search(query)
        or public_facts(query) != query
        or re.search("仅限|没确认|未确认|过期|待核实|另计|另收|起价|会员|不含|起步|限时|拟定|计划", query)
    ):
        return
    item = question[1]
    lines = re.split(r"[。；;！？!?\n]", query)
    matches = []
    for line in lines:
        line = _SHOP.sub("", line.strip()) if _SHOP.match(line.strip()) else ""
        if not line.startswith(item) or not publishable(line):
            continue
        if re.fullmatch(
            re.escape(item)
            + r"(?:费|基础套餐|套餐|服务)?(?:价格|售价|报价|为|是|按)?"
            + _RATE.pattern
            + r"\d{1,7}(?:\.\d{1,2})?元(?:[，,](?:仅含|只含)[\u4e00-\u9fa5]{1,18})?",
            line,
        ):
            matches.append(line)
    if len(matches) == 1 and len(_AMOUNT.findall(query)) == 1:
        return matches[0]


def missing_charge(text):
    for item in ("清运", "安装", "拆除", "配送", "运输", "上门", "测量"):
        if re.search(
            rf"(?:没写|没列|未写|未列|未注明|未明确)(?:是否包含|明)?{item}|{item}(?:费用?|价格)?(?:没写|未写|未注明|没列)",
            text,
        ):
            return f"这份报价里，{item}费用没写明，现在还不能确定是否另收。先核对是否包含、怎么算、由谁承担，您再决定。"
