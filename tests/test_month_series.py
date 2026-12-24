"""Monthly memory, explicit results, and provider failure through the merchant HTTP API."""
import datetime as dt
from collections import Counter
from unittest import TestCase
from unittest.mock import patch

import test_owner_month as support
from test_workflows import post, studio
from server import daily_assistant, owner_editor


class Series(TestCase):
    setUp = support.OwnerMonth.setUp
    send = support.OwnerMonth.send
    get = support.OwnerMonth.get
    actions = support.OwnerMonth.actions
    accept = support.OwnerMonth.accept
    ask = support.OwnerMonth.ask

    def plan(self, days=30):
        return self.send("agent/content-plans",days=days,openChat=True)["plan"]

    def feedback(self, plan, i, result):
        item = plan["items"][i]
        url = f"agent/content-plans/{plan['id']}/items/{i}/action"
        return self.send(url,action="feedback",itemKey=item["itemKey"],outcome=result)["plan"]

    def test_reweight_without_erasing_alternatives_or_publishing_feedback(self):
        self.actions(support.A,support.B,support.C)
        first = self.plan()
        a,b,c = [item["shopRef"] for item in first["items"][:3]]
        before = self.get()["consultQuota"]["used"]
        for i in (0,3):
            self.feedback(first,i,"成交")
            self.feedback(first,i+1,"没回应")
        self.assertEqual(self.get()["consultQuota"]["used"],before)
        self.assertEqual(self.get("state")["credits"],120)
        second = self.plan()
        turns = Counter(item["shopRef"] for item in second["items"])
        self.assertGreater(turns[a],turns[c])
        self.assertGreater(turns[c],turns[b])
        self.assertGreater(turns[b],0)
        self.assertTrue(second["items"][0]["feedbackUsed"])
        for item in second["items"]:
            self.assertNotRegex(str([item[k] for k in ("title","brief","socialPost","photoTip")]),
                                "成交|没回应|上回|少排")
        # The low-response practice gets a genuinely different set of directions.
        def directions(plan):
            return {i["direction"] for i in plan["items"] if i["shopRef"] == b}
        self.assertFalse(directions(first) & directions(second))
        self.assertFalse({i["socialPost"] for i in first["items"]} & {i["socialPost"] for i in second["items"]})

    def test_stale_requests_clear_skip_ownership_and_revocation(self):
        self.actions(support.A,support.B)
        plan = self.plan(7)
        item = plan["items"][0]
        url = "agent/content-plans/"+plan["id"]+"/items/0/action"
        body = dict(action="feedback",itemKey=item["itemKey"],outcome="到店")
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(post(other,url,**body).status_code,404)
        for value in ("成交9单",None,["成交"],"没回应。电话"):
            self.assertEqual(post(self.client,url,**dict(body,outcome=value)).status_code,400)
        first = self.feedback(plan,0,"有人问")
        self.assertEqual(first,self.feedback(plan,0,"有人问"))
        self.assertEqual(self.feedback(plan,0,"到店")["items"][0]["outcome"]["value"],"到店")
        cleared = self.feedback(plan,0,"")
        self.assertNotIn("outcome",cleared["items"][0])
        self.assertFalse(any(i.get("feedbackUsed") for i in self.plan(3)["items"]))
        self.send(url,action="replace")
        self.assertEqual(post(self.client,url,**body).status_code,409)
        path = url.replace("/0/","/1/")
        self.send(path,action="skip")
        self.assertEqual(post(self.client,path,**dict(body,itemKey=plan["items"][1]["itemKey"])).status_code,409)
        mid, version = item["shopRef"].split(":")
        self.send("agent/memory/"+mid+"/edit",version=int(version),active=False)
        self.assertEqual(post(self.client,url.replace("/0/","/2/"),
                              **dict(body,itemKey=plan["items"][2]["itemKey"])).status_code,409)

    def test_provider_rewrites_cross_month_collisions_and_never_receives_outcomes(self):
        self.actions(support.A,support.B,support.C)
        lines = [dict(title="坐下才知道的裤长",body="上班坐着的时间有多长？拉把椅子来，坐下再量裤脚。"),
                 dict(title="窗边和柜台",body="白衬衫走到窗边，再比颜色。你会选哪边的白？"),
                 dict(title="大衣也得背点东西",body="平时通勤包里装什么？背上它再试大衣，抬抬肩膀。")]
        fresh = [dict(title="先别挪那把椅子",body="把裤脚往下捋平，坐下再量。膝盖弯起来，裤边在哪儿？"),
                 dict(title="一件衬衫两种白",body="你看袖口这一小块。把衬衫从暖灯底下拿到窗边，颜色一样吗？"),
                 dict(title="挂上包再伸手",body="试大衣别只看镜子。背上通勤包，伸手够一够车上的扶手。")]
        attempts = []
        def writer(prompt,payload,*args,**kwargs):
            attempts.append(payload)
            return {"posts": fresh if len(attempts)==3 else lines},"test"
        with patch("server.model.engine_name",return_value="fixture"), patch("server.model.ask",side_effect=writer):
            first = self.plan(3)
            self.assertEqual([i["socialPost"] for i in first["items"]],[s["body"] for s in lines])
            self.feedback(first,0,"成交")
            second = self.plan(3)
        self.assertEqual([i["socialPost"] for i in second["items"]],[s["body"] for s in fresh])
        self.assertNotIn("成交",str(attempts))

    def test_feedback_expires_before_editorial_history(self):
        self.actions(support.A,support.B)
        first = self.plan(3)
        self.feedback(first,0,"成交")

        class Later(dt.date):
            @classmethod
            def today(cls):
                return super().today()+dt.timedelta(days=61)

        with patch.object(owner_editor,"dt",type("Clock",(),dict(date=Later,timedelta=dt.timedelta))):
            self.assertFalse(any(i.get("feedbackUsed") for i in self.plan(3)["items"]))

    def test_no_public_promises_or_editing_instructions(self):
        self.actions(support.A,support.B,support.C)
        def writer(*args,**kwargs):
            return dict(posts=[dict(title="裤脚",body="原话：坐下再量裤脚，看清脚踝露多少。"),
                               dict(title="白衬衫",body="拿衬衫到窗边比颜色，这件衬衫才不会被照黄。"),
                               dict(title="保准",body="背上通勤包试大衣，保证肩膀不疼。")]),"test"
        with patch("server.model.engine_name",return_value="fixture"),patch("server.model.ask",side_effect=writer):
            plan = self.plan(3)
        self.assertNotRegex(str(plan),"原话：|才不会|保证")

    def test_missing_and_reordered_days_preserve_the_other_drafts(self):
        self.actions(support.A,support.B,support.C)
        days = [dict(day=1,title="先坐稳",body="站着看裤脚正好？先坐下再量裤脚，看看鞋口露多少。"),
                dict(day=2,title="试试另一种光",body="衬衫的白有几种？拿到窗边比颜色，看看袖口还是暖灯下的白吗？"),
                dict(day=3,title="还差一个包",body="你试大衣时把通勤包放下了？背着它举手，肩上紧吗？")]
        attempts = []
        def writer(prompt, payload, *args, **kwargs):
            attempts.append([r["day"] for r in payload["笔记"]])
            return dict(posts=[days[2],days[0]] if len(attempts)==1 else [days[1]]),"test"
        with patch("server.model.engine_name",return_value="fixture"),patch("server.model.ask",side_effect=writer):
            rows = self.plan(3)["items"]
        self.assertEqual(attempts,[[1,2,3],[2]])
        self.assertEqual([r["brief"] for r in rows],[d["body"] for d in days])

    def test_saved_plan_wins_if_changed_while_writing(self):
        self.actions(support.A,support.B,support.C)
        def change(rows,*args):
            plan = self.get("agent/content-plans")["plans"][0]
            self.send("agent/content-plans/"+plan["id"]+"/items/0/action",action="skip")
            return [dict(r,socialPost="过时的配文") for r in rows]
        with patch.object(daily_assistant.owner_editor,"enrich",side_effect=change):
            plan = self.plan(3)
        self.assertEqual(plan["items"][0]["status"],"skipped")
        self.assertNotIn("过时的配文",str(plan))

    def test_reader_device_does_not_permit_private_details_or_invented_testimony(self):
        self.actions(support.A,support.B,support.C)
        drafts = [dict(day=1,title="客人怎么说",body="有位客人走的时候说，坐下再量裤脚，露多少脚踝一看就清楚。"),
                  dict(day=2,title="白衬衫的颜色",body="手机相册里的白衬衫偏黄？把衬衫拿到窗边比颜色，再看一眼袖口。"),
                  dict(day=3,title="试衣",body="背上通勤包试大衣。手机相册有我的手机号码，可以来问。")]
        with patch("server.model.engine_name", return_value="fixture"), patch(
                "server.model.ask",return_value=({"posts":drafts},"test")):
            rows = self.plan(3)["items"]
        self.assertEqual(rows[1]["socialPost"],drafts[1]["body"])
        self.assertNotRegex(str(rows),"有位客人|手机号码")

    def test_old_feedback_cannot_transfer_to_a_new_source_or_another_store(self):
        self.actions(support.A,support.B,support.C)
        plan = self.plan(30)
        pair = next(i for i in plan["items"] if i.get("alsoRef"))
        self.assertEqual(post(self.client,f"agent/content-plans/{plan['id']}/items/{pair['day']-1}/action",
                              action="feedback",outcome="成交",itemKey=pair["itemKey"]).status_code,409)
        self.feedback(plan,0,"成交")
        mid,version = plan["items"][0]["shopRef"].split(":")
        self.send("agent/memory/"+mid+"/edit",version=int(version),active=False)
        self.assertNotIn("feedbackUsed",str(self.plan(7)))
        self.client = studio.app.test_client()
        self.get("state")
        self.send("agent/profile/quick",industry="服装 / 鞋包",businessRole="store_owner",product="通勤女装")
        self.actions(support.A,support.B,support.C)
        self.assertNotIn("feedbackUsed",str(self.plan(7)))

    def test_claim_in_another_sentence_cannot_borrow_an_anchor(self):
        self.actions(support.A,support.B,support.C)
        drafts = [dict(title="裤脚",body="我还会给你加一层防水布。坐下再量裤脚，看看脚踝露了多少。"),
                  dict(title="衬衫",body="说出外行和内行看的不同地方。你把衬衫拿到窗边比颜色。"),
                  dict(title="大衣",body="你替他留意什么？把通勤包背上再试大衣，肩膀勒不勒？")]
        with patch("server.model.engine_name",return_value="fixture"),patch(
                "server.model.ask",return_value=({"posts":drafts},"test")):
            plan = self.plan(3)
        self.assertNotRegex(str(plan),"防水布|外行和内行")

    def test_offline_caption_does_not_start_an_object_with_a_verb_suffix(self):
        self.send("agent/profile/quick",industry="摄影",businessRole="store_owner",product="个人写真")
        self.actions("我先让客人拿着杯子试姿势，因为我怕手空着尴尬")
        plan = self.plan(30)
        self.assertNotRegex(str(plan),"漏了着|一下着|「着杯子|核对着")
        self.assertIn("拿着杯子试姿势",plan["items"][0]["socialPost"])

    def test_private_editor_rewrites_without_laundering_failed_claims(self):
        self.actions(support.A, support.B, support.C)
        old = "我让客人坐下再量裤脚，量完多出一寸的布。"
        fixed = "上班时你坐多久？来试裤子，坐下再量裤脚，看看脚踝露出多少。"
        good = "拿白衬衫到窗边比颜色。领口和暖灯下比，还是一样的白吗？"
        first = "背上通勤包再试大衣，肩膀勒不勒？"
        extra = "大衣扣上以后肩膀刚好。"
        seen = []

        def writer(prompt, payload, *args, **kwargs):
            seen.append(payload)
            if "待校对" in payload:
                return dict(reviews=[dict(day=3, issue="fact", cut=extra),
                                     dict(day=1, issue="ok"), dict(day=2, issue="ok", cut="凭空添加的备注")]), "test"
            if "改稿" in payload:
                self.assertNotIn("多出一寸", str(payload))
                return dict(posts=[dict(day=1, title="坐着量裤脚", body=fixed),
                                   dict(day=2, title="不能动", body="衬衫的颜色我保证。")]), "test"
            if "复核" in payload:
                self.assertNotRegex(str(payload), "一寸|肩膀刚好|凭空添加")
                return dict(reviews=[dict(day=3, picks=["A"]), dict(day=2, picks=["A"]), dict(day=1, picks=["B"])]), "test"
            bodies = {1: old, 2: good, 3: first+extra}
            return dict(posts=[{"day": r["day"], r["栏目"][0]: bodies[r["day"]]}
                               for r in payload["系列"] if r["day"] in bodies]), "test"

        count = self.get()["consultQuota"]["used"]
        with patch("server.model.engine_name", return_value="fixture"), patch("server.model.ask", side_effect=writer):
            plan = self.plan()
        self.assertLessEqual(len(seen), 12)
        self.assertEqual(self.get()["consultQuota"]["used"], count+1)
        self.assertEqual(self.get("state")["credits"], 120)
        self.assertEqual([r["socialPost"] for r in plan["items"][:3]], [fixed, good, first])
        self.assertNotRegex(str(plan), "一寸|肩膀刚好|凭空添加|改稿要求")
        self.assertEqual(plan["items"], self.get("agent/content-plans")["plans"][0]["items"])
        self.assertEqual(self.ask()["card"]["socialPost"], fixed)

    def test_unknown_or_missing_final_verdict_never_promotes_a_draft(self):
        self.actions(support.A, support.B, support.C)
        drafts = [dict(day=1, title="看裤脚", body="上班坐着的时间有多长？拉把椅子来，坐下再量裤脚。"),
                  dict(day=2, title="窗边比色", body="拿白衬衫到窗边比颜色。领口和暖灯下比，还是一样的白吗？"),
                  dict(day=3, title="试穿大衣", body="背上通勤包再试大衣。大衣扣上以后肩膀刚好，勒不勒？")]

        def writer(prompt, payload, *args, **kwargs):
            if "待校对" in payload:
                return dict(reviews=[dict(day=r["day"], issue="ok") for r in payload["待校对"]]), "test"
            if "复核" in payload:
                return dict(reviews=[dict(day=1, picks=["A"]), dict(day=1, picks=["A"]),
                                     dict(day=2, picks="A"), dict(day=False, picks=["A"]),
                                     dict(day=31, pick="凭空添加的备注")]), "test"
            if "系列" in payload:
                return dict(posts=[{"day": r["day"], r["栏目"][0]: drafts[r["day"]-1]["body"]}
                                   for r in payload["系列"] if r["day"] <= 3]), "test"
            return dict(posts=[]), "test"

        with patch("server.model.engine_name", return_value="fixture"), patch("server.model.ask", side_effect=writer):
            rows = self.plan()["items"]
        for row in rows[:3]:
            self.assertIn("核对", row["reviewHint"])
            self.assertNotIn("发前请核对", row["socialPost"])
        self.assertNotRegex(str(rows), "凭空添加|以后肩膀刚好|上班坐着的时间")
        self.assertNotEqual(self.ask()["card"]["socialPost"], drafts[0]["body"])

    def test_duplicate_requires_a_second_read_and_does_not_displace_a_unique_post(self):
        self.actions(support.A, support.B, support.C)
        repeated = "试裤子别光站着，先坐下再量裤脚，看脚踝露多少。"
        fresh = "上班喜欢坐高凳还是矮凳？按平时的坐姿，坐下再量裤脚。"
        asked = []

        def writer(prompt, payload, *args, **kwargs):
            asked.append(payload)
            if "系列" in payload:
                return {"posts": [{"day": r["day"], **dict.fromkeys(r["栏目"], repeated)}
                                  for r in payload["系列"] if r["day"] == 1]}, "test"
            if "待校对" in payload:
                return {"reviews": [dict(day=r["day"], issue="ok") for r in payload["待校对"]]}, "test"
            if "复核" in payload:
                return {"reviews": [dict(day=r["day"], picks=["A"]) for r in payload["复核"]
                                    if r["day"] in (1,4,7)]}, "test"
            if "补稿" in payload:
                return {"posts": [dict(day=4, title="办公椅有多高", body=fresh),
                                  dict(day=7, title="试穿", body="改完裤脚要坐下再量，脚踝上方看着很合适。")]}, "test"
            if "补稿复核" in payload:
                return {"reviews": [dict(day=4, picks=["A"]), dict(day=7, picks=[])]}, "test"
            return {"posts": []}, "test"

        with patch("server.model.engine_name", return_value="fixture"), patch("server.model.ask", side_effect=writer):
            rows = self.plan()["items"]
        self.assertLessEqual(len(asked), 14)
        self.assertEqual(rows[0]["socialPost"], repeated)
        self.assertEqual(rows[3]["socialPost"], fresh)
        self.assertNotIn("很合适", str(rows))
        self.assertIn("核对", rows[6]["reviewHint"])

    def test_model_approval_cannot_turn_an_inference_into_a_daily_fact(self):
        self.actions(support.A, support.B, support.C)
        unsupported = "坐下再量裤脚。裤脚越长，穿着就越舒服。"
        def writer(prompt, payload, *args, **kwargs):
            if "系列" in payload:
                return {"posts": [{"day": 1, "使用场合": unsupported}]}, "test"
            if "待校对" in payload:
                return {"reviews": [dict(day=1, issue="ok")]}, "test"
            if "复核" in payload:
                return {"reviews": [dict(day=1, picks=["A"])]}, "test"
            return {"posts": []}, "test"

        with patch("server.model.engine_name", return_value="fixture"), patch("server.model.ask", side_effect=writer):
            rows = self.plan()["items"]
        self.assertEqual(rows[0]["socialPost"], unsupported)
        self.assertIn("结论", rows[0]["reviewHint"])
        self.assertNotEqual(self.ask()["card"]["socialPost"], unsupported)

    def test_rejected_fallback_cannot_repeat_a_verified_owner_statement(self):
        self.actions(support.A, support.B)

        def writer(prompt, payload, *args, **kwargs):
            if "复核" in payload:
                return {"reviews": [dict(day=4, picks=["D"])]}, "test"
            return {"posts": []}, "test"

        with patch("server.model.engine_name", return_value="fixture"), patch("server.model.ask", side_effect=writer):
            rows = self.plan()["items"]
        self.assertEqual(rows[3]["socialPost"], "我拿衬衫到窗边比颜色。我怕暖灯把白色照黄。")
        self.assertNotIn("factHint", rows[3])
        self.assertNotEqual(rows[1]["socialPost"], rows[3]["socialPost"])
        self.assertIn("核对", rows[1]["reviewHint"])
