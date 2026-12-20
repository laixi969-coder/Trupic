"""Private advice and on-demand copy via the same conversation API both clients use."""
import csv
from pathlib import Path
from random import Random
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio
from server.industries import INDUSTRY_PRESETS


LABELS = {p["id"]: p["label"] for p in INDUSTRY_PRESETS}


def scenarios():
    with Path(__file__).with_name("order_examples.tsv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            key, item, extra, problem, budget = (row[k] for k in ("industry", "item", "extra", "problem", "budget"))
            choose = Random(key).choice
            # Across industries vary the phrasing of each decision, including pasted demands.
            cases = [
                ("插单影响交付", choose([f"老客临时要加急{item}，现在插单会耽误已付定金的单子，该接不？",
                     f"老板，有人临时要插单做{item}，前面排满了，得罪谁都不好，咋办",
                     f"{item}这单是熟客，赶工会耽误原来的单，我该答应吗？"]), "已确认|定金",
                 choose(["他愿意加钱呢", "那要是多给加急费嘞"]), "失约", "要挤掉原单才行，这底线怎么守", "不接|不插", "时间"),
                ("临时改范围", choose([f"谈好的{item}临时加项，{extra}也要白送，硬按原价算，咋处理",
                     f"对方发来“{extra}也包进去吧，原价不变”，{item}临时加项我怎么处理",
                     f"{item}都定下了，临了又要加东西，还要免费送{extra}，我该退到哪一步？"]), "原来|最初",
                 choose(["都开工了咋办", "我这边已经做了一半"]), "新增", "他坚持原条件，啥都不换怎么办", "替换", "新加|调整"),
                ("口头大单", choose([f"客户说以后常来买{item}，要我先给批发价，信吗",
                     f"“{item}以后都找你，第一笔就给个大客户价呗”，量没说死，我该让多少？",
                     f"{item}这边谈长期合作，还没签就让我先降价，怎么把风险降下来"]), "首单|口头",
                 choose(["就肯先试一单", "他说只下一单试试"]), "首单|试", "数量谈不拢，他不肯给个准数", "单次", "数量"),
                ("赊账风险", choose([f"{item}这单熟客说先做后付，不想丢单咋办",
                     f"{item}这个客户想挂帐，怕他跑了，也怕收不回来，怎么判断",
                     f"做{item}得先垫钱，对方提出账期两个月，能答应么？"]), "未结|欠款",
                 choose(["上次还欠着呢", "额，旧帐也没结清"]), "对账|到账", "他连哪天结款都不肯写下来，底限咋守", "暂停", "款项"),
                ("赔付争议", choose([f"顾客说{problem}，要求我全额退，责任还没查清咋处理",
                     f"“{problem}，你们得退全款。”是谁的责任还没查清，要求全退合理吗",
                     f"有人反馈{problem}，当场要我全退，怎么处理才公平？"]), "责任|损失",
                 choose(["那现场没拍照片嘞", "没留证据咋整"]), "还原|复核", "他不接受补救坚持要赔，咋办", "损失|权限", "处理|确认"),
                ("承诺压力", choose([f"谈{item}时，顾客说别家敢保正结果，我不跟就要丢单，咋选",
                     f"{item}这单客户非要我打包票，没法全由我控制，还争取么",
                     f"“别家都敢保证结果，你们呢？”这单{item}我不想丢，怎么把握分寸"]), "标准|验收",
                 choose(["还得写进合同", "对方要白纸黑字"]), "验收", "人家不松口，非要我兜底", "放弃|不可控", "验收|保证"),
                ("免费试做", choose([f"{item}这单想先免费做完整的，满意再付，做吗",
                     f"聊{item}时对方说“先出全套方案，满意再谈钱”，怕白忙，做到哪一步合适",
                     f"对方想先试，要求{item}全套流程走完再决定，怕白忙，怎么谈"]), "试做|验证",
                 choose(["对方案例都看过了", "他说光看案例不够"]), "验证|合格", "不接受小样，那我的底线呢", "停在|无偿", "案例|验证"),
                ("重复预留", choose([f"老客户说{item}先给他留着，没付定金，又有人想现付，给谁呀",
                     f"{item}最后一份被老客口头预留了，没付钱，另一个人要马上定，先给谁",
                     f"“{item}你先帮我留着，钱晚点转。”现在又有人来问，优先保谁？"]), "保留|期限",
                 choose(["嘴上答应过的呢", "已经口头说过留着了"]), "核实|期限", "说好的那个点过了时间还没信", "释放|通知", "保留"),
                ("挽回老客", choose([f"买{item}的老客最近去别家了，值不值送点东西挽回",
                     f"以前冲着{item}来的熟客好久没来了，想挽回，直接送券合适吗",
                     f"老客订过几次{item}，现在转去其他店，怎么找原因？"]), "购买间隔|周期",
                 choose(["上回确实闹过不愉快", "他上次体验不好"]), "处理结果|续单", "对方一直不回我，还追么", "暂停", "解决"),
                ("让利后亏损", choose([f"这单{item}报价{budget}元，{extra}还要另算，会不会亏",
                     f"这笔{item}谈到{budget}块，{extra}也得我出，值不值得接",
                     f"报价{budget}元的{item}，还得自己承担{extra}，怎么算划不划算？"]), "成本",
                 choose(["还有加班费没算", "返工支出也漏算了"]), "加班|返工", "他不肯改，咱底线在哪", "不按|成本", "总额|调整"),
            ]
            for i, (name, q, a, change, update, limit, end, wording) in enumerate(cases):
                _, other, anchor, more, detail, *_ = cases[(i+3) % len(cases)]
                yield key, name, [
                    (q, a), (change, update),
                    (choose(["那最容易漏掉哪笔", "所以要先查啥啊", "有啥容易忽略的", "那先问清什么呢"]), "核对|先查|确认|先看"),
                    (choose(["换个事儿，", "等下，另一个客人，", "另有一笔，", "还有一单，"]) + other, anchor),
                    (more, detail),
                    (choose(["还是说回刚才那单，", "回到前面那件事，", "再问下第一单，", "接着说之前的，"]) + limit, end),
                    (choose(["给我一句可以直接发给对方的", "我咋回合适", "怎么跟顾客说才好", "给我个说法发给对方"]), wording),
                ]


class OrderAdviceTests(TestCase):
    def setUp(self):
        route = patch("server.model.route", return_value={"url": "", "model": ""})
        route.start()
        self.addCleanup(route.stop)

    def start(self, key):
        self.client = studio.app.test_client()
        response = post(self.client, "agent/profile/quick", businessRole="staff_sales", industry=LABELS[key])
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("sales", [s["id"] for s in response.json["scenarios"]])

    def fresh(self):
        self.cid = post(self.client, "agent/conversations").json["id"]

    def send(self, question, native=False):
        response = self.client.post(f"/api/agent/conversations/{self.cid}/messages",
                                    headers={"X-Trupic-Native": "1"} if native else {},
                                    json={"text": question, "requestKey": f"{self.cid}-{question}"})
        self.assertEqual(response.status_code, 200, (question, response.json.get("error")))
        self.assertFalse(response.json["tasks"])
        msg = response.json["messages"][-1]
        self.assertEqual(msg["kind"], "consult", question)
        return msg["card"]

    def test_ten_decisions_per_industry(self):
        seen = {k: set() for k in LABELS}
        first = set()
        for i, (key, case, turns) in enumerate(scenarios()):
            with self.subTest(industry=key, case=case):
                if i % 2 == 0:
                    self.start(key)
                self.fresh()
                replies = set()
                seen[key].add(case)
                first.add(turns[0][0])
                for j, (question, expected) in enumerate(turns):
                    card = self.send(question, native=bool((i+j) % 2))
                    answer = card["sayDirectly"]
                    self.assertRegex(answer, expected, question)
                    self.assertNotIn(answer, replies)
                    self.assertFalse(card.get("convertActions"))
                    self.assertEqual(card["businessAction"]["internal"], j < 6)
                    if j == 6:
                        self.assertNotRegex(answer, r"底价|毛利|成本|挤掉|利润|不让步|赔钱|停在演示")
                    replies.add(answer)
                self.assertEqual(len(replies), 7)
        self.assertEqual({len(v) for v in seen.values()}, {10})
        self.assertEqual(len(first), 1050)

    def test_private_arithmetic_and_new_order(self):
        self.start("bakery")
        self.fresh()
        self.assertIn("裱花", self.send("老顾客要插单，赶着今晚拿蛋糕，但原单会延误")["sayDirectly"])
        first = self.send("另一单蛋糕报价380元，成本250元，让利30元，会不会亏")
        self.assertIn("100 元", first["sayDirectly"])
        self.assertIn("已确认", self.send("另一单有人要插单，影响排期怎么办？")["sayDirectly"])
        self.assertIn("差 20 元", self.send("回到之前那笔，成本改成370元", True)["sayDirectly"])
        self.assertNotRegex(self.send("直接给我一句怎么回")["sayDirectly"], r"成本|亏|370|380")
        self.fresh()
        self.assertNotIn("370", self.send("这单值不值得接？")["sayDirectly"])
        self.assertIn("剩 20 元", self.send("实收120元，成本100元，已让利30元")["sayDirectly"])
        self.assertNotIn("120", self.send("另一单报价90元，会不会亏")["sayDirectly"])

    def test_explicit_opt_out_and_settled_balance(self):
        self.start("bakery")
        self.fresh()
        decision = self.send("老客临时要插单，先别教我怎么回，就说接不接")
        self.assertTrue(decision["businessAction"]["internal"])
        self.assertIn("已确认", decision["sayDirectly"])
        self.assertTrue(self.send("先别给话术，给我分析下风险")["businessAction"]["internal"])
        self.assertIn("不接", self.send("必须挤掉原单，这底线怎么守")["sayDirectly"])
        draft = self.send("我怎么跟他说？", True)["sayDirectly"]
        self.assertIn("排不开", draft)
        self.assertIn("烘焙", draft)
        self.fresh()
        self.send("老客户想赊账，应该答应吗")
        paid = self.send("上次的都付清了", True)
        self.assertIn("已经结清", paid["sayDirectly"])
        self.assertNotIn("没结", paid["sayDirectly"])
        self.assertIn("已经结清", self.send("帮我写一条回复")["sayDirectly"])

    def test_switch_same_type_and_dont_deduct_included_expenses(self):
        self.start("bakery")
        self.fresh()
        first = self.send("报价380元，成本250元，里面包含材料费100元，另付运费10元，会不会亏")
        self.assertIn("剩 120 元", first["sayDirectly"])
        self.assertIn("剩 18 元", self.send("另一单报价88元，成本70元，亏不亏")["sayDirectly"])
        self.assertIn("剩 100 元", self.send("回到第一单，成本改成270元", True)["sayDirectly"])
        self.assertIn("剩 170 元", self.send("成本降到200呢")["sayDirectly"])
        self.assertIn("剩 8 元", self.send("回到刚才那一单，成本改成80")["sayDirectly"])
