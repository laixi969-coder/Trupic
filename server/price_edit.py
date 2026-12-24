"""Edit selling prices without rewriting the economics of other incentives."""

import re
from decimal import Decimal

from .merchant_offer import AMOUNT

_PROTECTED_BEFORE = re.compile(
    r"(?:满|减|省|返|抵|减免|抵扣|补贴|立享|优惠|运费|邮费|配送费|包装费|服务费|订金|定金|押金|"
    r"门槛|起送|原价|划线价|成本价?|进货价|进价|供货价|采购价|内部价|底价|利润|毛利|预算|优惠券|代金券|抵用券|券面额)"
    r"(?:为|是|达|每单|每份|人民币)?[：:\s]*$"
)
_PROTECTED_AFTER = re.compile(r"\s*(?:立?减|返|起送|包邮|免运费|优惠券|代金券|抵用券|券|运费|配送费|押金|订金|定金)")


def check_price_scope(text: str, old: str):
    """Two separately named products at the same selling price need a specific target."""
    from .campaign import COPY_QUOTE
    names = set()
    for part in re.split(r"[，,。；;、\n]", COPY_QUOTE.sub("", text or "")):
        for m in AMOUNT.finditer(part):
            if Decimal(m[1] or m[2]) != Decimal(old) or _protected(part, m):
                continue
            label = re.sub(r"(?:活动价|售价|到店价|价格|现价|为|是|[：:\s])+$", "", part[:m.start()])
            if label and len(label) <= 16:
                names.add(label)
    if len(names) > 1:
        raise ValueError("多个商品或时段使用相同售价，请分别说明要修改的商品和价格。")


def _protected(text, match):
    return _PROTECTED_BEFORE.search(text[:match.start()]) or _PROTECTED_AFTER.match(text, match.end())


def replace_price(text: str, old: str, new: str) -> str:
    target = Decimal(old) if old else None

    def update(match):
        value = match[1] or match[2]
        if target is not None and Decimal(value) != target:
            return match[0]
        if _protected(text, match):
            return match[0]
        return match[0].replace(value, new, 1)

    return AMOUNT.sub(update, text)
