"""Cross-turn discovery and release of shop-specific content through merchant endpoints."""
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from test_workflows import post, studio

CHAT = "我以前在裁缝铺改裤子。我这人话不多。我宁愿少卖一件，也要让客人抬手试袖长。"
A = "我让客人坐下再量裤脚，因为我怕坐下露出脚踝"
B = "我拿衬衫到窗边比颜色，因为我怕暖灯把白色照黄"
C = "我让客人背上通勤包再试大衣，因为我怕肩膀勒得慌"


class OwnerMonth(TestCase):
    def setUp(self):
        self.enterContext(patch("server.model.route", return_value=dict(provider="local-rules", url="", model="")))
        self.client = studio.app.test_client()
        self.client.get("/api/state")
        self.send("agent/profile/quick", industry="服装 / 鞋包", businessRole="store_owner", product="通勤女装")

    def send(self, endpoint, **body):
        result = post(self.client, endpoint, **body)
        self.assertEqual(result.status_code, 200, str(result.json)[:250])
        return result.json

    def get(self, endpoint="agent"):
        return self.client.get("/api/"+endpoint).json

    def say(self, text):
        cid = self.send("agent/conversations")["id"]
        return self.send("agent/conversations/"+cid+"/messages", text=text, requestKey=uuid4().hex)

    def ask(self, query="今天发啥", mode="knowledge"):
        return self.send("agent/consult", query=query, mode=mode, requestKey=uuid4().hex)

    def accept(self, conversation):
        candidates = [m for m in conversation["candidates"] if m.get("shopHabit")]
        for m in candidates:
            self.send("agent/memory/"+m["id"]+"/confirm", version=m["version"])
        return candidates

    def actions(self, *texts):
        for text in texts:
            conv = self.ask("今天店里发生了什么：" + text)["conversation"]
            self.assertEqual(len(self.accept(conv)), 1)

    def test_chat_profile_replays_refusal_and_private_sources(self):
        offer = self.say(CHAT)
        self.assertEqual(self.get()["shopHabits"], [])
        candidates = self.accept(offer)
        self.assertCountEqual([m["dimension"] for m in candidates], ["经历", "性格", "主张"])
        for query in (CHAT, "顾客说我以前在超市收银。", "我以前开过花店。别记。",
                      "我以前干过设计。电话是13912345678。", "我以前在外地干过。只这次，别发。"):
            self.assertFalse(any(r.get("shopHabit") for r in self.say(query)["candidates"]))
        self.actions(A, B)
        self.assertEqual(len(self.get()["shopHabits"]), 5)
        plan = self.send("agent/content-plans", days=30, openChat=True)["plan"]
        texts = [i["brief"] for i in plan["items"]]
        self.assertEqual(len({r["title"] for r in plan["items"]}), 30)
        self.assertEqual(sum("裁缝铺" in t for t in texts), 1)
        self.assertEqual(sum("少卖一件" in t for t in texts), 1)
        self.assertNotIn("话不多", str(texts))
        self.assertNotEqual(self.ask()["card"]["shopRef"], self.ask()["card"]["shopRef"])
        self.assertNotIn("shopRef", str(self.send("agent/content-plans", days=3, focus="只讲商品")))

    def test_specific_feedback_and_review_totals(self):
        self.actions(A, B)
        review = self.ask("分段复盘，咨询30人，到店18人，成交6单。今天"+C, "playbook")
        found, = self.accept(review["conversation"])
        self.assertNotRegex(found["value"], "30|咨询|成交")
        path = "agent/business-todos"
        board = self.get(path)
        target = next(n for n in board["habitOptions"] if "衬衫" in n["label"])
        self.assertNotEqual(target["ref"], board["habitRef"])
        self.send(path, workspace=board["workspace"], title="来店转述", requestKey=uuid4().hex,
                  due=board["clock"], contact="待确认", stage="经营复盘", status="已完成",
                  outcome="", reason="朋友提到窗边比颜色", reason_ref=target["ref"])
        daily = self.ask()["card"]
        self.assertTrue(daily["feedbackUsed"])
        self.assertEqual(daily["shopRef"], target["ref"])
        self.assertNotIn("朋友", str(daily))
        self.assertEqual(self.send("agent/content-plans", days=7)["plan"]["items"][0]["shopRef"], target["ref"])

    def test_completed_review_rechecks_original_and_never_quotes_private_details(self):
        self.actions(A)
        path = "agent/business-todos"
        board = self.get(path)
        args = dict(workspace=board["workspace"], title="不可公开的标题", requestKey=uuid4().hex,
                    due=board["clock"], contact="待确认", stage="经营复盘", status="已完成",
                    outcome="成交6单。今天"+B)
        self.send(path, **args)
        offered = self.ask()
        self.assertNotRegex(str(offered["card"]), "不可公开|成交")
        note, = self.accept(offered["conversation"])
        self.assertIn("衬衫", note["value"])
        saved = self.get(path)["recent"][0]
        self.send(path, **dict(args, id=saved["id"], revision=saved["revision"], outcome="已经纠正"))
        self.assertNotIn("衬衫", str(self.send("agent/content-plans", days=7)["plan"]))
        self.assertEqual(len(self.get(path)["habitOptions"]), 1)

    def test_pair_requires_both_live_sources_and_independent_revoke(self):
        self.actions(A, B, C)
        plan = self.send("agent/content-plans", days=30)["plan"]
        item = next(i for i in plan["items"] if i.get("alsoRef"))
        endpoint = f"agent/content-plans/{plan['id']}/items/{item['day']-1}/action"
        mid, version = item["alsoRef"].split(":")
        self.send("agent/memory/"+mid+"/edit", version=int(version), active=False)
        self.assertEqual(post(self.client, endpoint, action="convert", targetKind="poster").status_code, 409)
        new = self.send(endpoint, action="replace")["plan"]["items"][item["day"]-1]
        self.assertNotIn(mid, str(new))
        self.assertEqual(len([n for n in self.get()["shopHabits"] if n["active"]]), 2)
        self.assertEqual(self.get("state")["credits"], 120)

    def test_generated_copy_must_be_grounded_unique_and_persisted(self):
        self.actions(A, B, C)
        text = "穿着它上班，站着照镜子才几分钟？坐下再量裤脚，看看脚踝露了多少。"
        fake = dict(posts=[dict(title="坐下才知道的裤长", body=text),
                           dict(title="衬衫免费送", body="衬衫到窗边看颜色，保证不会发黄。"),
                           dict(title="大衣", body=text)])
        quota = self.get()["consultQuota"]["used"]
        with patch("server.model.engine_name", return_value="test"), patch("server.model.ask", return_value=(fake,"test")):
            plan = self.send("agent/content-plans", days=3, openChat=True)["plan"]
        first, second, third = plan["items"]
        self.assertEqual(first["brief"], text)
        self.assertNotRegex(str([second, third]), "免费|保证|裤脚")
        self.assertEqual(self.get("agent/content-plans")["plans"][0]["items"], plan["items"])
        self.assertEqual(self.get()["consultQuota"]["used"], quota+1)
        self.assertEqual(self.ask()["card"]["socialPost"], text)
        self.assertEqual(self.get("state")["credits"], 120)

    def test_dismissal_and_industry_scope(self):
        candidate, = self.say("我以前在裁缝铺改裤子。")["candidates"]
        self.send("agent/memory/"+candidate["id"]+"/dismiss", version=candidate["version"])
        self.assertFalse(any(m.get("shopHabit") for m in self.say("我以前在裁缝铺改裤子。")["candidates"]))
        other, = self.say("我这人话不多。")["candidates"]
        self.send("agent/profile/quick", industry="摄影", businessRole="store_owner", product="写真")
        self.assertEqual(post(self.client,"agent/memory/"+other["id"]+"/confirm",version=other["version"]).status_code,409)
        self.assertFalse(self.get()["shopHabits"])


    def test_manual_additions_and_followup_for_a_second_candidate(self):
        self.send("agent/memory", name="本店特色", value=A)
        self.send("agent/memory", name="本店特色", value=B)
        self.assertEqual(len(self.get()["shopHabits"]),2)
        offered = self.ask("今天店里发生了什么：我让客人背上通勤包再试大衣")["conversation"]
        candidate, = offered["candidates"]
        follow = self.send("agent/conversations/"+offered["id"]+"/messages", text="因为我怕肩膀勒得慌", requestKey=uuid4().hex)
        refined, = self.accept(follow)
        self.assertEqual(refined["id"], candidate["id"])
        self.assertIn("勒得慌",refined["value"])
        self.assertEqual(len(self.get()["shopHabits"]),3)

    def test_provider_failure_skip_and_repeated_opening(self):
        self.actions(A, B)
        with patch("server.model.engine_name", return_value="test"), patch("server.model.ask", side_effect=TimeoutError):
            plan = self.send("agent/content-plans",days=30)["plan"]
        self.assertEqual(len(plan["items"]),30)
        pair = next(r for r in plan["items"] if "和第" in r.get("reviewHint",""))
        self.assertNotIn("换题",pair["socialPost"])
        url = "agent/content-plans/"+plan["id"]+f"/items/{pair['day']-1}/action"
        skipped = self.send(url,action="skip")["plan"]["items"][pair["day"]-1]
        self.assertNotIn("reviewHint",skipped)
        self.assertEqual(skipped["status"],"skipped")

    def test_checking_something_never_proves_an_outcome(self):
        self.send("agent/profile/quick", industry="企业软件", product="收银", businessRole="store_owner")
        self.actions("我把两种商品的相似条码放在一起试扫，因为我怕拿错货")
        fake = dict(posts=[
            dict(title="试扫相似条码", body="相似条码放一起扫，扫码就准。"),
            dict(title="条码试扫", body="把相似条码放在一起试扫。顾客都说效果很好。"),
            dict(title="相似条码", body="我把相似条码放在一起试扫，心里一松。"),
        ])
        with patch("server.model.engine_name", return_value="test"), patch("server.model.ask", return_value=(fake,"test")):
            rows = self.send("agent/content-plans", days=3)["plan"]["items"]
        self.assertNotRegex(str(rows), "扫码就准|顾客都说|心里一松")
        self.assertIn("试扫", rows[0]["brief"])


    def test_independent_observations_across_the_industry_catalog(self):
        from test_owner_discovery import PRESETS, SAMPLES

        self.assertCountEqual([r[0] for r in SAMPLES], PRESETS.keys())
        for key, product, original in SAMPLES:
            with self.subTest(industry=key):
                self.client = studio.app.test_client()
                self.get("state")
                preset = PRESETS[key]
                self.send("agent/profile/quick", industry=preset["label"], businessRole=preset["defaultRole"],
                          product=product)
                self.actions(original, "我先把来访路线标在空白纸上，因为我怕来访时走错入口")
                a, b = self.get()["shopHabits"]
                self.assertNotEqual(a["id"], b["id"])
                plan = self.send("agent/content-plans", days=3)["plan"]["items"]
                if plan[0]["riskLevel"] == "L1":
                    self.assertEqual(len({r["shopRef"] for r in plan}),2)
                else:
                    self.assertNotIn("shopRef", str(plan))
