"""Small, reproducible calculations from labelled merchant inputs. No industry defaults."""

import re
from decimal import ROUND_HALF_UP, Decimal


def fmt(value):
    return (
        format(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f").rstrip("0").rstrip(".")
    )


def records(text):
    return [part.strip() for part in re.split(r"[;；\n]+", text) if part.strip()]


def number(text, labels, *, money=False, hours=False, units=None):
    """Return None for absent, ambiguous, negative, approximate or unsupported amounts."""
    values = set()
    for match in re.finditer(
        rf"(?<![未没不非])(?:{labels})(?:人数|数量|金额)?\s*(?:为|是|了|共|有)?[：:=\s]*(￥|¥)?\s*"
        r"(\d{1,3}(?:[,，]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(小时|分钟|个人|人|位|件|件套|份|张|单|次|场|笔|元|块|个|桌)?",
        text,
    ):
        currency, raw, unit = match.groups()
        raw = raw.replace(",", "").replace("，", "")
        if len(raw) > 12 or re.match(
            r"[%％万千百多余至~～\-]|到\d|左右|以上|以下|[,，.]\d", text[match.end() :]
        ):
            return None
        if money and unit not in (None, "元", "块"):
            return None
        if hours and unit not in ("小时", "分钟"):
            return None
        if not money and (currency or unit in ("元", "块")):
            return None
        if (
            not money
            and not hours
            and ("." in raw or unit in ("分钟", "小时") or units and unit and unit not in units)
        ):
            return None
        if money and "." in raw and len(raw.split(".")[1]) > 2:
            return None
        value = Decimal(raw) * (60 if unit == "小时" else 1)
        values.add(value)
    return values.pop() if len(values) == 1 else None


class Report:
    def __init__(self, text):
        self.text = text
        self.metrics = []
        self.checks = []
        self.stop = False

    def add(self, label, value, unit=""):
        self.metrics.append(
            {"label": label, "value": (value if isinstance(value, str) else fmt(value)) + unit}
        )

    def ask(self, note):
        self.checks.append(note)

    def count(self, labels, units=None):
        return number(self.text, labels, units=units)

    def cost(self, labels):
        return number(self.text, labels, money=True)

    def ratio(self, label, top, base):
        if None in (top, base):
            return
        if top > base:
            self.ask(f"{label}的分子大于分母，请核实是否同一批、同一单位。")
        elif not base:
            self.ask(f"{label}分母为零，暂不计算。")
        else:
            self.add(label, top * 100 / base, "%")

    def weekly_goal(self):
        if re.search(r"(?:目标|完成|还差)[：:\s]*(?:[￥¥]|\d[\d,.，]*\s*[万元块])", self.text):
            self.ask("金额目标不能直接换算为面谈次数，请补本周目标次数与已完成次数。")
            return
        goal, done, gap = self.count("目标"), self.count("已完成|已做|完成"), self.count("还差|剩余目标")
        total = number(self.text, "总时长|可用|还有|剩余时间|剩余", hours=True)
        duration = number(self.text, "每次|每场|每人|每单|一次", hours=True)
        booked, waiting = self.count("已约|已预约"), self.count("待确认")
        if goal is not None and done is not None:
            left = max(0, goal - done)
            if gap is not None and gap != left:
                self.ask("目标与完成量算出的缺口不一致，请核对。")
                return
            gap = left
        if gap is not None:
            self.add("目标还差", gap, "次")
            if not gap:
                self.stop = True
                self.ask("已达目标。履行已有约定即可。")
        if total is None or not duration:
            self.ask("请补剩余总时长和每次完整用时，写明小时或分钟。")
            return
        cap = total // duration
        self.add("剩余容量", cap, "次")
        if gap is not None:
            self.add("时间不足的缺口", max(0, gap - cap), "次")
        if booked is None:
            self.ask("请确认已约次数，没预约也请填 0。")
            return
        if booked > cap:
            self.ask("已约超过可用时长，先协调时间，不再加约。")
            self.stop = True
            return
        free = cap - booked
        self.add("未占用", free, "次")
        if gap is not None:
            slots = min(free, max(0, gap - booked))
            if waiting is not None:
                self.add("可先确认", min(slots, waiting), "次")
            if not slots:
                self.stop = True
                self.ask("先保留已约，暂不追加。")

    def people(self, labels):
        return self.count(labels, ("人", "个人", "位"))

    def storefront(self):
        visitors = self.people("路过|经过")
        entered = self.people("进店|入店")
        self.ratio("进店率", entered, visitors)
        self.ratio("驻足率", self.people("停留|驻足"), visitors)

    def deal_page(self):
        self.ratio(
            "访客下单率",
            self.people(r"下单人数|下单(?=\s*\d+\s*人)"),
            self.people("页面访客|访客数|访客|详情页访客"),
        )

    def appointment(self):
        self.ratio("预约率", self.people("已预约|(?<!期)预约"), self.people("有效咨询"))
        self.ratio("到店率", self.people("实际到店|到店"), self.people("已到约定日|到期预约"))

    def activation(self):
        self.ratio("同批首用率", self.people("首次使用|已首用|首用"), self.people("观察期已满|已满观察期"))

    def campaign_choice(self):
        budget, cost = self.cost("预算上限|预算"), self.cost("每份成本|单份成本|每人费用|单份|每份")
        cap, limit = self.count("可接待|可接|容量"), self.count("限量|限额")
        if None in (budget, cost, cap, limit):
            self.ask("补齐预算、每份成本、限量和可接人数后再定名额。")
            if 0 in (cap, limit):
                self.stop = True
            return
        self.add("原限量最高支出", limit * cost, "元")
        max_count = min(cap, limit, budget // cost if cost else limit)
        self.add("执行上限", max_count, "份")
        self.add("按上限支出", max_count * cost, "元")
        if limit * cost > budget or limit > cap:
            self.ask("原限量超出预算或接待能力，先调低名额。")
        self.stop = not max_count

    def pilot(self):
        capacity, orders, extra = (
            self.count("可生产|产能|最多可做"),
            self.count("确认预订|已预订|已确认订单|已确认"),
            self.count("容许剩余|可接受损耗|可剩"),
        )
        if capacity is not None and orders is not None and orders >= capacity:
            self.ask("确认需求已达到或超过产能，先协调交付，暂停收单。")
            self.stop = True
        elif None not in (capacity, orders, extra):
            self.add("本批最多可试做", min(capacity, orders + extra), "件")
        made, sold = self.count("实做|实际生产|已做"), self.count("实售|实际售出|售出")
        if None not in (made, sold):
            if sold > made:
                self.ask("实售超过实做，先核对是否同一批次。")
            else:
                self.add("未售", made - sold, "件")
                self.ratio("售出比例", sold, made)
        net, cost = self.cost("净实收"), self.cost("当批变动成本|批次变动成本")
        if None not in (net, cost):
            self.add("当批贡献（未扣固定费用）", net - cost, "元")

    def redemption(self):
        sold = self.count("卖出|卖|售出|销售", ("张",))
        refund = self.count("已退款|退款|退了|退券", ("张",))
        used = self.count("已核销|核销", ("张",))
        if re.search(r"(?:售出|卖|退款|核销)\s*了?\s*\d+\s*(?:人|元|单|位)", self.text):
            self.ask("请统一按同批券的张数报数。")
            return
        if refund is None:
            self.ask("请补同批退款张数。确认无退款时填「退款0张」。")
        if None not in (sold, refund, used):
            net = sold - refund
            if net < used:
                self.ask("已核销与退款之和超过售出张数，核对批次。")
                return
            self.add("未退款券", net, "张")
            self.add("尚未核销", net - used, "张")
            self.ratio("核销率", used, net)
            self.stop = net == used
        for label in ("退款", "未到期", "预约失败", "改期"):
            val = self.count(label, ("张",))
            if val is not None:
                self.add(label, val, "张")

    def stock(self):
        initial, sold, returned = (
            self.count("期初目标库存|期初库存|期初"),
            self.count("售出|卖出"),
            self.count("退货"),
        )
        price, cost, floor = self.cost("实际售价|售价"), self.cost("单件成本|成本"), self.cost("底价")
        if price is not None and floor is not None and price <= floor:
            self.ask("已触及或低于底价，停止降价并重新核价。")
            self.stop = True
        if None not in (initial, sold, returned):
            if returned > sold or sold - returned > initial:
                self.ask("退货、售出与期初数冲突，请核对。")
                return
            net = sold - returned
            self.add("净售出", net, "件")
            self.add("剩余", initial - net, "件")
            if initial == net:
                self.stop = True
                self.ask("已清完目标库存，停止邀约。")
            if price is not None:
                self.add("按同价全退估算回收", net * price, "元")
                if cost is not None:
                    self.add("扣单件成本后", net * (price - cost), "元")

    def collection(self):
        due, paid = self.cost("到期应收|本期应收"), self.cost("已到账|已收款|到账|已收")
        if None in (due, paid):
            self.ask("请核实同一节点的到期应收和实际到账。合同总额不能直接作为到期应收。")
            return
        self.add("到期应收", due, "元")
        self.add("确认到账", paid, "元")
        if paid > due:
            self.ask("到账多于本期应收，先查是否包含其他节点。")
            self.stop = True
        else:
            self.add("本期未收", due - paid, "元")
            self.stop = due == paid

    def channels(self):
        for index, row in enumerate(records(self.text), 1):
            if not re.search(r"新付费|新增付费|新客|投入|实收", row):
                continue
            channel = re.split("新付费|新增付费|新客|实收|投入|获客投入|退款|观察期", row)[0].strip(
                "，,：: "
            )[:14]
            name = channel or f"第{index}行"

            def metric(label, value, unit):
                self.add(f"{name} · {label}", value, unit)

            new = number(row, "新增付费|新付费|付费新客|新客", units=("人", "位", "个人"))
            inputs = {
                k: number(row, pattern, money=True)
                for k, pattern in (
                    ("实收", "实收"),
                    ("退款", "退款"),
                    ("商品成本", "商品成本|货品成本"),
                    ("履约成本", "履约变动成本|履约成本"),
                    ("平台费", "平台费|佣金"),
                    ("获客投入", "获客投入|获客支出|投入"),
                )
            }
            spend = inputs["获客投入"]
            if new and spend is not None:
                metric("获客成本", spend / new, "元/人")
            elif new == 0:
                self.ask(f"{name}无新增付费人数，不算人均。")
            if not re.search(r"观察期已满|已满观察期|观察期结束", row) or re.search("未知|不明|未满", name):
                self.ask(f"{name}请核实来源和完整观察期，暂不与其他渠道比较。")
            missing = [k for k, v in inputs.items() if v is None]
            if new is None:
                missing.append("新增付费人数")
            if missing or "净实收" in row or "已扣" in row:
                self.ask(f"{name}待核对" + ("、".join(missing) or "实收口径，防止重复扣减") + "。")
                continue
            total = inputs.pop("实收") - sum(inputs.values())
            metric("贡献", total, "元")
            if new:
                metric("人均贡献", total / new, "元")
                self.ratio(name + " · 二购率", number(row, "二购|再次购买"), new)

    def lost_orders(self):
        groups = {}
        wins = explicit = 0
        won_topics = set()
        for row in records(self.text):
            won = re.match(r"(?:成交|已成交)(?=[：:\s，,、]|原话|顾客说|客户说)", row)
            if not won and not re.match(r"(?:丢单|流失|未成交)(?=[：:\s，,、]|原话|顾客说|客户说|未回复|已读不回)", row):
                continue
            reason = "未知"
            quote = re.search(r"(?:顾客说|客户说|原话)[：:\s]*(.+)", row)
            if quote:
                for label, pattern in (
                    ("费用范围", "另算|另收|加钱|加价|加项|额外费用|包不包"),
                    ("交期", "安装|能装|交期|太晚|来不及|到货|赶不上"),
                    ("规格", "规格|尺寸|颜色|尺码|型号"),
                    ("价格", "太贵|价格高|超预算|预算不够|贵了"),
                ):
                    if re.search(pattern, quote[1]):
                        reason = label
                        break
                if not won and re.search("不签|不买|不订|不考虑|放弃|就算了", quote[1]):
                    explicit += 1
            elif re.search(r"未回复|没回复|没再回|已读不回|没下文", row):
                reason = "未回复（原因未知）"
            if won:
                wins += 1
                won_topics.add(reason)
            else:
                groups[reason] = groups.get(reason, 0) + 1
        if wins or groups:
            self.add("成交对照", wins, "笔")
            self.add("丢单记录", sum(groups.values()), "笔")
            for key, count in groups.items():
                self.add(key, count, "笔")
            self.ask(f"丢单原话中有 {explicit} 笔提到拒绝或暂缓。问过某一项不代表因此放弃，店员判断另行核实。")
            actionable = [k for k in groups if "未知" not in k]
            for topic in actionable:
                if topic in won_topics:
                    self.ask(f"成交顾客也提过{topic}。对照双方当时收到的答复和实际条件，再判断差别。")
            if actionable:
                primary = max(actionable, key=groups.get)
                self.ask(
                    "先抽查"
                    + primary
                    + "相关原话。"
                    + {
                        "费用范围": "报价前标明包含项、另计方式和承担方。",
                        "价格": "试一次先列必选和可选项。",
                        "交期": "试一次先核实能交付的日期。",
                        "规格": "先提供已核实的规格对照。",
                    }[primary]
                )
            self.ask("每行只计一笔，问题主题需要向顾客核实。")

    def segments(self):
        for i, row in enumerate(records(self.text), 1):
            if re.search("拒绝|勿扰|不愿|别再|不再|不要|退订|不想|不同意|不允许", row):
                group = "停止联系"
            elif re.search("投诉|售后|未解决|争议", row):
                group = "仅处理服务问题"
            elif re.search("刚联系|刚刚|昨天联系|今天联系|已联系|近期联系", row):
                group = "近期联系过，暂停"
            elif not re.search("同意联系|愿意联系|允许联系|要求通知|主动询问", row) or re.search(
                "(未|没|没有|待|不).{0,3}(同意|允许|授权|确认)|无许可", row
            ):
                group = "先确认许可"
            elif re.search("到货|询问|要求通知", row):
                group = "优先核实主动需求"
            elif re.search("未用|首购", row):
                group = "协助首次使用"
            elif "补货" in row:
                group = "核对余量"
            else:
                group = "无明确需求，暂缓"
            self.add(f"第{i}条", group)
