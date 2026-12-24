"""Isolated merchant outcomes through the production HTTP entry points."""
import datetime as dt
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from test_workflows import post, studio
from server.store import beijing_today

ACTION = "会按人数帮顾客划掉多点的菜"
EVENT = "今天店里发生了什么：今天我按人数帮顾客划掉了两道菜"


class ShopStories(TestCase):
    def setUp(self):
        self.enterContext(patch("server.model.route", return_value=dict(provider="local-rules", url="", model="")))
        self.a = self.shop()

    def shop(self):
        client = studio.app.test_client()
        client.get("/api/state")
        self.send(client, "agent/profile/quick", industry="火锅", product="牛肉火锅", businessRole="store_owner")
        return client

    def send(self, client, path, **values):
        res = post(client, path, **values)
        self.assertEqual(res.status_code, 200, str(res.json)[:250])
        return res.json

    def ask(self, text="今天发啥", client=None, **values):
        return self.send(client or self.a, "agent/consult", query=text, mode="knowledge",
                         requestKey=uuid4().hex, **values)

    def chat(self, query, cid=None, key=None):
        cid = cid or self.send(self.a, "agent/conversations")["id"]
        return self.send(self.a, f"agent/conversations/{cid}/messages", text=query, requestKey=key or uuid4().hex)

    def remember(self, **extra):
        return self.send(self.a, "agent/memory", name="本店特色", value=ACTION, **extra)["id"]

    def test_owner_decision_replay_four_followups_and_direct_order(self):
        for answer, topic in [("客流少","reach"), ("问了不买","conversion"), ("老客不回头","retention"), ("卖了不赚钱","profit")]:
            chat = self.chat("该不该打折？")
            card = chat["messages"][-1]["card"]
            self.assertEqual(card["consultUnits"], 0)
            self.assertEqual(card["sayDirectly"].count("？"), 1)
            key = uuid4().hex
            direct = self.chat(answer, chat["id"], key)
            reply = direct["messages"][-1]["card"]
            self.assertEqual(reply["operating"]["topic"], topic)
            self.assertIn("海报", reply["sayDirectly"])
            self.assertEqual(self.chat(answer, chat["id"], key)["messages"], direct["messages"])
        self.assertEqual(self.a.get("/api/agent").json["consultQuota"]["used"], 4)
        trial = self.ask("为什么没人来？")["card"]["sayDirectly"]
        self.assertIn("锅底", trial)
        self.assertIn("停下来", trial)
        self.remember()
        chat = self.chat("只做一张八折海报，限周二午市堂食")
        self.assertEqual(chat["messages"][-1]["kind"], "task")
        self.assertIn("八折", str(chat["tasks"]))
        self.assertNotIn("划掉", str(chat["tasks"]))

    def test_event_is_not_a_promise_and_confirm_is_versioned(self):
        event = self.ask(EVENT + "，我怕浪费，不想露脸")
        card = event["card"]
        self.assertIn("两道菜", card["socialPost"])
        self.assertIn("怕浪费", card["socialPost"])
        self.assertNotRegex(card["socialPost"], "每次|都会|来吃火锅")
        self.assertIn("手", card["shot"])
        self.assertNotIn("划掉", self.ask()["card"]["socialPost"])
        candidate = event["conversation"]["candidates"][0]
        self.assertFalse(candidate["active"])
        endpoint = "agent/memory/" + candidate["id"]
        self.send(self.a, endpoint+"/confirm", version=candidate["version"])
        self.assertIn("划掉", self.ask()["card"]["socialPost"])
        self.assertEqual(post(self.a, endpoint+"/edit", active=False, version=1).status_code, 409)
        self.send(self.a, endpoint+"/edit", value="按人数提醒菜量，不替客人划菜", version=2)
        corrected = self.ask()["card"]["socialPost"]
        self.assertIn("菜量", corrected)
        self.assertNotIn("划", corrected)
        self.send(self.a, endpoint+"/edit", version=3, active=False)
        self.assertEqual(post(self.a, endpoint+"/confirm").status_code, 409)
        self.assertEqual(self.ask()["card"]["storyKind"], "product")

    def test_owner_supplies_voice_and_motive_only_after_confirming(self):
        result = self.ask(EVENT + "，我说话直，我宁愿少卖一道菜")
        proposal = result["conversation"]["candidates"][0]
        self.assertIn("我说话直", proposal["value"])
        self.assertNotIn("少卖", self.ask()["card"]["socialPost"])
        self.send(self.a, "agent/memory/"+proposal["id"]+"/confirm", version=proposal["version"])
        today = self.ask()["card"]["socialPost"]
        self.assertIn("说句实在话", today)
        self.assertIn("宁愿少卖一道菜", today)
        self.assertNotIn("两道菜", today)

    def test_refusals_unverified_material_and_one_off_events(self):
        for suffix in ["，这次别记", "，仅这次", "，第一次破例"]:
            result = self.ask(EVENT+suffix)
            self.assertEqual(result["conversation"]["candidates"], [])
            self.assertNotIn("shopRef", result["card"])
        for prefix in ["模拟对练", "听说", "微信私聊", "准备试", "成本五十", "顾客说", "别家"]:
            reply = self.ask(EVENT.replace("今天我", prefix))
            self.assertNotIn("socialPost", reply["card"])
            self.assertEqual(reply["card"]["consultUnits"], 0)
            self.assertEqual(reply["conversation"]["candidates"], [])
        chat = self.chat(EVENT)
        candidate = chat["candidates"][0]
        self.send(self.a, "agent/memory/"+candidate["id"]+"/dismiss", version=candidate["version"])
        self.assertNotIn("划掉", str(self.send(self.a, "agent/content-plans", days=7)))

    def test_two_merchants_plans_reopen_replace_and_explicit_override(self):
        b = self.shop()
        self.remember()
        self.assertIn("划掉", self.ask()["card"]["socialPost"])
        self.assertIn("菜单", self.ask(client=b)["card"]["socialPost"])
        self.assertNotIn("划掉", str(self.send(b, "agent/content-plans", days=7)))
        for days in (3,7,30):
            plan = self.send(self.a, "agent/content-plans", days=days, openChat=True)
            items = plan["plan"]["items"]
            for field in ["title","socialPost","photoTip"]:
                self.assertEqual(len({i[field] for i in items}), days)
            self.assertTrue(all("shopRef" in i and "手" in i["photoTip"] for i in items))
        pid, cid = plan["plan"]["id"], plan["conversation"]["id"]
        path = "agent/content-plans/"+pid+"/items/"
        updated = self.send(self.a, path+"0/action", action="replace")["plan"]["items"]
        self.assertNotIn(updated[0]["title"], {i["title"] for i in items})
        conv = self.send(self.a, path+"2/action", action="convert", targetKind="video", conversation=cid)
        self.assertIn(items[2]["socialPost"], str(conv["conversation"]["tasks"]))
        saved = self.a.get("/api/agent/conversations/"+cid).json
        self.assertEqual(next(m["plan"] for m in saved["messages"] if m["kind"] == "content_plan")["items"][0], updated[0])
        other = self.send(self.a, "agent/content-plans", days=3, focus="临时改成只讲菜单，今天不帮划菜")
        self.assertNotIn("shopRef", str(other))

    def test_only_verified_source_converts_and_old_version_fails_without_charge(self):
        mid = self.remember()
        daily = self.ask()
        payload = dict(card=dict(daily["card"], socialPost="模拟对练，内部成本",shot="客户电话"),
                       conversation=daily["conversation"]["id"])
        path = "agent/consult/convert"
        staff = self.send(self.a, path, **payload, targetKind="sales_coach")
        self.assertIn("几位", staff["card"]["sayDirectly"])
        self.assertIn("划掉", staff["card"]["sayDirectly"])
        for target in ("poster","video"):
            tasks = self.send(self.a, path, **payload, targetKind=target)["conversation"]["tasks"]
            self.assertIn("划掉", str(tasks))
            self.assertNotRegex(str(tasks), "模拟对练|内部成本|客户电话|顾客可能在意")
            if target == "poster":
                self.assertEqual(tasks[-1]["options"][0]["body"], daily["card"]["socialPost"])
            else:
                video = tasks[-1]
                self.assertEqual(video["status"], "quoted")
                self.assertIn("笔尖", video["storyboard"][1]["purpose"])
                self.assertIn("划掉", video["storyboard"][-1]["line"])
        self.assertIn(post(self.shop(), path, **payload, targetKind="poster").status_code, (403,404))
        plan = self.send(self.a, "agent/content-plans", days=3)["plan"]
        self.send(self.a, "agent/memory/"+mid+"/edit", version=1, active=False)
        stale = post(self.a, "agent/tasks/"+video["id"]+"/approve", requestKey=uuid4().hex,
                     approvalType="production", revision=video["revision"], quoteId=video["quoteId"],
                     confirmedCost=video["cost"])
        self.assertEqual(stale.status_code, 409)
        self.assertIn("撤回", str(stale.json))
        quota = self.a.get("/api/agent").json["consultQuota"]
        for target in ("poster","video","sales_coach"):
            self.assertEqual(post(self.a, path, **payload, targetKind=target).status_code, 409)
        item = "agent/content-plans/"+plan["id"]+"/items/0/action"
        self.assertEqual(post(self.a, item, action="convert", targetKind="poster").status_code, 409)
        self.assertNotIn("划掉", str(self.send(self.a, item, action="replace")["plan"]["items"][0]))
        self.assertEqual(self.a.get("/api/agent").json["consultQuota"], quota)
        self.assertEqual(self.a.get("/api/state").json["credits"], 120)

    def test_anonymous_feedback_needs_consent_relevance_time_and_unchanged_habit(self):
        mid = self.remember()
        board = self.a.get("/api/agent/business-todos").json
        reason = "听说老板会帮人看菜量"
        fields = dict(workspace=board["workspace"], requestKey=uuid4().hex, title="核对转述", due=board["clock"],
                      stage="经营复盘", contact="待确认", status="已完成", outcome="", reason=reason)
        path = "agent/business-todos"
        self.assertEqual(post(self.a,path,**dict(fields,reason="模拟聊天记录")).status_code,400)
        saved = self.send(self.a,path,**fields)["recent"][0]
        self.assertFalse(self.ask()["card"]["feedbackUsed"])
        fields.update(id=saved["id"],revision=saved["revision"],reason_ref=board["habitRef"])
        saved = self.send(self.a,path,**fields)["recent"][0]
        self.assertEqual(saved["outcome"], "")
        daily = self.ask()["card"]
        self.assertTrue(daily["feedbackUsed"])
        self.assertNotIn(reason, str(daily))
        self.assertIn("菜量", self.send(self.a,"agent/content-plans",days=7)["plan"]["items"][0]["title"])
        with patch("server.shop_stories.beijing_today",return_value=beijing_today()+dt.timedelta(days=30)):
            self.assertFalse(self.ask()["card"]["feedbackUsed"])
        self.send(self.a,"agent/memory/"+mid+"/edit",version=1,value="按人数帮顾客划掉多点的菜")
        self.assertFalse(self.ask()["card"]["feedbackUsed"])
        self.assertEqual(post(self.a,path,**dict(fields,revision=saved["revision"],reason="帮人看菜量")).status_code,409)

    def test_expired_and_new_industry(self):
        self.remember(expiresAt=(beijing_today()-dt.timedelta(days=1)).isoformat())
        self.assertNotIn("划掉", self.ask()["card"]["socialPost"])
        self.send(self.a,"agent/profile/quick",industry="花店",product="玫瑰",businessRole="store_owner")
        event = self.ask("今天店里发生了什么：我帮顾客修剪花枝")
        self.assertIn("剪刀", event["card"]["shot"])
        self.assertNotIn("划掉", str(event["card"]))

    def test_poster_export_keeps_the_action_and_settles_once(self):
        self.remember()
        daily = self.ask()
        cid = daily["conversation"]["id"]
        self.send(self.a, "agent/consult/convert", card=daily["card"], conversation=cid, targetKind="poster")
        task = self.chat("用第一组", cid)["tasks"][-1]
        self.assertEqual(task["locked"]["body"], daily["card"]["socialPost"])
        self.assertEqual(self.a.get("/api/state").json["credits"], 120)
        approval = dict(quoteId=task["quoteId"], confirmedCost=task["cost"], revision=task["revision"],
                        approvalType="production", requestKey=uuid4().hex)
        endpoint = "agent/tasks/" + task["id"] + "/approve"
        with patch.object(studio.pool, "submit"):
            run = self.send(self.a, endpoint, **approval)
            self.assertEqual(run["runId"], self.send(self.a, endpoint, **approval)["runId"])
        for item in run["items"]:
            studio.produce(item["job"])
        finished = self.a.get("/api/agent/conversations/" + cid).json["tasks"][-1]
        self.assertEqual(finished["status"], "delivered")
        self.assertEqual(finished["credits"], dict(held=0, spent=task["cost"], returned=0))
        self.assertEqual(self.a.get("/api/state").json["credits"], 120 - task["cost"])
        poster = next(item for item in finished["items"] if item["kind"] == "poster")
        version = self.a.get("/api/works/" + poster["work"]).json["versions"][0]
        self.assertIn("帮你把多点的菜划掉", version["body"])
        with self.a.get(poster["download"]) as download:
            self.assertEqual(download.data[:8], b"\x89PNG\r\n\x1a\n")

    def test_general_leads_and_explicit_menu_only_today(self):
        self.remember()
        card = self.send(self.a, "agent/consult", mode="playbook", query="内容获客，怎么把收藏变成有效咨询？")["card"]
        self.assertIn("划掉", card["socialPost"])
        self.assertIn("划掉", card["businessAction"]["scripts"][-1]["text"])
        self.assertIn("有效咨询", card["businessAction"]["watch"])
        menu = self.ask("今天发啥？这次只讲菜单")["card"]
        self.assertIn("菜单", menu["socialPost"])
        self.assertNotIn("划掉", str(menu))
        self.assertIn("划掉", self.ask("今天发啥？不想露脸")["card"]["socialPost"])

    def test_confirmed_activity_does_not_change_offer(self):
        self.remember()
        rules = dict(discountCap="每桌最高20元",timeWindow="周二午市", participationLimit="每桌一次",safetyConfirmed=True)
        def script():
            return self.send(self.a,"agent/campaigns/demo/confirm",title="聚餐小活动",
                             rules=rules,selectedMaterials=["staff_script"])["staffScript"]["sayDirectly"]
        line = script()
        for term in ["划掉","每桌最高20元","周二午市","每桌一次"]:
            self.assertIn(term,line)
        rules["participationLimit"] = "每桌一次，今天不提供划菜服务"
        self.assertNotIn("划掉",script())
