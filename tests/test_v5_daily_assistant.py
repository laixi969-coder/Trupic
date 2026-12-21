"""V5.1 Daily Business Assistant acceptance tests (C01-C07, C12, admin & isolation)."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio


class DailyAssistantV51Tests(TestCase):
    def setUp(self):
        self.c = studio.app.test_client()
        self.state = self.c.get("/api/state").json
        self.tenant = self.state["workspace"]

    def credits(self):
        return self.c.get("/api/state").json["credits"]

    def test_material_drafts_are_editable_private_and_free_for_every_format(self):
        before = self.credits()
        used = self.c.get("/api/agent").json["consultQuota"]["used"]
        result = self.c.get("/api/agent/materials/specs").json
        self.assertEqual(result["workspace"], self.tenant)
        self.assertEqual(len({s["kind"] for s in result["specs"]}), 12)
        for spec in result["specs"]:
            with self.subTest(kind=spec["kind"]):
                first, other = spec["drafts"]
                self.assertNotEqual(first, other)
                self.assertNotIn("mm", spec["shortName"])
                for copy in (first, other):
                    self.assertTrue(all(copy[key].strip() for key in ("title", "subtitle", "details")))
                    self.assertNotRegex(str(copy), r"\d+(?:\.\d+)?(?:元|折|月|日)")
                response = post(self.c, "agent/materials/quote", specKind=spec["kind"], **first)
                self.assertEqual(response.status_code, 200)
                quote = response.json
                self.assertTrue(quote["previewDataUrl"].startswith("data:image/"))
                for field, value in first.items():
                    self.assertEqual(quote["params"][field], value)
                self.assertNotIn("折", str(quote["params"]["tiers"]))
        self.assertEqual(before, self.credits())
        self.assertEqual(used, self.c.get("/api/agent").json["consultQuota"]["used"])
        self.assertEqual(self.c.get("/api/agent/materials/specs").json["recent"], [])

    def test_price_list_only_uses_matching_unambiguous_public_prices(self):
        post(self.c, "profile", name="山野茶事", industry="茶叶 / 普洱", product="熟普、生普、白茶",
             facts="熟普 38元/壶\n白茶 32元\n白茶 28元\n生普 仅周末满两壶减5元\n内部备注 99元")
        def menu(client):
            return next(s for s in client.get("/api/agent/materials/specs").json["specs"]
                        if s["kind"] == "menu")["drafts"][0]
        draft = menu(self.c)
        self.assertEqual(draft["subtitle"], "山野茶事")
        self.assertEqual(draft["details"].splitlines(), ["熟普  38元/壶", "生普", "白茶"])
        self.assertNotIn("山野茶事", str(menu(studio.app.test_client())))

    def test_material_retries_and_other_shops_can_use_the_same_request_key(self):
        from server import store
        with patch.object(store, "TRIAL_LIMIT", 0):
            second = studio.app.test_client()
            other = second.get("/api/state").json
        payloads = []
        for client in (self.c, second):
            quote = post(client, "agent/materials/quote", specKind="x_stand", title="本店周末见").json
            payloads.append(dict(quote=quote["quote"], requestKey="weekend-poster", confirmedCost=quote["cost"]))
        repeat = studio.app.test_client()
        cookie = self.c.get_cookie("trupic_workspace")
        repeat.set_cookie(cookie.key, cookie.value)
        with ThreadPoolExecutor(max_workers=3) as pool:
            tasks = [pool.submit(post, client, "agent/materials/produce", **params)
                     for client, params in ((self.c, payloads[0]), (repeat, payloads[0]), (second, payloads[1]))]
            responses = [task.result() for task in tasks]
        for response in responses:
            self.assertEqual(response.status_code, 200, response.json)
        materials = [r.json["material"] for r in responses]
        self.assertEqual(materials[0]["id"], materials[1]["id"])
        self.assertNotEqual(materials[0]["id"], materials[2]["id"])
        self.assertEqual(self.credits(), self.state["credits"] - materials[0]["cost"])
        self.assertEqual(second.get("/api/state").json["credits"], other["credits"] - materials[2]["cost"])
        self.assertEqual(second.get(materials[0]["pdfUrl"]).status_code, 404)

    def test_role_home_changes_first_action_and_keeps_local_actions_free(self):
        before = self.c.get("/api/agent").json
        self.assertIsNone(before["homeGuide"])
        credits = self.credits()
        for role, label, tabs in (
            ("store_owner", "老板", ["新客到店", "老客复购", "发圈获客"]),
            ("staff_sales", "店员", ["讲产品", "新客到店", "老客复购"]),
            ("solo_advisor", "独立创作者", [None] * 3),
        ):
            with self.subTest(role=role):
                saved = post(self.c, "agent/profile/quick", industry="茶叶 / 普洱", businessRole=role).json
                self.assertEqual(saved["homeGuide"]["role"], label)
                home = self.c.get("/api/agent").json
                self.assertEqual(home["homeGuide"], saved["homeGuide"])
                recs = home["recommendations"]
                self.assertEqual(recs, saved["recommendations"])
                self.assertEqual([r.get("tab") for r in recs], tabs)
                self.assertEqual(len({r["id"] for r in recs}), 3)
                self.assertTrue(all(r["copyText"] and r["useToken"] for r in recs))
                if role == "solo_advisor":
                    for r in recs:
                        self.assertEqual(r["mode"], "knowledge")
                        self.assertIn(r["title"], r["posterBrief"])
                        self.assertIn(r["copyText"], r["videoBrief"])
                elif role == "staff_sales":
                    self.assertEqual(recs[0]["copyLabel"], "复制讲解")
                    self.assertEqual(home["scenarios"][0]["id"], "knowledge")
                else:
                    self.assertEqual(recs[0]["copyLabel"], "复制邀约")
                    self.assertEqual(recs[0]["mode"], "playbook")
                refreshed = self.c.get("/api/agent?refresh=1").json
                self.assertEqual([r.get("tab") for r in refreshed["recommendations"]], tabs)
                self.assertNotEqual(refreshed["recommendations"][0]["id"], recs[0]["id"])
                self.assertEqual(before["consultQuota"], refreshed["consultQuota"])
                self.assertEqual(credits, self.credits())

    def test_home_consult_replays_specific_reply_without_consuming_again(self):
        rec = post(self.c, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="staff_sales").json["recommendations"][0]
        body = {k: rec[k] for k in ("homeKey", "homeOffset", "mode", "assetId", "query")}
        first = post(self.c, "agent/consult", requestKey="web", **body).json
        card = first["conversation"]["messages"][-1]["card"]
        self.assertEqual(card["socialPost"], rec["copyText"])
        self.assertIn("普洱", card["title"])
        self.assertEqual(card["consultUnits"], 1)
        seq = first["conversation"]["messages"][-1]["seq"]
        self.assertEqual(post(self.c, "agent/content-use", action="copy",
                              outcome="success", seq=seq, attempt=uuid.uuid4().hex).status_code, 200)
        with studio.db() as c:
            self.assertIsNotNone(c.execute("SELECT 1 FROM content_use WHERE entry='consult' AND target=?",
                                           (str(seq),)).fetchone())
        home = self.c.get("/api/agent").json
        self.assertEqual(home["recommendations"][0]["reviewConversation"], first["conversation"]["id"])
        again = post(self.c, "agent/consult", requestKey="wx", **body).json
        self.assertEqual(again["conversation"]["id"], first["conversation"]["id"])
        self.assertEqual(again["consultQuota"]["used"], 1)
        self.assertEqual(post(self.c, "agent/consult", **dict(body, query="换个问题")).status_code, 409)
        other = studio.app.test_client()
        post(other, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="staff_sales")
        self.assertEqual(post(other, "agent/consult", **body).status_code, 409)
        self.assertEqual(other.get("/api/agent").json["consultQuota"]["used"], 0)

    def test_home_knowledge_explains_post_and_groups_all_priced_actions(self):
        post(self.c, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="store_owner")
        rec = self.c.get("/api/agent?refresh=1").json["recommendations"][2]
        body = {k: rec.get(k) for k in ("homeKey", "homeOffset", "mode", "assetId", "query")}
        card = post(self.c, "agent/consult", **body).json["conversation"]["messages"][-1]["card"]
        self.assertTrue(card["fromRecommendation"])
        self.assertEqual(card["socialPost"], rec["copyText"])
        self.assertTrue(card["keyPoints"] and card["photoPairing"])
        self.assertEqual([a for group in card["convertGroups"] for a in group["actions"]], card["convertActions"])
        self.assertEqual(card["convertGroups"][-1]["label"], "话术")
        self.assertEqual(card["convertGroups"][-1]["actions"][0]["consultUnits"], 1)
        self.assertEqual(self.credits(), self.state["credits"])

    def test_first_visit_skip_is_workspace_scoped_and_switch_preserves_identity(self):
        self.assertTrue(self.c.get("/api/agent").json["needsOnboarding"])
        self.assertFalse(post(self.c, "agent/profile/skip").json["needsOnboarding"])
        self.assertFalse(self.c.get("/api/agent").json["needsOnboarding"])
        self.assertEqual(self.c.get("/api/state").json["profile"], self.state["profile"])
        other = studio.app.test_client()
        self.assertTrue(other.get("/api/agent").json["needsOnboarding"])
        data = post(other, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="staff_sales").json
        self.assertEqual(data["businessRole"], "staff_sales")
        self.assertEqual(data["recommendations"][0]["mode"], "knowledge")
        data = post(other, "agent/profile/quick", industry="奶茶 / 果饮").json
        self.assertEqual(data["businessRole"], "staff_sales")
        self.assertEqual(data["profile"]["industryTags"], ["奶茶 / 果饮"])
        post(other, "profile", industry="奶茶 / 果饮", name="测试店")
        self.assertEqual(other.get("/api/agent").json["businessRole"], "staff_sales")
        self.assertFalse(other.get("/api/agent").json["needsOnboarding"])

    def test_home_switch_does_not_reuse_another_industry_product(self):
        def choose(industry, product="", client=None):
            return post(client or self.c, "agent/profile/quick", businessRole="store_owner",
                        industry=industry, product=product).json

        choose("茶叶 / 普洱", "古树熟茶")
        next_home = choose("社区乐谱修复")
        self.assertNotIn("古树熟茶", str(next_home["recommendations"]))
        self.assertIn("社区乐谱修复", next_home["recommendations"][0]["title"])
        self.assertNotIn("古树熟茶", str(self.c.get("/api/agent").json["scenarios"]))
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(choose("茶叶 / 普洱", client=other)["product"], "")
        self.assertEqual(choose("茶叶 / 普洱")["product"], "古树熟茶")
        self.assertEqual(choose("茶叶 / 普洱")["product"], "古树熟茶")
        choose("社区乐谱修复")
        self.assertEqual(choose("茶叶 / 普洱", "新茶")["product"], "新茶")

    def test_industry_switch_does_not_wait_for_model_or_apply_a_stale_result(self):
        from server import daily_assistant as da
        started, release = Event(), Event()
        industry = "社区乐谱修复"

        def delayed(*args, **kwargs):
            started.set()
            if not release.wait(4):
                return {}, "timed out"
            return {"items": [{"kind": "science", "title": "修补谱页", "payload": {"socialPost": "乐谱修复"}}]}, "stub"

        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(da, "_industry_pool", pool), \
                patch.object(da.model, "route", return_value={"url": "local", "model": "stub"}), \
                patch.object(da.model, "ask", side_effect=delayed) as ask:
            try:
                saved = post(self.c, "agent/profile/quick", industry=industry, businessRole="staff_sales").json
                self.assertTrue(started.wait(2))
                self.assertTrue(saved["recommendations"])
                self.assertIn(industry, str(saved["recommendations"]))
                post(self.c, "agent/profile/quick", industry=industry, businessRole="staff_sales")
                switched = post(self.c, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="staff_sales").json
                self.assertEqual(switched["industry"], "茶叶 / 普洱")
                self.assertNotIn(industry, str(switched["recommendations"]))
                self.assertEqual(switched["recommendations"][0]["assetId"], "seed-tea-price-gap")
                self.assertEqual(ask.call_count, 1)
            finally:
                release.set()
                pool.shutdown(wait=True)
        self.assertEqual(self.c.get("/api/agent").json["industry"], "茶叶 / 普洱")
        with studio.db() as c:
            self.assertEqual(da.query_assets(c, self.tenant, industry), [])

    def test_new_industry_background_assets_appear_on_refresh_in_same_workspace_only(self):
        from server import daily_assistant as da
        industry = "胶片修复工作室"
        answer = {"items": [{"kind": "science", "title": "如何收纳底片", "payload": {"socialPost": "底片分袋存放。"}}]}
        with patch.object(da.model, "route", return_value={"url": "local", "model": "stub"}), \
                patch.object(da.model, "ask", return_value=(answer, "stub")), \
                ThreadPoolExecutor(max_workers=1) as pool, patch.object(da, "_industry_pool", pool):
            saved = post(self.c, "agent/profile/quick", industry=industry, businessRole="store_owner").json
            self.assertTrue(saved["recommendations"])
        home = self.c.get("/api/agent").json
        self.assertIn("如何收纳底片", str(home["recommendations"]))
        self.assertEqual(home["consultQuota"], saved["consultQuota"])
        with studio.db() as c:
            self.assertEqual(da.query_assets(c, "other", industry), [])

    def test_industry_picker_keeps_selected_trade_and_custom_domain(self):
        from server import daily_assistant

        catalog = self.c.get("/api/agent").json["industryPresets"]
        self.assertEqual(len({row["id"] for row in catalog}), len(catalog))
        for row in catalog:
            self.assertEqual(daily_assistant.normalize_industry_key(row["label"]), row["label"])
        self.assertGreaterEqual(len({row["category"] for row in catalog}), 12)
        self.assertLess(sum(row["featured"] for row in catalog), 12)
        for alias, label in (("奶茶店", "奶茶 / 果饮"), ("补胎", "汽车维修 / 保养"), ("房产经纪人", "房产中介 / 租售")):
            self.assertIn(alias, next(row["aliases"] for row in catalog if row["label"] == label))
            self.assertEqual(daily_assistant.normalize_industry_key(alias), label)
        self.assertFalse(daily_assistant.is_insurance_context("房产经纪人"))
        self.assertEqual(daily_assistant.detect_risk_level("洗车 / 汽车美容"), "L1")
        self.assertEqual(daily_assistant.detect_risk_level("口腔 / 牙科"), "L3")
        for name in ("奶茶 / 果饮", "珐琅材料修复工作室"):
            result = post(self.c, "agent/profile/quick", industry=name, businessRole="solo_advisor")
            self.assertEqual(result.status_code, 200, result.json)
            home = self.c.get("/api/agent").json
            self.assertEqual((home["industry"], home["businessRole"]), (name, "solo_advisor"))
            self.assertFalse(any("普洱" in item["title"] for item in home["recommendations"]))

    def test_c01_zero_ai_cold_start_and_one_tap_puerh_consult(self):
        from server import daily_assistant

        home0 = self.c.get("/api/agent").json
        self.assertTrue(home0["needsOnboarding"])
        self.assertEqual(len(home0["scenarios"]), 4)
        self.assertEqual([s["shortLabel"] for s in home0["scenarios"]], ["排几天", "做科普", "做活动", "做物料"])
        for role in ("store_owner", "staff_sales", "solo_advisor"):
            scenarios = daily_assistant.build_scenarios({"businessRole": role})
            self.assertEqual(len(set(s["shortLabel"] for s in scenarios)), 4)
            self.assertEqual(scenarios[2]["shortLabel"], "找客户" if role == "solo_advisor" else "做活动")
            self.assertTrue(all(len(s["shortLabel"]) <= 3 for s in scenarios))
        self.assertTrue(len(home0["recommendations"]) >= 2)
        for r in home0["recommendations"]:
            self.assertNotIn("本店主打", r["title"])
            self.assertNotIn("我们家的东西", r.get("copyText", ""))
            self.assertTrue(r.get("preview"))
        self.assertNotIn("sales", [s["id"] for s in home0["scenarios"]])
        self.assertFalse(any(r["mode"] == "sales_coach" for r in home0["recommendations"]))

        res = post(
            self.c,
            "agent/profile/quick",
            industry="茶叶 / 普洱",
            businessRole="store_owner",
            product="云南古树熟普",
        )
        self.assertEqual(res.status_code, 200, res.json)
        data = res.json
        self.assertFalse(data["needsOnboarding"])
        self.assertEqual(data["businessRole"], "store_owner")
        self.assertEqual(len(data["recommendations"]), 3)
        self.assertTrue(any("普洱" in r["title"] for r in data["recommendations"]))

        # One-tap recommendation executes Fast Consult with zero typing and zero production credit spend
        before_credits = self.credits()
        rec = data["recommendations"][0]
        reply = post(
            self.c,
            "agent/consult",
            mode=rec["mode"],
            query=rec["query"],
            assetId=rec.get("assetId", ""),
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(reply.status_code, 200, reply.json)
        self.assertEqual(self.credits(), before_credits)
        self.assertEqual(reply.json["conversation"]["tasks"], [])
        self.assertEqual(reply.json["conversation"]["messages"][-1]["kind"], "consult")
        self.assertEqual(reply.json["consultQuota"]["used"], 1)

    def test_c02_solo_advisor_insurance_perspective_without_storefront(self):
        res = post(
            self.c,
            "agent/profile/quick",
            industry="保险经纪人",
            businessRole="solo_advisor",
            product="家庭保障规划",
        )
        self.assertEqual(res.status_code, 200, res.json)
        recs = res.json["recommendations"]
        self.assertEqual(res.json["businessRole"], "solo_advisor")
        for r in recs:
            self.assertNotIn("欢迎进店", r["title"] + r["summary"])
            self.assertNotIn("门店跳远", r["title"])
        self.assertTrue(any("保险" in r["title"] or "保单" in r["title"] or "医疗险" in r["title"] for r in recs))

    def test_c03_sales_coach_fast_consult_quota_isolation_and_limit(self):
        post(self.c, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="staff_sales")
        before_credits = self.credits()
        with patch.dict(os.environ, {"TRUPIC_CONSULT_FREE_DAILY": "2", "TRUPIC_CONSULT_PAID_DAILY": "20"}):
            r1 = post(
                self.c,
                "agent/consult",
                mode="sales_coach",
                query="顾客说网上同款普洱便宜一半怎么回",
                requestKey=uuid.uuid4().hex,
            )
            self.assertEqual(r1.status_code, 200, r1.json)
            card = r1.json["card"]
            self.assertEqual(card["mode"], "sales_coach")
            self.assertTrue(card.get("sayDirectly"))
            self.assertTrue(card.get("whyExplain"))
            self.assertTrue(card.get("followUp"))
            self.assertTrue(card.get("caution"))
            self.assertEqual(self.credits(), before_credits)
            self.assertEqual(r1.json["consultQuota"]["remaining"], 1)

            # Second consult uses last free quota
            r2 = post(
                self.c,
                "agent/consult",
                mode="sales_coach",
                query="客户嫌礼盒太贵犹豫不买怎么接话",
                conversation=r1.json["conversation"]["id"],
                requestKey=uuid.uuid4().hex,
            )
            self.assertEqual(r2.status_code, 200, r2.json)
            self.assertEqual(r2.json["consultQuota"]["remaining"], 0)

            # Third consult blocked with 429; production credits still untouched
            r3 = post(
                self.c,
                "agent/consult",
                mode="sales_coach",
                query="再给一句跟进话术",
                conversation=r1.json["conversation"]["id"],
                requestKey=uuid.uuid4().hex,
            )
            self.assertEqual(r3.status_code, 429)
            self.assertEqual(self.credits(), before_credits)

    @patch.dict(os.environ, TRUPIC_CONSULT_FREE_DAILY="1", TRUPIC_CONSULT_PAID_DAILY="2")
    def test_linked_creator_consultation_exemption_preserves_daily_usage_and_other_tenants(self):
        account = dict(login=uuid.uuid4().hex, password="creator-test")
        self.assertEqual(post(self.c, "account/register", **account).status_code, 200)
        self.assertEqual(post(self.c, "admin/login", password=studio.ADMIN).status_code, 200)

        def quota():
            return self.c.get("/api/agent").json["consultQuota"]

        initial_credits = self.credits()
        self.assertEqual(post(self.c, "agent/content-plans", days=3).status_code, 200)
        exhausted = quota()
        self.assertEqual((exhausted["limit"], exhausted["remaining"]), (1, 0))
        self.assertEqual(post(self.c, "agent/content-plans", days=3, unlimited=True).status_code, 429)
        self.assertEqual(post(self.c, "admin/creator", **account, bind=True).status_code, 200)
        self.addCleanup(post, self.c, "admin/creator", login=account["login"], bind=False)
        unlimited = quota()
        self.assertTrue(unlimited["unlimited"])
        self.assertIsNone(unlimited["limit"])
        self.assertIsNone(unlimited["remaining"])
        self.assertEqual(unlimited["used"], exhausted["used"])

        def request(path, **args):
            response = post(self.c, "agent/" + path, **args)
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(response.json["consultQuota"], unlimited)
            return response.json

        request("content-plans", days=7)
        topic = request("consult", mode="knowledge", query="普洱茶应该怎么存？", requestKey=studio.ident())
        request("consult/convert", targetKind="sales_coach", card=topic["card"], requestKey=studio.ident())
        check = request("consult", mode="sales_coach", query="发布前检查", requestKey=studio.ident())
        turn = check["conversation"]["messages"][-1]
        request("business-practice", workspace=self.tenant, seq=turn["seq"], op="audit",
                revision=0, text="周末到店试喝", channel="朋友圈")
        cid = topic["conversation"]["id"]

        def ask(text):
            result = post(self.c, f"agent/conversations/{cid}/messages", text=text, requestKey=studio.ident())
            self.assertEqual(result.status_code, 200, result.json)
            return result.json["messages"][-1]

        self.assertIn("每日咨询不限量", ask("我今天还能咨询几次？")["text"])
        self.assertIn("不限量", ask("我还有多少积分？")["text"])
        self.assertEqual(ask("顾客说价格太贵怎么回复？")["kind"], "consult")
        self.assertEqual(quota(), unlimited)
        self.assertEqual(self.credits(), initial_credits)

        # A second, subscribed merchant still has the configured paid limit.
        paid = studio.app.test_client()
        other = paid.get("/api/state").json
        with studio.db(True) as c:
            c.execute("INSERT INTO subscription VALUES(?,?,?,?,?,?)",
                      (studio.ident(), other["workspace"], "2000-01-01", "2100-01-01", 1, 0))
        for left in (1, 0):
            r = post(paid, "agent/content-plans", days=3, unlimitedConsults=True)
            self.assertEqual(r.status_code, 200, r.json)
            q = r.json["consultQuota"]
            self.assertEqual((q["tier"], q["unlimited"], q["limit"], q["remaining"]), ("paid", False, 2, left))
        self.assertEqual(post(paid, "agent/content-plans", days=3).status_code, 429)
        self.assertEqual(paid.get("/api/state").json["credits"], other["credits"])

        self.assertEqual(post(self.c, "admin/creator", login=account["login"], bind=False).status_code, 200)
        self.assertEqual(quota(), exhausted)
        self.assertIn("0 次", ask("我还有多少次咨询？")["text"])
        self.assertEqual(post(self.c, "agent/consult", mode="sales_coach", query="价格太贵怎么办").status_code, 429)
        self.assertEqual(self.credits(), initial_credits)

    def test_c04_convert_consult_card_into_quoted_production_task(self):
        post(self.c, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="store_owner")
        r = post(
            self.c,
            "agent/consult",
            mode="knowledge",
            query="为什么有的普洱几十块，有的要上千？",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(r.status_code, 200, r.json)
        cid = r.json["conversation"]["id"]
        card = r.json["card"]

        # Convert to Track B poster task
        conv = post(
            self.c,
            "agent/consult/convert",
            card=card,
            targetKind="poster",
            conversation=cid,
        )
        self.assertEqual(conv.status_code, 200, conv.json)
        tasks = conv.json["conversation"]["tasks"]
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["kind"], "poster")
        self.assertIn(tasks[0]["status"], ("waiting_copy", "quoted", "waiting_input"))

        # Convert knowledge card to staff sales script stays in Fast Consult (no new production task)
        script_res = post(
            self.c,
            "agent/consult/convert",
            card=card,
            targetKind="sales_coach",
            conversation=cid,
        )
        self.assertEqual(script_res.status_code, 200, script_res.json)
        self.assertEqual(script_res.json["card"]["mode"], "sales_coach")
        self.assertEqual(len(script_res.json["conversation"]["tasks"]), 1)

    def test_c05_l2_and_l3_compliance_guardrails_and_fictional_case_tag(self):
        # L3 Insurance: fictional case tag & compliance notice mandatory
        post(self.c, "agent/profile/quick", industry="保险经纪人", businessRole="solo_advisor")
        ins = post(
            self.c,
            "agent/consult",
            mode="knowledge",
            query="用案例解释30岁有社保为什么还要看医疗险",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(ins.status_code, 200, ins.json)
        ins_card = ins.json["card"]
        self.assertEqual(ins_card["riskLevel"], "L3")
        self.assertTrue(ins_card.get("isFictionalCase"))
        self.assertIn("虚构情景示例", ins_card["title"] + ins_card.get("socialPost", ""))
        self.assertIn("合同条款", ins_card["complianceNotice"])

        # L2 Wellness: efficacy promises sanitized, boundary reminder present
        from server import daily_assistant

        sanitized = daily_assistant.apply_compliance(
            {
                "title": "针灸一次根治肩颈痛",
                "sayDirectly": "放心，我们包治百病，不用去医院！",
                "caution": "",
            },
            risk_level="L2",
            industry="按摩 / 针灸 / 养生",
            query="顾客问按一次能根治吗",
            mode="sales_coach",
        )
        self.assertNotIn("包治", sanitized["sayDirectly"])
        self.assertNotIn("根治", sanitized["title"])
        self.assertIn("医疗疗效", sanitized["complianceNotice"])

    def test_c06_unlisted_cold_start_industry_works_smoothly(self):
        res = post(
            self.c,
            "agent/profile/quick",
            industry="电动车维修",
            businessRole="store_owner",
            product="换电瓶与上门补胎",
        )
        self.assertEqual(res.status_code, 200, res.json)
        self.assertEqual(len(res.json["recommendations"]), 3)
        self.assertTrue(any("电瓶" in r["title"] or "补胎" in r["title"] for r in res.json["recommendations"]))

        consult = post(
            self.c,
            "agent/consult",
            mode="sales_coach",
            query="顾客嫌换电瓶贵，说网购更便宜怎么回",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(consult.status_code, 200, consult.json)
        self.assertEqual(consult.json["card"]["source"], "cold_start")
        self.assertTrue(consult.json["card"]["sayDirectly"])

    def test_c07_lightweight_content_plan_zero_credit_and_single_item_convert(self):
        post(self.c, "agent/profile/quick", industry="火锅 / 餐饮", businessRole="store_owner", product="牛油老火锅")
        before_credits = self.credits()
        res = post(self.c, "agent/content-plans", days=7, openChat=True)
        self.assertEqual(res.status_code, 200, res.json)
        plan = res.json["plan"]
        cid = res.json["conversation"]["id"]
        self.assertEqual(len(plan["items"]), 7)
        self.assertEqual(self.credits(), before_credits)
        self.assertEqual(res.json["conversation"]["tasks"], [])

        # Replace day 1
        old_title = plan["items"][0]["title"]
        rep = post(self.c, f"agent/content-plans/{plan['id']}/items/0/action", action="replace")
        self.assertEqual(rep.status_code, 200, rep.json)
        self.assertNotEqual(rep.json["plan"]["items"][0]["title"], old_title)

        # Skip day 2
        sk = post(self.c, f"agent/content-plans/{plan['id']}/items/1/action", action="skip")
        self.assertEqual(sk.status_code, 200, sk.json)
        self.assertEqual(sk.json["plan"]["items"][1]["status"], "skipped")

        # Convert day 3 into Track B copy task (does not touch other days)
        conv = post(
            self.c,
            f"agent/content-plans/{plan['id']}/items/2/action",
            action="convert",
            targetKind="copy",
            conversation=cid,
        )
        self.assertEqual(conv.status_code, 200, conv.json)
        self.assertEqual(conv.json["plan"]["items"][2]["status"], "converted")
        self.assertEqual(len(conv.json["conversation"]["tasks"]), 1)
        self.assertEqual(conv.json["conversation"]["tasks"][0]["kind"], "copy")
        history = self.c.get(f"/api/agent/conversations/{cid}").json["messages"]
        saved = next(m["plan"] for m in history if m["kind"] == "content_plan")
        self.assertEqual(saved["items"], conv.json["plan"]["items"])
        self.assertEqual(saved["items"][0]["title"], rep.json["plan"]["items"][0]["title"])
        self.assertEqual(saved["items"][1]["status"], "skipped")
        self.assertEqual(saved["items"][2]["status"], "converted")

    def test_c12_implicit_preference_diversity_and_refresh_rotation(self):
        post(self.c, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="store_owner")
        # Repeatedly consult knowledge topics
        for i in range(3):
            post(
                self.c,
                "agent/consult",
                mode="knowledge",
                query=f"普洱科普问题 {i}",
                requestKey=uuid.uuid4().hex,
            )
        home0 = self.c.get("/api/agent").json
        recs0 = home0["recommendations"]
        self.assertEqual(len(recs0), 3)
        # Diversity: never locked to only one mode
        self.assertGreaterEqual(len({r["mode"] for r in recs0}), 2)

        home1 = self.c.get("/api/agent?refresh=1").json
        recs1 = home1["recommendations"]
        self.assertNotEqual([r["id"] for r in recs0], [r["id"] for r in recs1])

    def test_admin_knowledge_governance_and_tenant_isolation(self):
        # Ordinary merchant cannot access admin knowledge API
        self.assertEqual(self.c.get("/api/admin/knowledge").status_code, 403)

        # Cross-tenant content plan access is rejected
        post(self.c, "agent/profile/quick", industry="茶叶 / 普洱", businessRole="store_owner")
        plan = post(self.c, "agent/content-plans", days=3).json["plan"]
        other = studio.app.test_client()
        other.get("/api/state")
        denied = post(other, f"agent/content-plans/{plan['id']}/items/0/action", action="skip")
        self.assertEqual(denied.status_code, 404)

        # Admin can create and disable knowledge asset
        self.assertEqual(post(self.c, "admin/login", password=studio.ADMIN).status_code, 200)
        created = post(
            self.c,
            "admin/knowledge",
            industry="茶叶 / 普洱",
            kind="science",
            title="老茶头和普通熟普有什么区别？",
            payload={"painPoint": "不知道茶疙瘩是不是劣质茶", "keyPoints": ["发酵中自然结块，耐泡甜润"]},
        )
        self.assertEqual(created.status_code, 200, created.json)
        aid = created.json["item"]["id"]
        patched = self.c.patch(
            f"/api/admin/knowledge/{aid}",
            json={"reviewStatus": "disabled"},
        )
        self.assertEqual(patched.status_code, 200, patched.json)
        self.assertEqual(patched.json["item"]["reviewStatus"], "disabled")

    def test_c08_campaign_rule_confirmation_and_strict_selective_materials(self):
        post(self.c, "agent/profile/quick", industry="火锅 / 餐饮", businessRole="store_owner", product="牛油老火锅")
        play = post(
            self.c,
            "agent/consult",
            mode="playbook",
            query="最近客人少，火锅店门口跳远赢折扣怎么玩",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(play.status_code, 200, play.json)
        card = play.json["card"]
        cid = play.json["conversation"]["id"]
        camp_id = card["campaignId"]
        self.assertTrue(any(m["id"] == "floor_sticker" for m in card["selectableMaterials"]))

        # Missing discountCap or unconfirmed safety must be rejected
        bad = post(
            self.c,
            f"agent/campaigns/{camp_id}/confirm",
            title=card["title"],
            conversation=cid,
            requiresSafetyCheck=True,
            rules={"discountCap": "", "timeWindow": "周一至周四", "safetyConfirmed": False},
            selectedMaterials=["staff_script"],
        )
        self.assertEqual(bad.status_code, 400)

        # Confirm rules and check ONLY staff_script + poster (do NOT check floor_sticker or x_stand)
        before_credits = self.credits()
        ok = post(
            self.c,
            f"agent/campaigns/{camp_id}/confirm",
            title="门口立定跳远赢折扣",
            conversation=cid,
            requiresSafetyCheck=True,
            rules={
                "discountCap": "最高7.8折（仅限菜品，锅底酒水不参与）",
                "timeWindow": "周一至周四 17:00-22:00",
                "participationLimit": "每桌限挑战1次",
                "safetyConfirmed": True,
            },
            selectedMaterials=["staff_script", "poster"],
            allMaterials=[m["id"] for m in card["selectableMaterials"]],
        )
        self.assertEqual(ok.status_code, 200, ok.json)
        data = ok.json
        self.assertIsNotNone(data["staffScript"])
        self.assertTrue(data["staffScript"].get("sayDirectly"))
        self.assertIn("7.8折", data["staffScript"]["sayDirectly"])
        self.assertEqual(len(data["createdTaskIds"]), 1)
        self.assertEqual(data["materialQuotes"], [])
        self.assertIn("floor_sticker", data["skippedMaterials"])
        self.assertIn("x_stand", data["skippedMaterials"])
        # Still 0 credits spent until merchant explicitly approves poster quote
        self.assertEqual(self.credits(), before_credits)

    def test_c09_x_stand_600x1600_vector_pdf_qr_verified_and_idempotent(self):
        specs = self.c.get("/api/agent/materials/specs").json["specs"]
        self.assertTrue(any(s["kind"] == "x_stand" and s["widthMm"] == 600 and s["heightMm"] == 1600 for s in specs))

        q = post(
            self.c,
            "agent/materials/quote",
            specKind="x_stand",
            widthMm=600,
            heightMm=1600,
            title="云南古树熟普 · 到店免费品鉴",
            subtitle="买二饼送手工茶刀 · 先喝满意再买",
            details="营业时间 09:30-21:30，支持免费存茶与茶礼定制。",
            qrUrl="https://example.com/tea-tasting",
            openChat=True,
        )
        self.assertEqual(q.status_code, 200, q.json)
        qd = q.json
        cid = qd["conversation"]["id"]
        before_credits = self.credits()
        req_key = "xstand-" + uuid.uuid4().hex

        prod = post(
            self.c,
            "agent/materials/produce",
            quote=qd["quote"],
            confirmedCost=qd["cost"],
            requestKey=req_key,
            conversation=cid,
        )
        self.assertEqual(prod.status_code, 200, prod.json)
        mat = prod.json["material"]
        rep = mat["report"]
        self.assertEqual(self.credits(), before_credits - qd["cost"])
        self.assertEqual((rep["widthMm"], rep["heightMm"]), (600, 1600))
        self.assertTrue(rep["safeZonePassed"])
        self.assertTrue(rep["qrVerified"])
        self.assertIn("sRGB", rep["colorSpace"])
        self.assertNotIn("已验证CMYK", rep["colorSpace"])

        # Replay with same requestKey must NOT double charge
        replay = post(
            self.c,
            "agent/materials/produce",
            quote=qd["quote"],
            confirmedCost=qd["cost"],
            requestKey=req_key,
            conversation=cid,
        )
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json["material"]["id"], mat["id"])
        self.assertEqual(self.credits(), before_credits - qd["cost"])

        # Verify PDF binary & exact physical MediaBox (606mm x 1606mm -> 1717.80 x 4552.44 pt)
        pdf_res = self.c.get(mat["pdfUrl"])
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res.mimetype, "application/pdf")
        pdf_bytes = pdf_res.data
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
        self.assertIn(b"/MediaBox [0 0 1717.80 4552.44]", pdf_bytes)
        self.assertIn(b"/TrimBox [8.50 8.50 1709.29 4543.94]", pdf_bytes)

        # Preview & safe-zone guide PNGs work, and cross-tenant download is rejected
        self.assertEqual(self.c.get(mat["previewUrl"]).mimetype, "image/png")
        self.assertEqual(self.c.get(mat["guideUrl"]).mimetype, "image/png")
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(other.get(mat["pdfUrl"]).status_code, 404)

    def test_c10_calibrated_jump_floor_sticker_zero_mm_error(self):
        q = post(
            self.c,
            "agent/materials/quote",
            specKind="floor_sticker",
            widthMm=600,
            heightMm=2500,
            title="门口立定跳远赢火锅折扣",
            subtitle="最高7.8折（仅限菜品，锅底酒水不参与）",
            details="穿高跟鞋、饮酒后及老人儿童请勿参与。",
        )
        self.assertEqual(q.status_code, 200, q.json)
        prod = post(
            self.c,
            "agent/materials/produce",
            quote=q.json["quote"],
            confirmedCost=q.json["cost"],
            requestKey="floor-" + uuid.uuid4().hex,
        )
        self.assertEqual(prod.status_code, 200, prod.json)
        checks = prod.json["material"]["report"]["calibrationChecks"]
        self.assertEqual(len(checks), 3)
        self.assertEqual([c["measuredOffsetMm"] for c in checks], [1500.0, 1800.0, 2000.0])
        self.assertTrue(all(c["errorMm"] == 0.0 for c in checks))

    def test_c11_honest_low_dpi_warning_on_closeup_table_card(self):
        import io
        from PIL import Image

        # Upload a tiny 120x120 photo (way below 200 DPI on A5 table card)
        buf = io.BytesIO()
        Image.new("RGB", (120, 120), (180, 110, 60)).save(buf, format="PNG")
        buf.seek(0)
        up = self.c.post(
            "/api/assets",
            data={"image": (buf, "tiny.png"), "authorized": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200, up.json)
        asset_id = up.json["id"]

        q = post(
            self.c,
            "agent/materials/quote",
            specKind="table_card",
            title="招牌鲜切肥牛",
            asset=asset_id,
        )
        self.assertEqual(q.status_code, 200, q.json)
        pf = q.json["preflight"]
        self.assertFalse(pf["imageResolutionOk"])
        before = self.credits()
        rejected = post(self.c, "agent/materials/produce", quote=q.json["quote"],
                        confirmedCost=q.json["cost"], requestKey=uuid.uuid4().hex)
        self.assertEqual(rejected.status_code, 400)
        self.assertIn("清晰度", str(rejected.json))
        self.assertEqual(self.credits(), before)
        self.assertLess(pf["effectiveDpi"], 200)
        self.assertTrue(any("低于建议值" in w for w in pf["warnings"]))
        self.assertIn("sRGB", pf["colorSpace"])

    def test_p2_week_strip_credit_guide_reminders_photo_recognition_and_u02_u03(self):
        import io
        from PIL import Image

        home = self.c.get("/api/agent").json
        # 7-day solar-term / festival strip
        self.assertEqual(len(home["weekStrip"]), 7)
        self.assertTrue(home["weekStrip"][0]["isToday"])
        self.assertEqual(home["weekStrip"][0]["dayLabel"], "今天")

        # Dynamic credit guide for spoken equivalence
        guide = home["creditGuide"]
        self.assertGreater(guide["poster"], 0)
        self.assertGreater(guide["video"], 0)

        # U02: zero technical jargon in home scenarios & recommendations
        banned = ("AI", "提示词", "画幅", "DPI", "营销项目", "助理记忆", "新对话", "本店主打")
        texts = [sc["label"] for sc in home["scenarios"]] + [
            r["title"] for r in home["recommendations"]
        ]
        for txt in texts:
            for word in banned:
                self.assertNotIn(word, txt, f"Unexpected jargon '{word}' in '{txt}'")

        # U03: every paid convert action exposes cost and displays credits in label
        consult = post(
            self.c,
            "agent/consult",
            mode="knowledge",
            query="普洱为什么有几十块也有上千块",
            requestKey="u03-" + uuid.uuid4().hex,
        )
        self.assertEqual(consult.status_code, 200, consult.json)
        actions = consult.json["card"]["convertActions"]
        self.assertTrue(actions)
        for act in actions:
            self.assertIn("cost", act)
            if act["kind"] == "sales_coach":
                self.assertEqual(act["consultUnits"], 1)
                self.assertNotIn("免费", act["label"])
            elif act["cost"] > 0:
                self.assertIn(f"{act['cost']} 积分", act["label"])
            else:
                self.assertIn("免费", act["label"])

        # Opt-in daily reminder preference persistence (non-intrusive default off)
        self.assertFalse(home["reminders"]["dailyReminder"])
        pref = post(
            self.c,
            "agent/preferences",
            dailyReminder=True,
            reminderTime="09:00",
            festivalReminder=True,
        )
        self.assertEqual(pref.status_code, 200, pref.json)
        self.assertTrue(pref.json["dailyReminder"])
        self.assertEqual(pref.json["reminderTime"], "09:00")
        home_after = self.c.get("/api/agent").json
        self.assertTrue(home_after["reminders"]["dailyReminder"])

        # Photo recognition endpoint (deterministic fallback when vision model not configured)
        buf = io.BytesIO()
        Image.new("RGB", (320, 320), (95, 65, 35)).save(buf, format="PNG")
        buf.seek(0)
        up = self.c.post(
            "/api/assets",
            data={"image": (buf, "古树熟普洱饼.png"), "authorized": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200, up.json)
        recog = post(self.c, "agent/recognize-photo", asset=up.json["id"])
        self.assertEqual(recog.status_code, 200, recog.json)
        self.assertTrue(recog.json["recognized"])
        self.assertEqual(recog.json["industry"], "茶叶 / 普洱")

    def test_batch1_2_3_full_industry_routing_qr_screenshot_knowledge_card_and_tone_learning(self):
        import io
        import qrcode
        from PIL import Image

        # 1. Non-seed custom industry gets rich recommendations WITH ready-to-copy copyText & real refresh rotation
        res = post(
            self.c,
            "agent/profile/quick",
            industry="社区水果店",
            businessRole="store_owner",
            product="现切车厘子与应季柑橘",
        )
        self.assertEqual(res.status_code, 200, res.json)
        recs0 = res.json["recommendations"]
        self.assertEqual(len(recs0), 3)
        self.assertTrue(recs0[0].get("copyText"), "Custom industry lead recommendation must include copyText")
        recs1 = self.c.get("/api/agent?refresh=3").json["recommendations"]
        self.assertNotEqual([r["id"] for r in recs0], [r["id"] for r in recs1])

        # 2. Everyday colloquial free-text chat routes to FREE fast_consult (0 production credits, 0 paid tasks)
        before_credits = self.credits()
        conv = post(self.c, "agent/conversations").json
        cid = conv["id"]
        r_rain = post(
            self.c,
            f"agent/conversations/{cid}/messages",
            text="今天下雨没人进店咋办？",
            requestKey="b1-rain-" + uuid.uuid4().hex,
        )
        self.assertEqual(r_rain.status_code, 200, r_rain.json)
        self.assertEqual(self.credits(), before_credits)
        self.assertEqual(r_rain.json["tasks"], [])
        self.assertEqual(r_rain.json["messages"][-1]["kind"], "consult")

        # 3. Free-text offline material request routes straight to physical material_quote with free preview
        r_mat_chat = post(
            self.c,
            f"agent/conversations/{cid}/messages",
            text="给我做个门口X展架宣传车厘子试吃",
            requestKey="b1-xstand-" + uuid.uuid4().hex,
        )
        self.assertEqual(r_mat_chat.status_code, 200, r_mat_chat.json)
        mat_msg = r_mat_chat.json["messages"][-1]
        self.assertEqual(mat_msg["kind"], "material_quote")
        self.assertTrue(mat_msg["quote"].get("previewDataUrl", "").startswith("data:image/jpeg;base64,"))
        self.assertEqual(self.credits(), before_credits)

        # 4. Tweak with previousText genuinely rewrites original text & trains silent tone preference
        orig = "您这个担心很正常，买车厘子谁都想把钱花在明处。咱们家贵就贵在每天清晨冷链直采、坏果包退，您先尝两颗满意再称，后续有问题随时找我处理，图的就是踏实省心。"
        tw1 = post(
            self.c,
            "agent/consult",
            mode="sales_coach",
            query="改短一点",
            previousText=orig,
            tweakKind="shorter",
            conversation=cid,
            requestKey="tw1-" + uuid.uuid4().hex,
        )
        self.assertEqual(tw1.status_code, 200, tw1.json)
        rewritten = tw1.json["card"]["sayDirectly"]
        self.assertNotEqual(rewritten, orig)
        self.assertLess(len(rewritten), len(orig))

        # Second shorter tweak crosses threshold -> next consult quietly learns habit
        post(
            self.c,
            "agent/consult",
            mode="sales_coach",
            query="再短一点",
            previousText=orig,
            tweakKind="shorter",
            conversation=cid,
            requestKey="tw2-" + uuid.uuid4().hex,
        )
        next_c = post(
            self.c,
            "agent/consult",
            mode="knowledge",
            query="车厘子JJ和JJJ有什么区别",
            conversation=cid,
            requestKey="tw3-" + uuid.uuid4().hex,
        )
        self.assertEqual(next_c.status_code, 200, next_c.json)
        self.assertIn("简短", next_c.json["card"].get("learnedHabitHint", ""))
        self.assertTrue(len(next_c.json["card"].get("photoPairing", [])) >= 2)

        # 5. Story-driven 3:4 Knowledge visual generation (legacy alias normalizes cleanly)
        kc_res = post(
            self.c,
            "agent/consult/convert",
            card=next_c.json["card"],
            targetKind="story_single",
            theme="film",
            conversation=cid,
        )
        self.assertEqual(kc_res.status_code, 200, kc_res.json)
        self.assertEqual(self.credits(), before_credits)
        kc = kc_res.json["knowledgeCard"]
        self.assertEqual(kc["format"], "story_single")
        self.assertEqual(kc["theme"], "film")
        img_resp = self.c.get(kc["imageUrl"])
        self.assertEqual(img_resp.status_code, 200)
        self.assertEqual(img_resp.mimetype, "image/png")
        with Image.open(io.BytesIO(img_resp.data)) as im:
            self.assertEqual(im.size, (900, 1200))
        img_resp.close()

        # 6. Screenshot Reply: upload WeChat chat screenshot -> 3 copy-ready reply styles, 0 production credits
        sbuf = io.BytesIO()
        Image.new("RGB", (360, 640), (242, 242, 242)).save(sbuf, format="PNG")
        sbuf.seek(0)
        up_s = self.c.post(
            "/api/assets",
            data={"image": (sbuf, "wechat_chat.png"), "authorized": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(up_s.status_code, 200)
        sr = post(
            self.c,
            "agent/consult/screenshot",
            reviewedScreenshot=True, asset=up_s.json["id"],
            note="顾客截图说拼多多只要一半价钱",
            conversation=cid,
            requestKey="scr-" + uuid.uuid4().hex,
        )
        self.assertEqual(sr.status_code, 200, sr.json)
        self.assertEqual(self.credits(), before_credits)
        scard = sr.json["card"]
        self.assertEqual(scard["mode"], "screenshot_reply")
        self.assertEqual(len(scard["replies"]), 3)

        # 7. QR screenshot upload decode + 3 visual styles quote preview (free) -> produce PDF with vector QR
        qr_img = qrcode.make("https://trupic.example.com/fruit-vip").convert("RGB")
        qbuf = io.BytesIO()
        qr_img.save(qbuf, format="PNG")
        qbuf.seek(0)
        up_qr = self.c.post(
            "/api/assets",
            data={"image": (qbuf, "shop_qr.png"), "authorized": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(up_qr.status_code, 200)
        dec = post(self.c, "agent/materials/decode-qr", asset=up_qr.json["id"])
        self.assertEqual(dec.status_code, 200, dec.json)
        self.assertTrue(dec.json["decoded"])
        self.assertEqual(dec.json["url"], "https://trupic.example.com/fruit-vip")

        q_promo = post(
            self.c,
            "agent/materials/quote",
            specKind="x_stand",
            style="promo_bright",
            title="智利车厘子免费试吃",
            subtitle="满 100 立减 20 元",
            qrAsset=up_qr.json["id"],
        )
        q_paper = post(
            self.c,
            "agent/materials/quote",
            specKind="x_stand",
            style="clean_paper",
            title="智利车厘子免费试吃",
            subtitle="满 100 立减 20 元",
            qrAsset=up_qr.json["id"],
        )
        self.assertEqual(q_promo.status_code, 200)
        self.assertEqual(q_paper.status_code, 200)
        self.assertNotEqual(q_promo.json["previewDataUrl"], q_paper.json["previewDataUrl"])
        self.assertEqual(q_promo.json["preflight"]["qrUrl"], "https://trupic.example.com/fruit-vip")

        # 8. Silent signal endpoint works without friction
        sig = post(self.c, "agent/signals", signalType="copy", kind="knowledge")
        self.assertEqual(sig.status_code, 200)
        self.assertTrue(sig.json["ok"])

    def test_concise_knowledge_copy_and_plain_language_playbooks(self):
        from server import daily_assistant as da

        # 1. All built-in seed knowledge posts & sales scripts stay concise
        for item in da.SEED_ASSETS:
            p = item["payload"]
            if item["kind"] in ("science", "fictional_case"):
                cap = 75 if p.get("isFictionalCase") else 60
                self.assertLessEqual(len(p["socialPost"]), cap, f"{item['id']} socialPost too long: {p['socialPost']}")
                self.assertTrue(p["socialPost"].strip())
            if item["kind"] == "sales_script":
                self.assertLessEqual(len(p["sayDirectly"]), 60, f"{item['id']} sayDirectly too long")

        # 2. All 206 built-in 105-industry catalog topics have crisp Moments posts (<= 48 chars, avg < 40)
        with studio.db() as db:
            rows = db.execute("SELECT id, payload FROM knowledge_asset WHERE id LIKE 'topic-%'").fetchall()
            self.assertGreaterEqual(len(rows), 200)
            lengths = []
            for r in rows:
                sp = da.json.loads(r["payload"])["socialPost"]
                lengths.append(len(sp))
                self.assertLessEqual(len(sp), 48, f"{r['id']} socialPost too long ({len(sp)}): {sp}")
            self.assertLess(sum(lengths) / len(lengths), 40)

        # 2b. Learned "softer" habit must NOT wrap knowledge posts in long boilerplate filler
        for i in range(2):
            post(
                self.c,
                "agent/consult",
                mode="knowledge",
                query="说软一点",
                previousText="挑东西记住看细节。",
                tweakKind="softer",
                requestKey=f"soft-{i}-" + uuid.uuid4().hex,
            )
        post(self.c, "agent/profile/quick", industry="早教 / 托育", businessRole="store_owner")
        handover = post(
            self.c,
            "agent/consult",
            mode="knowledge",
            query="托育交接时，怎样说明孩子当天的情况？",
            assetId="topic-early_ed-handover",
            requestKey="handover-" + uuid.uuid4().hex,
        )
        self.assertEqual(handover.status_code, 200, handover.json)
        h_post = handover.json["card"]["socialPost"]
        self.assertLessEqual(len(h_post), 48, h_post)
        self.assertNotIn("分享一点小经验", h_post)
        self.assertNotIn("不买聊聊也行", h_post)
        self.assertFalse(handover.json["card"].get("sourceCaption"), "Editorial topics should not show self-attribution")
        from server import knowledge_visuals as kv
        self.assertEqual(kv.card_content({"title": "测试", "keyPoints": ["要点"], "sourceCaption": "TruPic 行业实务整理"})["notice"], "")

        # 3. Cold-start recommendations stay concise
        for role in ("store_owner", "solo_advisor"):
            recs = da._cold_start_recommendations("烘焙甜品", role, "现烤蛋挞")
            for rec in recs:
                if rec.get("copyText"):
                    cap = 68 if "虚构情景" in rec["copyText"] else 62
                    self.assertLessEqual(len(rec["copyText"]), cap, f"{rec['id']} copyText too long")

        # 4. Verbose model output for knowledge mode gets trimmed cleanly on sentence boundaries
        verbose_model = {
            "title": "怎么挑车厘子",
            "headline": "挑车厘子记住这 3 点",
            "painPoint": "车厘子果梗发黑是不是不新鲜？",
            "keyPoints": [
                "先看果梗翠绿饱满，发黑干瘪的多半放久了，买回去容易发软变味不耐存。",
                "摸果皮紧实发亮有弹性，轻按不软塌才够脆甜。",
                "按自己吃法选果径，自吃看鲜度比盲目追大号更划算。",
            ],
            "socialPost": (
                "很多顾客买车厘子只盯着果子大不大，其实新鲜度更关键。挑的时候先看果梗绿不绿，再摸果皮硬不硬挺有光泽。"
                "另外不要盲目追求最贵的超大果，日常自己吃选鲜度高、果肉脆甜的性价比高得多，拿回家放冰箱冷藏两三天口感也很好，有不懂的随时来店里问我。"
            ),
            "audienceAngle": "实用避坑",
            "isFictionalCase": False,
        }
        with patch.object(da, "_try_model_consult", return_value=verbose_model):
            res = post(
                self.c,
                "agent/consult",
                mode="knowledge",
                query="怎么挑车厘子不踩坑",
                requestKey="concise-" + uuid.uuid4().hex,
            )
            self.assertEqual(res.status_code, 200, res.json)
            card = res.json["card"]
            self.assertLessEqual(len(card["socialPost"]), 52, card["socialPost"])
            self.assertTrue(card["socialPost"].endswith(("。", "！", "？")))
            for pt in card["keyPoints"]:
                self.assertLessEqual(len(pt), 32, pt)

        # 5. Playbooks use plain language (no marketing jargon) and balanced length (not too long, not too short)
        jargon = ("赋能", "闭环", "沉淀", "二次传播", "客单价", "现金耗材", "低门槛互动", "结构化清单", "核定", "脱敏保存")
        playbook_cases = [
            ("茶叶 / 普洱", "store_owner", "熟普", "进店盲喝猜生熟"),
            ("按摩 / 针灸 / 养生", "store_owner", "肩颈放松", "老客带新朋友"),
            ("火锅 / 餐饮", "store_owner", "老火锅", "门口跳远赢折扣"),
            ("保险经纪人", "solo_advisor", "家庭保单", "帮好友理清家庭保单"),
            ("服装店", "store_owner", "春夏外套", "最近店里新客少，推荐一个拉新小活动"),
            ("服装店", "store_owner", "春夏外套", "想让老顾客常回来，推荐回头客活动"),
            ("服装店", "store_owner", "春夏外套", "想让老客带朋友来店里，推荐老带新活动"),
            ("服装店", "store_owner", "春夏外套", "有些货想尽快卖掉，推荐清库存小活动"),
            ("服装店", "store_owner", "春夏外套", "最近要过节，推荐应景门店小活动"),
            ("财税顾问", "solo_advisor", "财税咨询", "想让老客户帮忙介绍朋友"),
            ("财税顾问", "solo_advisor", "财税咨询", "很久没联系的老客户怎么自然联系"),
            ("财税顾问", "solo_advisor", "财税咨询", "想办一场小型分享会"),
        ]
        for ind, role, prod, q in playbook_cases:
            post(self.c, "agent/profile/quick", industry=ind, businessRole=role, product=prod)
            r = post(self.c, "agent/consult", mode="playbook", query=q, requestKey="pb-" + uuid.uuid4().hex)
            self.assertEqual(r.status_code, 200, r.json)
            pb = r.json["card"]
            self.assertEqual(pb["mode"], "playbook")
            hl = pb.get("highlight", "")
            steps = pb.get("steps") or []
            cost = pb.get("costEstimate", "")
            safety = pb.get("safetyAndCompliance", "")
            self.assertTrue(22 <= len(hl) <= 60, f"highlight length out of range ({len(hl)}): {hl}")
            self.assertEqual(len(steps), 3, f"expected 3 steps for {q}")
            for st in steps:
                self.assertTrue(20 <= len(st) <= 55, f"step length out of range ({len(st)}): {st}")
            self.assertTrue(18 <= len(cost) <= 55, f"costEstimate length out of range ({len(cost)}): {cost}")
            self.assertTrue(18 <= len(safety) <= 55, f"safetyAndCompliance length out of range ({len(safety)}): {safety}")
            full_text = " ".join([pb.get("title", ""), hl, *steps, cost, safety])
            for word in jargon:
                self.assertNotIn(word, full_text, f"Jargon '{word}' found in playbook: {full_text}")

        # 6. seed_assets upgrades version 1 rows while respecting admin disabled & edited rows
        with studio.db() as db:
            db.execute("SAVEPOINT seed_upgrade_test")
            try:
                db.execute(
                    "UPDATE knowledge_asset SET payload=?, version=1 WHERE id='seed-tea-price-gap'",
                    ('{"socialPost":"旧版超长配文"}',),
                )
                db.execute(
                    "UPDATE knowledge_asset SET payload=?, version=? WHERE id='seed-hotpot-broth'",
                    ('{"socialPost":"管理员自定义保留"}', da.SEED_VERSION),
                )
                da.seed_assets(db)
                upgraded = da.json.loads(
                    db.execute("SELECT payload FROM knowledge_asset WHERE id='seed-tea-price-gap'").fetchone()[0]
                )
                preserved = da.json.loads(
                    db.execute("SELECT payload FROM knowledge_asset WHERE id='seed-hotpot-broth'").fetchone()[0]
                )
                self.assertNotEqual(upgraded["socialPost"], "旧版超长配文")
                self.assertEqual(preserved["socialPost"], "管理员自定义保留")
            finally:
                db.execute("ROLLBACK TO seed_upgrade_test")
                db.execute("RELEASE seed_upgrade_test")



