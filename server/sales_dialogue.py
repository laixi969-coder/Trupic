"""Turn a sales topic into a customer line and a grounded reply, kept together."""

import re

from .industries import find_industry

_RESIDUE = re.compile(r"农残|农药残留|残留农药")
_SPRAYING = re.compile(r"(?:打|喷|用)(?:没打|没喷|没用|过|了|没|不打|不喷|不用)?(?:农)?药")
_PRODUCE = re.compile(r"菜|水果|果子|苹果|草莓|葡萄|茶叶|这茶|普洱|生鲜|农产品|果蔬")


def is_shopper_question(text):
    """Recognize pasted customer speech without diverting requests for an explainer."""
    if re.search(r"科普|什么是|是什么|怎么洗|怎么去除|如何去除", text):
        return False
    if _RESIDUE.search(text):
        return bool(re.search(r"担心|应对|怕|这批|这菜|有没|会不会|超标吗|有(?:农残|农药残留|残留农药)吗", text))
    return bool(_SPRAYING.search(text) and _PRODUCE.search(text) and re.search(r"吗|没|是不是|有没有", text))


def _dialogue(question, reply, why, caution, *branches):
    return dict(
        title=question, sayDirectly=reply, whyExplain=why, caution=caution,
        nextReplies=[dict(label=label, text=text) for label, text in branches],
    )


def residue_question(text, industry):
    """A question about spraying is not evidence about a batch or its test results."""
    if not (_RESIDUE.search(text) or (_SPRAYING.search(text) and _PRODUCE.search(text + industry))):
        return None
    goods = "这批货"
    for context in (text, industry):
        if re.search(r"水果|果子|苹果|草莓|葡萄", context):
            goods = "这批水果"
            break
        if re.search(r"茶叶|普洱|这茶", context):
            goods = "这批茶"
            break
        if "菜" in context or fresh_food(context):
            goods = "这批菜"
            break
    subject = "这菜" if goods == "这批菜" else goods
    card = _dialogue(
        f"{subject}打过药吗？我有点担心农药残留。",
        f"{goods}用没用过农药，我得跟供货商核实。您担心农残，我先帮您查查有没有对应的检测记录。",
        "用药情况和农残检测是两件事。先核对品名、批次和检测项目，再给顾客看对应的结果。",
        "没有核实前，不承诺没打药、零农残或检测合格。别拿别的批次作证明。",
        ("有报告吗？", "我先核对一下品名和批次，能对上这批的报告，我拿给您看。"),
        ("查不到呢？", "查不到对应的记录，我就没法确认这批的农残情况。您可以等我核实清楚再决定。"),
    )
    card["followUp"] = "您问的是眼前这批，还是之前买回去的那批？"
    return card


def fresh_food(industry):
    return (find_industry(industry) or {}).get("id") == "fresh_food"


def customer_line(payload):
    line = payload.get("customerLine")
    if not isinstance(line, str) or not line.strip():
        quoted = re.search(r"[“「‘\"]([^”」’\"\n]{2,64})[”」’\"]", str(payload.get("scenario") or ""))
        line = quoted[1] if quoted else ""
    line = line.strip()
    if len(line) > 64 or re.search(r"^(?:应对|如何|处理|话术|顾客|客户|店员)|怎么回[？?]?$", line):
        return ""
    return line


def from_asset(asset):
    """Seed and generated assets describe a situation. Their sales claims are unverified."""
    payload = asset["payload"]
    text = " ".join(s for s in (asset["title"], payload.get("customerLine"), payload.get("scenario"))
                    if isinstance(s, str))
    if card := residue_question(text, asset["industry"]):
        return card
    if asset["id"] == "seed-tea-script-price":
        return _dialogue(
            "网上同款便宜一半，你家贵在哪？",
            "方便发个链接吗？咱们先对对年份、产地和每饼克重，看看是不是同一款茶。",
            "先对齐年份、产地、克重和到手价，再谈差价。",
            "没看到对方的商品信息前，别断定两饼茶一样，也别贬低同行。",
            ("发来链接", "我先对一下每饼的克重和到手价。您是日常自己喝，还是准备送人？"),
            ("还是觉得贵", "您想控制在多少钱一饼？我按这个范围帮您找找。"),
        )
    if asset["id"] == "seed-hotpot-script-portion":
        return _dialogue(
            "怕点多了浪费，又怕不够吃，怎么点合适？",
            "您几位吃？我先按人数给您看看每份的量，先点想吃的，不够再加。",
            "先确认人数和食量，按菜单实际分量给建议。", "别承诺一定够吃或上菜时间。",
            ("两个人吃", "咱先看两个人都想吃的菜，分量大的先点一份，您看行吗？"),
            ("能点半份吗？", "我帮您看看哪几道可以点半份。"),
        )
    if asset["id"] == "seed-wellness-script-cure":
        return _dialogue(
            "按一次就能好吗？", "一次能缓解多少，我不能打包票。您是哪里不舒服，持续多久了？",
            "先了解顾客的情况，说明服务边界。", "不承诺疗效，不替顾客作诊断。",
            ("能保证吗？", "这个我不能保证。我可以先把服务内容和注意事项讲清楚。"),
            ("我再想想", "好的，您先了解清楚再决定。"),
        )
    if asset["id"] == "seed-ins-script-young":
        return _dialogue(
            "我还年轻，保险以后再看行吗？", "当然可以，不用急着定。您愿意的话，咱们先看看您已经有哪些保障。",
            "先核对已有保障，尊重客户的时间安排。", "以实际合同为准，不承诺收益或理赔。",
            ("我有社保了", "那咱们先看看已有保障的范围，您再决定要不要继续了解。"),
            ("暂时不需要", "好的，您有需要时再联系我就行。"),
        )
    line = customer_line(payload)
    if re.search(r"再考虑|再看看|商量|再想想|犹豫.*套餐", text):
        return _dialogue(
            line or "我想再考虑一下。", "好，您慢慢看。要不要我把刚才聊的要点发给您，方便回去比较？",
            "让顾客决定要不要继续聊。", "对方不需要就停止跟进。",
            ("发我看看", "好，我把费用和包含的内容分开列给您。"),
            ("不用了", "好的，那我就不打扰您了。"),
        )
    if re.search(r"比价|贵了|贵两|太贵|更便宜|价格高|低价|嫌.{0,5}贵", text):
        if re.search(r"排骨|肉串|生鲜|蔬菜", text + asset["industry"]):
            compare = "咱们先看看每份有多重，按一样的分量算算差多少。"
        elif "旅行" in asset["industry"]:
            compare = "咱们把行程、住宿和需要另外付费的项目对一下，看看总价差多少。"
        else:
            compare = "咱们把规格、包含的内容和到手价对一下，看看差在哪儿。"
        return _dialogue(
            line or "别家卖得更便宜，你们怎么贵一些？", compare,
            "按同一口径比较价格，再解释能核实的差别。", "不猜测别家的质量，不承诺降价。",
            ("确实是同款", "那就直接比到手价。我先把我们这边的价格核对清楚。"),
            ("能便宜点吗？", "我先看看这款现在有没有能用的优惠。"),
        )
    return None
