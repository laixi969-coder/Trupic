"""Decisions before generation. Store only the quantities needed for the next turn."""
import re
from decimal import Decimal
from .industry_notes import brief_for
from .industries import find_industry

VIEW_TODOS = re.compile(r"(?:请|帮我)?(?:查看|打开|看看|看一下|看)?(?:我|我的)?(?:今天的?|今日|经营)待办[？?。]?|今天该先跟谁？帮我看经营待办")
_EXPLICIT = re.compile(r"提醒我|帮我记|记住|忘掉|发布前检查|做[张个条份]|生成|文案|怎么回|帮我回|怎么说|发给顾客|话术|发朋友圈|写一|改成|科普|对练|复盘|算账|算一下|帮我算")
_COUNT = r"(\d{1,6}(?:\.\d{1,2})?)(斤|公斤|千克|盒|个|袋|份|件|箱|杯|把|只|块|瓶|条|支|套|束|盘|包)"
_STOCK = re.compile(r"(?:剩下?|没卖完|还压着|剩了|积压)(?:了|有|下)?" + _COUNT)
_EXPECT = re.compile(r"(?:还能卖|估计卖|平时卖|大概卖|能走|能卖掉?|预计(?:卖|走)?|大概|差不多)?" + _COUNT + r"(?:左右|吧|多点|上下)?[了。？?！!]*$")
_LOST = re.compile(r"(?:试了?|看了?|问了?|听了?|咨询|询盘|询价|报价|进店|到店|体验|来的人|客户|顾客|访客|报名|流量|来问|来看的|新客).{0,26}(?:就走|就跑|没下文|不(?:下单|买|成交|签|预约|报名|点单|付钱|付费|转化|到场|到店)|成交[少低难]|转化.{0,3}[低差少]|没几[个人单]|很少.{0,4}买|没人买|没成交|留不住|没转化)|(?:转化率|成交率).{0,5}(?:低|差|降|下滑)|只问不买|光看不买")
_AMBIGUOUS = re.compile(r"(?:店里|生意|经营|客流|开店|业绩|门店|店铺).{0,12}(?:不行|犯难|咋整|怎么办|怎么弄|没起色|没思路|拿不准|没方向|没头绪)|(?:这个|这事|这生意|我这店|我现在)(?:到底|该|应该)?(?:咋办|怎么办|该怎么弄|怎么选)[呢啊？?。]*$")
_DISCOUNT = re.compile(r"(?:该不该|应不应该|要不要|能不能|适不适合|有必要|是不是该|要不要做).{0,7}(?:打折|降价|[一二三四五六七八九\d]折|让利)|(?:打折|降价|[一二三四五六七八九\d]折)(?:合适|有用|好吗|行吗)")
_TROUBLE = re.compile("为什么没人来|为啥没人来|没人来店|没人进店|没人来[？?。]*$|客流量?(?:少|低|下滑|下降|变少|差)|进店的人少")
_UNRELATED = re.compile(r"跟进|回访|投诉|退款|拒绝|差评|骗|别联系|不要联系|停止联系|退货|欠款|尾款|赊账|已读不回|定金|插单|加急|违约|涨价|改期|进货价|临时加项|催款|欠钱|要我降|续费|复诊|海报|视频|主图|回复|顾客说|客户问")


def decide(text, profile, previous=None):
    q = re.sub(r"\s+", "", text or "")
    if not q or len(q) > 320 or _EXPLICIT.search(q) or _UNRELATED.search(q):
        return None
    industry = profile.get("industry", "")
    role = profile.get("businessRole")
    code = (find_industry(industry) or {}).get("id")
    brief = brief_for(industry)
    last = (previous or {}).get("operating") or {}
    if last.get("industry") != industry:
        last = {}

    def decision(topic, title, answer, *, clarify=False, **facts):
        if role == "staff_sales" and topic in ("stock", "surplus", "shift", "conversion", "reach", "retention", "profit", "discount"):
            answer += "先核对当班能做的事，调价、改进货量或承诺优惠前请负责人确认。"
        return dict(mode="sales_coach", source="business_skill", title=title, query=text,
                    sayDirectly=answer, convertActions=[], clarification=clarify,
                    operating=dict(topic=topic, industry=industry, **facts),
                    businessAction=dict(kind="order_decision", internal=True, scripts=[]))

    discount = _DISCOUNT.search(q)
    follow = last.get("topic") == "discount" and len(q) <= 36
    if re.search("买过一次|复购", q) and not (discount or follow):
        return None
    stock = _STOCK.search(q)
    if stock and re.search(r"打烊|卖|库存|到货|进货|明天|清掉|咋办|处理|临期|降价|积压|出掉", q) and not re.search(r"名额|预约|工时|订单|排单", q):
        qty, unit = stock.groups()
        delivery = bool(re.search("到货|进货|送货|来货", q))
        action = "先问明天的到货能否减量或分批。" if delivery else "先留出已预订的量。"
        question = "平时从现在到打烊还能按原价卖多少" + unit + "？"
        if ambiguous := re.search(r"平时卖(\d+)(?=[，,。])", q):
            question = f"“卖{ambiguous[1]}”是单价还是销量？我需要的是打烊前预计还能按原价卖出的{unit}数。"
        first = decision("stock", "算清真正需要处理的余量",
                         f"{action}剩下的{qty}{unit}先分出可售部分，别把整批都打折。{question}",
                         clarify=True, qty=qty, unit=unit)
        forecast = re.search(r"(?:还能卖|预计卖|估计卖|能卖掉?)(?:出)?" + _COUNT + r"(?=[，,。？?！!]|$)", q[stock.end():])
        if not forecast:
            return first
        last = first["operating"]
        q = forecast[0]
    if last.get("topic") == "stock" and len(q) < 48 and not re.search("换个|另外|另一|还有一|进货|到货|补货|新货|成本|单价", q):
        unit = last["unit"]
        m = _EXPECT.search(q)
        if m and not re.search("剩|共计|一共|昨天|卖了|预订", q):
            if m[2] != unit:
                return decision("stock", "先对齐单位", f"上一笔余量按{unit}计，预计原价还能卖多少{unit}？",
                                clarify=True, qty=last["qty"], unit=unit)
            extra = Decimal(last["qty"]) - Decimal(m[1])
            amount = format(max(Decimal(0), extra), 'f')
            answer = (f"按剩余{last['qty']}{unit}、预计正常售出{m[1]}{unit}算，最多先处理多出的{amount}{unit}。"
                      "只算可售库存，先试当晚自提的小组合，卖到目标就停，明天恢复原价。"
                      if extra > 0 else "预计按原价就能卖完，先不打折。临近打烊再核对实际余量。")
            return decision("surplus", "只处理多出的部分", answer)
    if re.search("午市|中午|午餐|午间", q) and re.search("晚市|晚上|晚餐|晚间", q) and re.search("八折|打折|全店|折扣|降价|促销|优惠", q):
        lunch_full = re.search(r"(?:午市|中午|午餐|午间)[^，,。晚]{0,8}(?<!没)(?<!不)满", q)
        dinner_full = re.search(r"(?:晚市|晚上|晚餐|晚间)[^，,。午]{0,8}(?<!没)(?<!不)满", q)
        if bool(lunch_full) == bool(dinner_full):
            return decision("shift", "把两段生意分开算", "先别全店让利。午市和晚市分别还有多少空桌？", clarify=True)
        busy, slow = ("午市", "晚市") if lunch_full else ("晚市", "午市")
        return decision("shift", "先不做全店折扣",
                        f"不建议全店打折。{busy}已满，让利会直接减少原价桌的收入。只在{slow}试一款明码标价的套餐，先问没进店的人卡在等位时间、份量还是总价。和上周同一天比新增桌数与扣掉食材、赠品后的收益。")
    if (discount or follow or _TROUBLE.search(q)) and not re.search("下雨|雨天|天气|空档|补位|候补|团购核销|退款|差评|顾客问|顾客要|老客要|对方|客户要|顾客想|能便宜|进货|供货|订单|接单|单子|打几折|盘点", q):
        option = "想按原意做，直接说“做一张折扣海报”，带上折扣和适用时段。" if discount or follow else ""
        ring = None
        if re.search("不赚钱|没钱赚|毛利|利润|亏本|越卖越亏|赚得少|赚不到|^4$", q):
            ring = ("profit", "先守住每单利润", "先拿一笔常卖的单，按折后实收减进货、包装和平台费用。单笔剩得更少，就只在有余量的时段小范围试，比较同一时段总共多留了多少钱。")
        elif re.search("老客|回头|复购|买过一次|只来一次|来过一次|^3$", q):
            ring = ("retention", "先看复购", "给一位同意回访的老客发个使用提醒，问问上次哪点不合适。先解决不满意的地方，再看到了正常购买周期有多少人回来。")
        elif _LOST.search(q) or re.search("不买|成交少|不成交|问了就走|不下单|^2$", q):
            test = brief.experiment if brief else "把价格和包含的项目放在一起，让客人自己对照"
            ring = ("conversion", "先看成交", f"有人问却没买，还不能认定是嫌贵。{test}。先不改价，看相同时段每十个来问的人里有几位下单。")
        elif _TROUBLE.search(q) or re.search("客流|进店少|没人问|没人来|人少|^1$", q):
            if last.get("topic") != "diagnose":
                trial = f"把「{brief.invitation}」和实物放在门口" if brief else "门口只摆一件实物和它的明码标价"
                if role == "solo_advisor":
                    trial = "只换一张作品封面，标清可约档期"
                elif "火锅" in industry + (profile.get("product") or ""):
                    trial = "在门口放一张本店实拍的菜量图，旁边写清几个人吃、加上锅底一共多少钱"
                ring = ("reach", "先看客流", f"先找人停在哪一步。{trial}，暂时保持原价。对比上周同一时段，分别记停下来看、主动问和进店的人数。看到的人少，改价也很难被看到。")
        if ring:
            topic, title, advice = ring
            return decision(topic, title, advice + option)
        if discount:
            return decision("discount", "先弄清降价要解决什么",
                            "最近最困扰你的是客流少、问了不买、老客不回头，还是卖了不赚钱？先拿上周同一时段比一比，免得把原本就能成交的单也让了利。" + option, clarify=True)
    answer = q.rstrip("。！？!?.") if last.get("topic") == "diagnose" else ""
    if re.fullmatch("来问的人变少了?|进店少|进店人少|没人进店|没人来|没人问|客流少|第一[个项]?|1", answer):
        if brief:
            if role == "solo_advisor":
                return decision("reach", "先看作品有没有带来询问",
                                f"从“{brief.choice}”切入，选一份获准展示的作品，讲清委托范围和可约档期。先只换首图，比较同样时段收到的有效询问。")
            return decision("reach", "先看顾客有没有停下来", f"先用「{brief.invitation}」试一版门头或封面，放上真实商品或服务细节。选同样的时段看有多少人停留、又有多少人主动问，不要同时改价。")
    if brief and (_LOST.search(q) or re.fullmatch("问了却没下单|第二[个项]?|2|成交少|不买|不下单", answer)):
        measure = "同一时段先只改这一处，比较改变前后实际完成的人数。"
        if role == "solo_advisor":
            measure = "分开记问过报价、确认范围、敲定档期的人数，再决定要不要改报价。"
        elif code == "tea":
            measure = "如果客人反复问价格或找不到对应茶名，再把壶价和茶名挪到茶单第一屏。"
        return decision("conversion", "先找出客人停在哪一步", brief.experiment + "。" + measure)
    if brief and last.get("topic") in ("conversion", "reach") and re.fullmatch(r"(?:那|具体|然后|怎么|我该|再|呢|啊|做|试|落地|执行|下一步|细说|咋|办|[，。？?])+", q):
        return decision("measure", "做一次小范围对照", f"用“{brief.choice}”听一听真实顾虑。记录有多少人问、多少人继续、多少人最终确认。保留原来的价格，按可比时段看变化。")
    if _AMBIGUOUS.search(q):
        return decision("diagnose", "先找出变化最大的地方", "最近更明显的是来问的人变少，还是问了却没下单？先选一项，我再按你这行往下拆。", clarify=True)
    return None
