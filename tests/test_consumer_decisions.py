"""Public output, consent, scoped evidence and counterexamples on the shared merchant API."""

import io
import uuid
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from test_workflows import post, studio
from server import business_audit, campaign, creative, daily_assistant, wenan


class ConsumerDecisions(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.credits = self.client.get("/api/state").json["credits"]
        self.profile("家装", "厨房翻新")
        route = patch("server.model.route", return_value=dict(model="", url="", provider="local"))
        route.start()
        self.addCleanup(route.stop)

    def profile(self, industry, product, role="staff_sales"):
        response = post(
            self.client, "agent/profile/quick", industry=industry, product=product, businessRole=role
        )
        self.assertEqual(response.status_code, 200, response.json)

    def ask(self, query, mode="sales_coach"):
        payload = dict(mode=mode, query=query, requestKey=uuid.uuid4().hex)
        response = post(self.client, "agent/consult", **payload)
        self.assertEqual(response.status_code, 200, response.json)
        retry = post(self.client, "agent/consult", **payload).json
        self.assertEqual(retry["card"], response.json["card"])
        self.assertEqual(retry["consultQuota"], response.json["consultQuota"])
        self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)
        return retry["card"]

    def test_quote_scope_and_decline(self):
        with patch("server.model.ask", side_effect=AssertionError):
            rate = self.ask("我们店厨房翻新基础套餐每平方米680元，仅含室内拆除。顾客问厨房翻新多少钱？")
            self.assertIn("每平方米680元，仅含室内拆除", rate["sayDirectly"])
            self.assertIn(
                "清运费每车300元", self.ask("顾客问清运多少钱？我们店清运费每车300元。")["sayDirectly"]
            )
            quote = self.ask("报价跟进，必选：室内拆除，没写清运。可选：内部成本300元，交付：周五")
            public = quote["businessAction"]["scripts"][0]["text"]
            self.assertIn("室内拆除", public)
            self.assertIn("清运", public)
            self.assertNotRegex(public, "成本|300|待确认|清运免费")
            compare = self.ask("报价跟进，本店总价12万元，对方总价10万元，明细未知。")
            self.assertIn("相差2万元", compare["sayDirectly"])
            stop = self.ask("报价跟进，顾客说别再联系我，清运费用没写。")
            self.assertEqual(stop["businessAction"]["kind"], "stop")
            self.assertFalse(stop["convertActions"])

    def test_untrusted_price_and_promises(self):
        self.profile("家居销售", "藤椅")
        with patch(
            "server.daily_assistant._try_model_consult",
            return_value={
                "title": "报价",
                "sayDirectly": "藤椅是320元。我们包送货。",
                "shareTemplate": "我常去，最后三份。",
                "businessAction": {"scripts": ["内部价"]},
            },
        ) as provider:
            for fact in (
                "我们店木椅售价320元",
                "顾客说别家藤椅320元",
                "我们店藤椅每套320元",
                "我们店藤椅售价320元，仅限会员",
                "我们店藤椅售价320元，还没确认",
            ):
                card = self.ask(fact + "，顾客问藤椅的报价，帮我回一句。")
                self.assertNotRegex(card["sayDirectly"], "320|包送货")
            valid = self.ask("本店藤椅售价320元，顾客问藤椅的报价，帮我回一句。")
            self.assertEqual(provider.call_count, 6)
            self.assertEqual(valid["sayDirectly"], "藤椅是320元。")
            self.assertFalse(valid.get("shareTemplate"))
            self.assertNotIn("businessAction", valid)

    def test_memory_is_not_blanket_permission(self):
        draft = "藤椅是320元。"
        for kind, text, allowed in (
            ("preference", "藤椅320元", False),
            ("fact", "藤椅成本320元", False),
            ("fact", "藤椅320元/套", False),
            ("fact", "藤椅320元", True),
        ):
            result = daily_assistant._ground_sales_text(draft, "", {}, [dict(value=text, kind=kind)])
            self.assertEqual(result, draft if allowed else "")

    def test_compare_only_public_matching_dimensions(self):
        self.profile("家居销售", "沙发")
        base = "帮顾客选，两款沙发，"
        for pairs in (
            "A款成本800元，B款成本1000元",
            "A款包安装未确认，B款周五送达",
            "A款800元，B款1000元，内部保密",
        ):
            scripts = self.ask(base + pairs)["businessAction"]["scripts"]
            self.assertTrue(scripts)
            self.assertNotRegex(str(scripts), "800|1000|周五|包安装")
        measured = self.ask(base + "A款180厘米，B款200厘米，预留190厘米。")
        self.assertIn("A款余10厘米，B款超出10厘米", measured["sayDirectly"])
        mixed = self.ask(base + "A款180厘米，B款200毫米，预留190厘米。")
        self.assertNotIn("超出", mixed["sayDirectly"])

    def test_desire_and_testable_alternative(self):
        self.profile("茶叶 / 普洱", "熟普")
        gift = self.ask("顾客问送家人怎么选茶，喜欢清淡一点的。")
        self.assertIn("清淡", gift["sayDirectly"])
        self.assertNotIn("回去商量", gift["sayDirectly"])
        door = self.ask("我们有两间带门的包间。顾客问隔音好吗？")
        self.assertIn("门外", door["sayDirectly"])
        self.assertNotRegex(door["sayDirectly"], "隔音很好|完全听不到")
        self.assertIn(
            "不用特意", self.ask("顾客说自己在家喝茶也行，为什么到店？本店有两间带门的包间。")["sayDirectly"]
        )

    def test_channel_interest_and_referral_do_not_invent_sales(self):
        self.profile("茶叶 / 普洱", "熟普", "store_owner")
        group = self.ask("老客微信群发完没人说话，推荐一周活跃和群接龙玩法", "playbook")
        self.assertEqual(len(group["groupSchedule"]), 3)
        self.assertIn("清爽", group["shareTemplate"])
        self.assertNotRegex(str(group["groupSchedule"]), "名额|限量|截止|免费|先到先得")
        invite = self.ask("老客自愿转介绍，推荐老带新活动", "playbook")
        self.assertNotRegex(invite["shareTemplate"], "常去|我买|免费|报我名字")
        self.profile("摄影", "毕业照", "solo_advisor")
        leads = self.ask("小红书内容获客，毕业季给同学留个纪念", "playbook")
        self.assertIn("站位", leads["socialPost"])
        self.assertIn("同意", leads["highlight"])

    def test_actual_results_are_not_explanations(self):
        self.profile("家装", "厨房翻新", "store_owner")
        action = self.ask(
            "丢单分析，丢单 原话：周五能装吗；丢单 店员说嫌贵；成交 原话：周五能装吗", "playbook"
        )["businessAction"]
        self.assertIn("成交顾客也提过交期", str(action["checks"]))
        self.assertIn("未知", str(action["metrics"]))
        card = self.ask("分段复盘，咨询40人，成交6单，换了文案又降价，能说明文案有效吗？", "playbook")
        self.assertIn("不能单独归因", card["postmortem"]["summary"])
        self.assertFalse(card.get("memoryCandidateId"))

    def test_screenshot_refusal_disables_follow_ups(self):
        buf = io.BytesIO()
        Image.new("RGB", (40, 40), "white").save(buf, "PNG")
        buf.seek(0)
        asset = self.client.post("/api/assets", data={"image": (buf, "chat.png"), "authorized": "true"}).json[
            "id"
        ]
        with (
            patch("server.model.route", return_value=dict(url="local", model="fixture")),
            patch(
                "server.model.routed_chat", return_value=({"customerConcern": "客户说别再联系我"}, "fixture")
            ) as vision,
        ):
            for note in ("顾客拒绝再联系", ""):
                result = post(
                    self.client,
                    "agent/consult/screenshot",
                    asset=asset,
                    note=note,
                    analysisOnly=True,
                    reviewedScreenshot=True,
                    requestKey=uuid.uuid4().hex,
                )
                self.assertEqual(result.status_code, 200, result.json)
                card = result.json["card"]
                self.assertTrue(card["salesClosed"])
                self.assertFalse(card["replies"] or card["convertActions"] or card["followUp"])
            self.assertEqual(vision.call_count, 1)

    def test_creative_proof_and_explicit_no_action(self):
        for fact, claim in [("包间带门。隔音未确认。", "完全听不到"), ("每盘标了出炉时间", "四小时就下架")]:
            self.assertTrue(creative.unsupported_copy(claim, fact))
            self.assertEqual(business_audit.review(claim, "朋友圈")["issues"][0]["kind"], "verify")
        plan = dict(
            original="给陶杯写一条乔迁文案，不带购买引导。", profile={}, facts="杯底可刻字。费用未确认。"
        )
        self.assertTrue(creative.unsupported_copy("手作的温度", "杯底可刻字"))
        self.assertTrue(creative.unsupported_copy("这里私密而安静", "两间带门的包间。"))
        self.assertFalse(wenan.conversion(plan))
        self.assertEqual(campaign.complete_body(plan, "", "", ""), "杯底可刻字。")

    def test_marginal_rate_and_included_quantity(self):
        quote = "本店清运首2车共500元，超出每车180元。"
        for amount, total in [(2, 500), (3, 680), (5, 1040)]:
            card = self.ask(quote + f"顾客问清运{amount}车多少钱？")
            self.assertIn(f"合计{total}元", card["sayDirectly"])
        service = self.ask("我们店保洁首3小时共150元，超出每小时45.50元。顾客问保洁5小时多少钱？")
        self.assertIn("合计241元", service["sayDirectly"])
        self.assertIn("多少车", self.ask(quote + "顾客问清运多少钱？")["sayDirectly"])
        self.assertIn("还需确认", self.ask(quote + "顾客问清运1车多少钱？")["sayDirectly"])
        scoped = self.ask("报价跟进，" + quote + "顾客问清运5车多少钱？")
        self.assertIn("1040元", scoped["businessAction"]["scripts"][0]["text"])

    def test_tiered_prices_require_the_right_seller_item_and_unit(self):
        rate = "本店清运首2车共500元，超出每车180元。"
        q = "顾客问清运5车多少钱？"
        for text in (
            "顾客转述别家说：" + rate + q,
            rate.replace("。", "，停车费另计。") + q,
            rate + q.replace("车", "吨"),
            rate + q.replace("清运", "送货"),
            rate.replace("共500", "每车500") + q,
            rate + "仅限会员。" + q,
        ):
            self.assertNotRegex(self.ask(text)["sayDirectly"], r"\d+元")
        stop = self.ask(rate + q + "顾客说别再联系我。")
        self.assertFalse(stop["convertActions"])
        self.assertFalse(stop["businessAction"]["scripts"])
        for fact in ("顾客转述，店里木椅320元", "本店木椅320元，满5件才适用"):
            self.assertEqual(daily_assistant._ground_sales_text("木椅320元。", fact, {}, []), "")

    def test_postmortem_compares_net_people_not_order_totals(self):
        self.profile("摄影 / 摄像", "毕业照", "store_owner")
        text = (
            "分段复盘，A组：有效咨询40人，到店20人，成交10人，全额退款2人，复购2人；"
            "B组：有效咨询50人，到店25人，成交14人，全额退款5人，复购3人"
        )
        result = self.ask(text, "playbook")
        report = result["postmortem"]
        metrics = {row["label"]: row["value"] for row in report["metrics"]}
        self.assertIn("8/40", metrics["A组有效咨询→净成交"])
        self.assertIn("9/50", metrics["B组有效咨询→净成交"])
        self.assertIn("3/9", metrics["B组净成交→复购"])
        self.assertIn("低2个百分点", report["summary"])
        self.assertIn("不能单独归因", report["summary"])
        self.assertFalse(result.get("memoryCandidateId"))
        self.assertFalse(result.get("convertActions"))
        self.assertIn(
            "两组比例相同", self.ask(text.replace("14人", "15人"), "playbook")["postmortem"]["summary"]
        )

    def test_postmortem_refuses_incompatible_cohorts(self):
        self.profile("茶叶 / 普洱", "茶室", "store_owner")
        for invalid in (
            "有效咨询15人，成交6人",
            "有效咨询15人，成交6单，全额退款1单",
            "有效咨询0人，成交0人，全额退款0人",
            "有效咨询15人，成交6人，全额退款7人",
            "有效咨询15人，成交6人，全额退款1人，复购6人",
            "有效咨询15人，成交6人，成交8人，全额退款0人",
        ):
            result = self.ask(
                "分段复盘，A组：有效咨询20人，成交4人，全额退款0人；B组：" + invalid, "playbook"
            )
            self.assertIn("不比较", result["postmortem"]["summary"])
            self.assertNotIn("百分点", result["postmortem"]["summary"])
            self.assertNotIn("memoryCandidateId", result)
        complaint = self.ask("A组顾客要求退款，成交后投诉，怎么回？")
        self.assertNotIn("postmortem", complaint)

    def test_confirmed_copy_keeps_conditions_once(self):
        plan = dict(
            original="给茶室写营业时间通知",
            profile={},
            facts="营业时间为周二到周日10:00至18:00，每周一休息。",
        )
        self.assertEqual(wenan.hours_notice(plan), plan["facts"])
        self.assertIsNone(wenan.hours_notice(dict(plan, facts="营业时间未确认。")))
        self.assertIsNone(wenan.hours_notice(dict(plan, original="营业时间公告和地址")))
        plan.update(original="价格通知", facts="单杯18.90元。仅限堂食。不可叠加。")
        body = campaign.complete_body(plan, "单杯18.90元。不可叠加。", "", "")
        self.assertEqual(body.count("18.90元"), 1)
        self.assertEqual(body.count("不可叠加"), 1)
        self.assertIn("仅限堂食", body)

    def test_channel_copy_and_handoff_preserve_one_customer_decision(self):
        self.profile("花店 / 园艺", "生日花束", "store_owner")
        texts = set()
        with patch("server.model.ask", side_effect=AssertionError):
            for channel in ("朋友圈", "小红书", "抖音"):
                card = self.ask(f"{channel}内容获客，给朋友挑生日花束，收藏多但没人咨询", "playbook")
                first = card["businessAction"]["scripts"][0]
                self.assertEqual(first["text"], card["socialPost"])
                self.assertIn("合照", first["text"])
                self.assertIn("去重有效咨询", card["businessAction"]["watch"])
                brief = daily_assistant.build_convert_brief(card, "copy", {})
                self.assertIn(channel + "配文", brief)
                self.assertNotRegex(brief, "转私信|当日可选花材|去重|来源|核对预算")
                texts.add(first["text"])
        self.assertEqual(len(texts), 3)
        compare = self.ask("朋友圈内容获客，问了很多，没人下单", "playbook")
        self.assertIn("实际付款", compare["businessAction"]["watch"])

    def test_gift_intent_and_signed_off_feature(self):
        self.profile("茶叶 / 普洱", "熟普", "store_owner")
        gift = self.ask("朋友圈内容获客，给爸爸送生日礼物，怎么挑茶", "playbook")
        self.assertIn("对方", gift["socialPost"])
        self.assertNotIn("少放", gift["socialPost"])
        self.profile("陶艺", "陶杯", "store_owner")
        base = "小红书内容获客，送朋友乔迁礼物。"
        actual = self.ask(base + "本店杯底可以刻字，最多四个汉字。内部成本15元。", "playbook")
        copy = actual["socialPost"]
        self.assertIn("倒扣", copy)
        self.assertIn("最多四个汉字", copy)
        self.assertNotRegex(copy, "成本|15元")
        for unknown in ("顾客问能不能刻字？", "别家杯底可以刻字，最多四个汉字。", "本店杯底可以刻字，最多四个汉字。服务未确认。"):
            self.assertNotIn("刻", self.ask(base + unknown, "playbook")["socialPost"])

    def test_repeat_purchase_does_not_override_after_sales(self):
        self.profile("茶叶 / 普洱", "熟普")
        with patch("server.model.ask", side_effect=AssertionError):
            issue = self.ask("新客第一次买完，顾客说泡得太浓，怎么让她来第二次？")
            self.assertIn("少放", issue["sayDirectly"])
            self.assertNotRegex(issue["followUp"], "补货|下单")
            wait = self.ask("新客第一次买完，还剩半袋，怎么跟进？")
            self.assertFalse(wait["followUp"] or wait["businessAction"]["drafts"])
            request = self.ask("新客第一次买完，顾客说想补货，怎么回？")
            self.assertIn("现价", request["sayDirectly"])
            self.assertNotIn("有现货", request["sayDirectly"])

    def test_campaign_planning_respects_budget_and_group_consent(self):
        self.profile("花店 / 园艺", "生日花束", "store_owner")
        text = "选活动，拉新，给朋友挑生日花束，预算300元，每份成本10元，限量40份，可接"
        ready = self.ask(text + "25人", "playbook")
        action = ready["businessAction"]
        self.assertIn("25份", [m["value"].replace(" ", "") for m in action["metrics"]])
        self.assertIn("合照", action["scripts"][0]["text"])
        self.assertNotRegex(action["scripts"][0]["text"], "名额|预算|成本|限量")
        stopped = self.ask(text + "0人", "playbook")
        self.assertFalse(stopped["businessAction"]["scripts"])
        self.assertNotIn("邀请", str(stopped["steps"]))
        group = self.ask("老客微信群发完没人说话，想聊送朋友生日花束，推荐一周活动", "playbook")
        self.assertIn("合照", group["shareTemplate"])
        self.assertIn("不算下单", group["shareTemplate"])

    def test_month_plan_keeps_topic_and_rejects_duplicate_or_private_model_rows(self):
        self.profile("茶叶 / 普洱", "熟普", "store_owner")
        row = dict(title="一杯茶能泡多淡", brief="少放一点茶", photoTip="相同的水量")
        with (
            patch("server.model.route", return_value=dict(url="local", model="fixture")),
            patch("server.model.ask", return_value=({"items": [
                row, row, {"title": "内部成本40元"}, {"angle": 5}, {"title": "顾客都说好"}
            ]}, "fixture")) as ask,
        ):
            result = post(self.client, "agent/content-plans", days=30, focus="想喝淡一点", openChat=True)
        self.assertEqual(ask.call_count, 1)
        items = result.json["plan"]["items"]
        self.assertEqual(len({i["title"] for i in items}), 30)
        self.assertIn(row["title"], [item["title"] for item in items])
        self.assertEqual([item["day"] for item in items], list(range(1, 31)))
        self.assertNotRegex(str(items), "成本40元|顾客都说好|猜对送")
        self.assertFalse(result.json["conversation"]["tasks"])
        self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)

    def test_promotional_chat_reaches_advice_without_overriding_production(self):
        from server import intent_router
        for query in ("老客微信群发完没人说话，推荐一周活动", "毕业季想做推广，发小红书该拍什么？"):
            route = intent_router.classify_fast(query)
            self.assertEqual((route["intent"], route["mode"]), ("fast_consult", "playbook"))
        self.assertEqual(intent_router.classify_fast("帮我写一条小红书文案")["intent"], "production")
        self.assertTrue(creative.unsupported_copy("我选了这款茶", "熟普"))
        self.assertTrue(creative.unsupported_copy("陶杯不烫手", "陶杯容量300毫升"))

    def test_brand_and_occasion_do_not_imply_a_different_use(self):
        for industry, product, question, forbidden in (
            ("摄影 / 摄像", "全家福", "家庭合影怎么拍", "毕业|入学|课间"),
            ("陶艺", "陶杯", "送妈妈生日礼物", "新家|乔迁|刻字"),
            ("花店 / 园艺", "鲜花", "送朋友乔迁礼物", "生日"),
            ("家装", "卫生间翻新", "清运怎么算", "厨房"),
            ("茶叶 / 普洱", "茶室", "让朋友知道包间怎么选", "投茶量|泡茶|隔音很好"),
        ):
            with self.subTest(product=product):
                self.profile(industry, product, "store_owner")
                card = self.ask("小红书内容获客，" + question, "playbook")
                self.assertNotRegex(card["socialPost"], forbidden)
                self.assertNotRegex(str(card["businessAction"]["scripts"]), forbidden)

    def test_plan_does_not_hold_a_write_lock_or_overwrite_a_concurrent_skip(self):
        self.profile("摄影 / 摄像", "毕业照", "store_owner")
        tenant = self.client.get("/api/state").json["workspace"]
        seen = []

        def edit_during_generation(*args, **kwargs):
            with daily_assistant.db(True) as c:
                plan = daily_assistant.list_content_plans(c, tenant)[0]
                seen.append(daily_assistant.skip_plan_item(c, tenant, plan["id"], 0))
            return {"items": [{"title": "不该覆盖顾客修改的选题"}]}, "fixture"

        with (
            patch("server.model.route", return_value=dict(url="local", model="fixture")),
            patch("server.model.ask", side_effect=edit_during_generation),
        ):
            result = post(self.client, "agent/content-plans", days=3, focus="毕业纪念", openChat=True)
        self.assertEqual(len(seen), 1)
        self.assertEqual(result.json["plan"]["items"], seen[0]["items"])
        self.assertEqual(result.json["conversation"]["messages"][-1]["plan"]["items"][0]["status"], "skipped")

    def test_chat_plan_retry_keeps_quota_and_suggestions(self):
        self.profile("花店 / 园艺", "生日花束", "store_owner")
        cid = post(self.client, "agent/conversations", project=None).json["id"]
        request = dict(requestKey=uuid.uuid4().hex, text="帮我排个7天朋友圈内容计划，给朋友送生日花束")
        url = f"agent/conversations/{cid}/messages"
        with (
            patch("server.model.route", return_value=dict(url="local", model="fixture")),
            patch("server.model.ask", return_value=({"items": [{"title": "花束和朋友的穿搭"}]}, "fixture")) as ask,
        ):
            first = post(self.client, url, **request).json
            again = post(self.client, url, **request).json
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(first["messages"][-1]["plan"], again["messages"][-1]["plan"])
        items = first["messages"][-1]["plan"]["items"]
        self.assertIn("合照", items[0]["brief"])
        self.assertIn("花束和朋友的穿搭", [item["title"] for item in items])
        self.assertEqual(self.client.get("/api/agent").json["consultQuota"]["used"], 1)
