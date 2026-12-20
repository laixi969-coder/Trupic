"""Regression coverage for TruPic's Business Skills library (P0 commercial skills)."""

import io
import uuid
from pathlib import Path
from unittest import TestCase

from PIL import Image

from test_workflows import post, studio
from server import business_skills, skill_library
from server.store import db


class BusinessSkillsTests(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.tenant = self.client.get("/api/state").json["workspace"]
        res = post(
            self.client,
            "agent/profile/quick",
            industry="茶叶 / 普洱",
            businessRole="store_owner",
            product="古树熟普",
        )
        self.assertEqual(res.status_code, 200)

    def test_business_skills_registered_in_admin_catalog_without_polluting_creative_attach(self):
        by_id = {item["id"]: item for item in skill_library.catalog()}
        for sid in (
            "business_diagnosis",
            "business_offer_economics",
            "business_sales_followup",
            "business_reputation_rescue",
            "business_retention_referral",
            "business_private_group_ops",
            "business_campaign_postmortem",
            "business_local_alliance",
            "business_seasonal_calendar",
            "business_staff_drill",
            "business_compliance_audit",
        ):
            self.assertIn(sid, by_id)
            self.assertEqual(by_id[sid]["status"], "integrated")
            self.assertEqual(by_id[sid]["category"], "经营增长")
        root = Path(__file__).resolve().parents[1]
        self.assertGreaterEqual(len(business_skills.BY_ID), 24)
        for sid, skill in business_skills.BY_ID.items():
            with self.subTest(skill=sid):
                self.assertEqual(by_id[sid]["status"], "integrated")
                self.assertTrue((root / skill["skillDoc"]).is_file())
                self.assertEqual(skill_library.snapshot([sid])["skills"][0]["id"], sid)
        snapshot = skill_library.snapshot(["business_compliance_audit"])
        self.assertEqual(snapshot["skills"][0]["id"], "business_compliance_audit")

        # Creative poster/video/copy attach must never select business skills.
        for kind in ("poster", "video", "copy"):
            selected = {
                s["id"]
                for s in skill_library.attach(
                    {"original": "算账保本 差评灭火 复购唤醒 老带新 海报"}, kind
                )["skills"]
            }
            self.assertTrue(selected.isdisjoint(set(business_skills.BY_ID)))

    def test_offer_economics_calculates_real_numbers_and_refuses_to_guess_missing(self):
        healthy = business_skills.compute_economics(
            "客单价 180 元，成本 80 元，赠品成本 10 元，每天限 20 份"
        )
        self.assertEqual(healthy["verdict"], "healthy")
        self.assertIn("2 单", healthy["summary"])
        self.assertIn("200 元", healthy["summary"])

        warning = business_skills.compute_economics("售价 50 元，进价 35 元，立减 20 元")
        self.assertEqual(warning["verdict"], "warning")

        missing = business_skills.compute_economics("帮我算算活动划不划算")
        self.assertEqual(missing["verdict"], "need_inputs")
        self.assertGreaterEqual(len(missing["missingInputs"]), 3)
        self.assertIn("、", missing["missingInputsText"])

        # End-to-end consult consumes consult quota, never production credits.
        before_credits = self.client.get("/api/state").json["credits"]
        res = post(
            self.client,
            "agent/consult",
            mode="playbook",
            query="想做个到店活动，客单价 180 元，成本 80 元，赠品成本 10 元，每天限 20 份，先帮我算账保本吗",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(res.status_code, 200, res.json)
        card = res.json["card"]
        self.assertEqual(card["businessSkill"]["id"], "business_offer_economics")
        self.assertEqual(card["economicsCheck"]["verdict"], "healthy")
        self.assertEqual(self.client.get("/api/state").json["credits"], before_credits)

    def test_sales_followup_and_screenshot_diagnosis(self):
        followup = post(
            self.client,
            "agent/consult",
            mode="sales_coach",
            query="顾客试喝完说再想想、回去商量没下文，怎么分节奏跟进？",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(followup.status_code, 200, followup.json)
        card = followup.json["card"]
        self.assertEqual(card["businessSkill"]["id"], "business_sales_followup")
        self.assertTrue(card.get("diagnosis", {}).get("bottleneck"))
        self.assertEqual(len(card.get("followUpCadence") or []), 3)

        upsell = post(
            self.client,
            "agent/consult",
            mode="sales_coach",
            query="顾客买完体验团购觉得不错，怎么自然升单转正价？",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(upsell.status_code, 200)
        self.assertEqual(upsell.json["card"]["businessSkill"]["id"], "business_sales_followup")
        self.assertIn("升单", upsell.json["card"]["diagnosis"]["stage"])

        # Screenshot consult attaches chat diagnosis safely.
        buf = io.BytesIO()
        Image.new("RGB", (40, 40), "white").save(buf, "PNG")
        buf.seek(0)
        uploaded = self.client.post(
            "/api/assets",
            data={"image": (buf, "chat.png"), "authorized": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(uploaded.status_code, 200)
        shot = post(
            self.client,
            "agent/consult/screenshot",
            reviewedScreenshot=True, asset=uploaded.json["id"],
            note="客户问完价格后已读不回",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(shot.status_code, 200, shot.json)
        self.assertEqual(shot.json["card"]["businessSkill"]["id"], "business_sales_followup")
        self.assertTrue(shot.json["card"].get("diagnosis", {}).get("nextMove"))

    def test_reputation_rescue_and_l2_compliance(self):
        post(
            self.client,
            "agent/profile/quick",
            industry="按摩 / 针灸 / 养生",
            businessRole="store_owner",
            product="肩颈推拿",
        )
        complaint = post(
            self.client,
            "agent/consult",
            mode="sales_coach",
            query="顾客在美团留差评投诉不满意，还说想退卡，怎么体面回复？",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(complaint.status_code, 200, complaint.json)
        card = complaint.json["card"]
        self.assertEqual(card["businessSkill"]["id"], "business_reputation_rescue")
        self.assertEqual(len(card.get("actionChecklist") or []), 3)
        self.assertEqual(card["riskLevel"], "L2")
        self.assertIn("医疗疗效", card.get("caution", ""))
        self.assertNotIn("包退", card["sayDirectly"])
        self.assertNotIn("免单", card["sayDirectly"])

        praise = post(
            self.client,
            "agent/consult",
            mode="sales_coach",
            query="顾客按完刚夸挺舒服，怎么自然邀好评？",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(praise.status_code, 200)
        self.assertEqual(praise.json["card"]["businessSkill"]["id"], "business_reputation_rescue")
        self.assertIn("口碑", praise.json["card"]["sayDirectly"])

    def test_retention_wakeup_and_referral_share_template(self):
        referral = post(
            self.client,
            "agent/consult",
            mode="playbook",
            query="想让老客带朋友来做老带新，推荐一个自然不尴尬的活动",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(referral.status_code, 200, referral.json)
        card = referral.json["card"]
        self.assertEqual(card["businessSkill"]["id"], "business_retention_referral")
        self.assertTrue(card.get("shareTemplate"))
        self.assertIn("古树熟普", card["shareTemplate"])

        wakeup = post(
            self.client,
            "agent/consult",
            mode="sales_coach",
            query="老顾客很久没来买茶了，怎么按周期唤醒复购？",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(wakeup.status_code, 200, wakeup.json)
        wcard = wakeup.json["card"]
        self.assertEqual(wcard["businessSkill"]["id"], "business_retention_referral")
        self.assertIn("30–60 天", wcard["title"])
        self.assertEqual(len(wcard.get("followUpCadence") or []), 3)

    def test_admin_disable_switch_and_role_specific_scenarios(self):
        # Store owner vs solo advisor quick picks both surface P0 skills without role bleed.
        owner_scenarios = self.client.get("/api/agent").json["scenarios"]
        owner_playbook = next(s for s in owner_scenarios if s["id"] == "playbook")
        owner_sales = next(s for s in owner_scenarios if s["id"] == "sales")
        self.assertIn("先算账再搞", [p["label"] for p in owner_playbook["picks"]])
        self.assertIn("差评/客诉", [p["label"] for p in owner_sales["picks"]])

        post(
            self.client,
            "agent/profile/quick",
            industry="保险经纪人",
            businessRole="solo_advisor",
            product="家庭保障规划",
        )
        adv_scenarios = self.client.get("/api/agent").json["scenarios"]
        adv_playbook = next(s for s in adv_scenarios if s["id"] == "playbook")
        adv_sales = next(s for s in adv_scenarios if s["id"] == "sales")
        self.assertIn("搭服务组合", [p["label"] for p in adv_playbook["picks"]])
        self.assertNotIn("体验转正价", [p["label"] for p in adv_sales["picks"]])
        self.assertIn("自然邀转介绍", [p["label"] for p in adv_sales["picks"]])

        # Disabling a business skill via skill_switch turns off routing cleanly.
        with db(True) as c:
            c.execute(
                "INSERT OR REPLACE INTO skill_switch VALUES(?, 0)",
                ("business_offer_economics",),
            )
        try:
            res = post(
                self.client,
                "agent/consult",
                mode="playbook",
                query="帮我算账搭个套餐，客单价 180 元，成本 80 元",
                requestKey=uuid.uuid4().hex,
            )
            self.assertEqual(res.status_code, 200)
            self.assertNotIn("businessSkill", res.json["card"])
        finally:
            with db(True) as c:
                c.execute("DELETE FROM skill_switch WHERE skill=?", ("business_offer_economics",))

    def test_private_group_ops_and_local_alliance_skills(self):
        grp = post(
            self.client,
            "agent/consult",
            mode="playbook",
            query="老客微信群发完没人说话，推荐一周活跃和群接龙玩法",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(grp.status_code, 200, grp.json)
        gcard = grp.json["card"]
        self.assertEqual(gcard["businessSkill"]["id"], "business_private_group_ops")
        self.assertEqual(len(gcard.get("groupSchedule") or []), 3)
        self.assertIn("接龙", gcard.get("shareTemplate", ""))
        self.assertEqual(gcard.get("shareTemplateLabel"), "可直接发进群的接龙模板")

        grp_talk = post(
            self.client,
            "agent/consult",
            mode="sales_coach",
            query="想在老客微信群发一条接龙消息，怎么写更自然？",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(grp_talk.status_code, 200)
        self.assertEqual(grp_talk.json["card"]["businessSkill"]["id"], "business_private_group_ops")
        self.assertEqual(len(grp_talk.json["card"].get("groupSchedule") or []), 3)

        alliance = post(
            self.client,
            "agent/consult",
            mode="playbook",
            query="想找周边三公里互补门店做异业联盟互推，怎么谈怎么落地",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(alliance.status_code, 200, alliance.json)
        acard = alliance.json["card"]
        self.assertEqual(acard["businessSkill"]["id"], "business_local_alliance")
        self.assertEqual(len(acard.get("alliancePartners") or []), 3)
        self.assertIn("理发", acard["alliancePartners"][0])
        self.assertTrue(acard.get("shareTemplate"))
        self.assertEqual(acard.get("shareTemplateLabel"), "发给邻居老板的谈合作开场白")

    def test_campaign_postmortem_real_numbers_and_candidate_memory(self):
        # Missing numbers: never fabricates metrics or creates candidate memory.
        empty = post(
            self.client,
            "agent/consult",
            mode="playbook",
            query="活动刚跑完，帮我做个 5 分钟复盘",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(empty.status_code, 200, empty.json)
        self.assertEqual(empty.json["card"]["businessSkill"]["id"], "business_campaign_postmortem")
        self.assertEqual(empty.json["card"]["postmortem"]["verdict"], "need_inputs")
        self.assertNotIn("memoryCandidateId", empty.json["card"])

        # Bottleneck unit tests.
        low_conv = business_skills.compute_postmortem("周末活动来了 40 个人，成交 2 单，花了 200 元")
        self.assertEqual(low_conv["verdict"], "warning")
        self.assertIn("进店转化", low_conv["verdictLabel"])

        low_traffic = business_skills.compute_postmortem("活动来了 6 个人，成交 2 单，花了 60 元")
        self.assertEqual(low_traffic["verdict"], "caution")
        self.assertIn("来人偏少", low_traffic["verdictLabel"])

        # Full end-to-end consult with real numbers -> creates candidate memory (active=0 until 1-tap confirm).
        before_credits = self.client.get("/api/state").json["credits"]
        res = post(
            self.client,
            "agent/consult",
            mode="playbook",
            query="周末活动来了 30 个人，成交 6 单，花了 240 元，帮我复盘划不划算",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(res.status_code, 200, res.json)
        card = res.json["card"]
        self.assertEqual(card["businessSkill"]["id"], "business_campaign_postmortem")
        self.assertEqual(card["postmortem"]["verdict"], "healthy")
        self.assertIn("20%", card["postmortem"]["summary"])
        self.assertIn("40 元", card["postmortem"]["summary"])
        cand_id = card.get("memoryCandidateId")
        self.assertTrue(cand_id)
        candidates = res.json["conversation"].get("candidates") or []
        self.assertTrue(any(c["id"] == cand_id for c in candidates))

        # Before confirmation, candidate is inactive (status='candidate'); confirming activates it.
        entries_before = self.client.get("/api/agent/memory").json["entries"]
        row_before = next(m for m in entries_before if m["id"] == cand_id)
        self.assertEqual(row_before["status"], "candidate")
        self.assertFalse(row_before["active"])
        confirmed = post(self.client, f"agent/memory/{cand_id}/confirm")
        self.assertEqual(confirmed.status_code, 200)
        entries_after = self.client.get("/api/agent/memory").json["entries"]
        row_after = next(m for m in entries_after if m["id"] == cand_id)
        self.assertEqual(row_after["status"], "confirmed")
        self.assertTrue(row_after["active"])
        self.assertEqual(self.client.get("/api/state").json["credits"], before_credits)

    def test_seasonal_calendar_staff_drill_and_diagnosis_router(self):
        # 1. Seasonal calendar uses real dates and produces 3-step prep + preheat copy.
        cal = post(
            self.client,
            "agent/consult",
            mode="playbook",
            query="结合接下来两周节点，帮我做一份提前蓄水的生意日历",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(cal.status_code, 200, cal.json)
        ccard = cal.json["card"]
        self.assertEqual(ccard["businessSkill"]["id"], "business_seasonal_calendar")
        self.assertEqual(len(ccard.get("calendarPlan") or []), 3)
        self.assertTrue(ccard.get("shareTemplate"))
        self.assertEqual(ccard.get("shareTemplateLabel"), "提前 3 天发圈/发群预热配文")

        # 2. Staff drill returns customer quote, wrong reply, checklist, and 3 next drill questions.
        drill = post(
            self.client,
            "agent/consult",
            mode="sales_coach",
            query="帮我出几道难缠顾客模拟题，带新人练对客话术",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(drill.status_code, 200, drill.json)
        dcard = drill.json["card"]
        self.assertEqual(dcard["businessSkill"]["id"], "business_staff_drill")
        pack = dcard.get("drillPack") or {}
        self.assertTrue(pack.get("customerLine"))
        self.assertTrue(pack.get("wrongReply"))
        self.assertEqual(len(pack.get("drillChecklist") or []), 3)
        self.assertEqual(len(pack.get("drillQuestions") or []), 3)

        # 3. One-sentence business diagnosis routes broad symptom -> 4-ring check + 1-tap nextPicks,
        #    while specialized query still beats broad diagnosis.
        diag = post(
            self.client,
            "agent/consult",
            mode="playbook",
            query="最近生意一般，帮我诊断卡在哪一环该先做什么",
            requestKey=uuid.uuid4().hex,
        )
        self.assertEqual(diag.status_code, 200, diag.json)
        bcard = diag.json["card"]
        self.assertEqual(bcard["businessSkill"]["id"], "business_diagnosis")
        bd = bcard.get("businessDiagnosis") or {}
        self.assertEqual(len(bd.get("checkQuestions") or []), 2)
        self.assertEqual(len(bd.get("nextPicks") or []), 3)

        profit_diag = business_skills.build_business_diagnosis("卖得多但不赚钱，毛利都被打折吃光了")
        self.assertEqual(profit_diag["ring"], "profit")

        # Specialized skill wins when both broad symptom and explicit skill keyword appear.
        specific = business_skills.select_skill("playbook", "最近生意不好，帮我算账保本吗")
        self.assertEqual(specific["id"], "business_offer_economics")
