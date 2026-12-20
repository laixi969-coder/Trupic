"""Industry examples must work as both home cards and pasted customer questions."""
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio
from server import daily_assistant, intent_router
from server.industries import INDUSTRY_PRESETS
from server.sales_cases import CASES


class IndustryDialogueTests(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.tenant = self.client.get("/api/state").json["workspace"]
        route = patch("server.model.route", return_value={"url": "", "model": ""})
        route.start()
        self.addCleanup(route.stop)

    def test_every_preset_has_a_paired_question_and_two_paths(self):
        self.assertEqual(set(CASES), {p["id"] for p in INDUSTRY_PRESETS})
        self.assertEqual(len({case.question for case in CASES.values()}), len(CASES))
        with studio.db(True) as c:
            for item in INDUSTRY_PRESETS:
                with self.subTest(industry=item["label"]):
                    profile = dict(industry=item["label"], businessRole="staff_sales")
                    case = CASES[item["id"]]
                    recs = [daily_assistant.build_recommendations(
                        c, vars(studio), self.tenant, profile, offset=i, for_home=True
                    )[0] for i in (0, 1)]
                    self.assertNotIn(case.question, [r["title"] for r in recs])
                    self.assertTrue(all(r["tab"] == "讲产品" and r["mode"] == "knowledge" for r in recs))
                    for query in (case.question, f"顾客说「{case.question}」，怎么回？"):
                        self.assertEqual(intent_router.classify_fast(query)["mode"], "sales_coach")
                        card = daily_assistant.run_consult(c, self.tenant, profile, "sales_coach", query)
                        self.assertEqual(card["title"], case.question)
                        self.assertEqual(card["sayDirectly"], case.reply)
                        self.assertNotRegex(card["sayDirectly"], "您先说说|最在意什么|关键条件|全网最低|一定有效")
                        paths = card["nextReplies"]
                        self.assertEqual(paths[0]["text"], case.follow)
                        self.assertNotIn("？", paths[1]["text"])
                        self.assertEqual(len({r["label"] for r in paths}), 2)

    def test_paraphrases_match_actual_concerns_without_inventing_promises(self):
        labels = {item["id"]: item["label"] for item in INDUSTRY_PRESETS}
        with studio.db(True) as c:
            for key, question, expected in [
                ("milk_tea", "顾客担心无糖奶茶里的小料也有糖，怎么回？", "茶底"),
                ("apparel", "买家问这个版型是不是偏小？", "实量"),
                ("interior", "顾客问后面还会不会加钱？", "增项"),
                ("laundry", "顾客说洗完怕掉色，怎么回？", "洗标"),
                ("insurance", "顾客问买了就一定赔吗？", "条款"),
                ("software", "顾客问后期维护还要钱吗？", "合同"),
                ("deli", "顾客问保质期多长？", "储存"),
                ("printing", "怎么回复顾客对色差的担心？", "纸张"),
                ("barbecue", "有花生过敏的客人，怎么回？", "配料"),
                ("coffee", "顾客问换成燕麦奶贵不贵？", "燕麦奶"),
                ("books", "顾客问有现货吗？", "库存"),
                ("electronics", "客户问拆封了还能退吗？", "激活"),
                ("logistics", "顾客问按体积还是按重量收费？", "体积"),
                ("logistics", "顾客问快递丢件了能赔吗？", "订单"),
                ("apparel", "顾客问这双鞋的尺码会不会偏小？", "鞋楦"),
                ("homeware", "顾客说沙发网上同款便宜一千，怎么回？", "到手价"),
            ]:
                with self.subTest(question=question):
                    profile = dict(industry=labels[key], businessRole="staff_sales")
                    card = daily_assistant.run_consult(c, self.tenant, profile, "sales_coach", question)
                    self.assertIn(expected, card["sayDirectly"])
                    self.assertNotRegex(card["sayDirectly"], "最在意|包退换|肯定赔|保证无糖|一定有货")
                    self.assertTrue(card["nextReplies"][0]["text"])

    def test_home_review_switch_and_explicit_stop(self):
        home = post(self.client, "agent/profile/quick", industry="奶茶 / 果饮", businessRole="staff_sales").json
        rec = home["recommendations"][0]
        self.assertEqual(rec["mode"], "knowledge")
        body = {key: rec[key] for key in ("homeKey", "homeOffset", "mode", "query", "assetId")}
        first = post(self.client, "agent/consult", requestKey="web", **body).json
        self.assertEqual(first["card"]["socialPost"], rec["copyText"])
        again = post(self.client, "agent/consult", requestKey="wx", **body).json
        self.assertEqual(first["conversation"]["id"], again["conversation"]["id"])
        self.assertEqual(first["consultQuota"], again["consultQuota"])
        direct = post(self.client, "agent/consult", mode="sales_coach", query="顾客问无糖奶茶的小料有糖吗怎么回？").json
        self.assertIn("小料", direct["card"]["sayDirectly"])
        self.assertTrue(direct["card"]["nextReplies"])
        post(self.client, "agent/profile/quick", industry="咖啡店", businessRole="staff_sales")
        self.assertEqual(post(self.client, "agent/consult", **body).status_code, 409)
        query = "顾客说这杯能换燕麦奶吗？后来又说别再联系我了，怎么回？"
        result = post(self.client, "agent/consult", mode="sales_coach", query=query).json["card"]
        self.assertNotIn("燕麦奶", result["sayDirectly"])
        self.assertNotIn("nextReplies", result)
        self.assertRegex(result["sayDirectly"], "不再|不会再|不打扰")
        self.assertNotEqual(intent_router.classify_fast("做一张燕麦奶的海报")["mode"], "sales_coach")

    def test_paste_and_follow_in_same_chat_reuses_existing_reply(self):
        for industry, text, expected in [
            ("蔬菜 / 生鲜商超", "这菜打药了吗？", "农残"),
            ("奶茶 / 果饮", "你们说的无糖还会含糖吗？", "配料"),
            ("干洗店", "这件外套会掉色吗？", "洗标"),
        ]:
            with self.subTest(industry=industry):
                post(self.client, "agent/profile/quick", industry=industry, businessRole="staff_sales")
                cid = post(self.client, "agent/conversations").json["id"]
                path = f"agent/conversations/{cid}/messages"
                result = post(self.client, path, text=text, requestKey="pasted-" + cid).json
                self.assertEqual(result["tasks"], [])
                card = result["messages"][-1]["card"]
                self.assertIn(expected, card["sayDirectly"])
                path_before = card["nextReplies"][0]
                before = self.client.get("/api/agent").json["consultQuota"]
                for _ in range(2):
                    follow = post(self.client, path, text="顾客问" + path_before["label"],
                                  requestKey="follow-" + cid).json
                    self.assertEqual(follow["tasks"], [])
                    replay = follow["messages"][-1]["card"]
                    self.assertTrue(replay["replayedReply"])
                    self.assertEqual(replay["sayDirectly"], path_before["text"])
                    self.assertEqual(len(follow["messages"]), len(result["messages"]) + 2)
                    self.assertEqual(self.client.get("/api/agent").json["consultQuota"], before)

    def test_home_rotation_and_followups_replay_the_selected_card_across_surfaces(self):
        # Six visits per industry, including wraparound when the shelf has only three cards.
        for item in INDUSTRY_PRESETS:
            with self.subTest(industry=item["label"]):
                web = studio.app.test_client()
                response = post(web, "agent/profile/quick", industry=item["label"], businessRole="staff_sales")
                self.assertEqual(response.status_code, 200)
                workspace = web.get("/api/state").json["workspace"]
                native = studio.app.test_client()
                with native.session_transaction() as session:
                    session["tenant"] = workspace
                    session["sv"] = 1
                for offset in range(4):
                    deck = web.get(f"/api/agent?refresh={offset}").json["recommendations"]
                    for lead in ([deck[0], deck[2]] if offset < 2 else [deck[0]]):
                        body = {k: lead.get(k) for k in ("mode", "homeOffset", "homeKey", "query", "assetId")}
                        key = f"{offset}-{lead['tab']}"
                        first = post(web, "agent/consult", requestKey="web-" + key, **body)
                        self.assertEqual(first.status_code, 200, first.json.get("error"))
                        card = first.json["card"]
                        self.assertNotIn("回顾客", [r["tab"] for r in deck])
                        if lead["mode"] == "knowledge":
                            self.assertEqual(card["socialPost"], lead["copyText"])
                        else:
                            self.assertEqual(card["businessAction"]["kind"], "second")
                        review = native.post("/api/agent/consult", headers={"X-Trupic-Native": "1"},
                                             json=dict(body, requestKey="wx-" + key))
                        self.assertEqual(review.status_code, 200, review.json.get("error"))
                        self.assertEqual(first.json["consultQuota"], review.json["consultQuota"])
                        self.assertEqual(first.json["conversation"]["id"], review.json["conversation"]["id"])
