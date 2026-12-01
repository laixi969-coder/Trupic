import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_workflows import studio

from server import context_memory, intent_router, voice
from server.store import DATA, db, now


def post(client, path, payload):
    return client.post(path, json=payload)


class VoiceSpokenRegisterTests(unittest.TestCase):
    def test_spoken_text_and_utterance_splitting(self):
        raw = (
            "## 销售救急话术\n"
            "1. **直接说**：这款古树熟茶入口顺滑，您可以先免费品鉴一杯。\n"
            "- 查看详情：https://example.com/tea\n"
            "```json\n{\"internal\": 1}\n```\n"
            "2. 顺势追问：您平时更喜欢浓一点还是清甜一点的口感？"
        )
        cleaned = voice.spoken_text(raw)
        self.assertNotIn("##", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertNotIn("internal", cleaned)
        self.assertIn("这款古树熟茶入口顺滑", cleaned)

        utterances = voice.split_utterances(raw)
        self.assertGreaterEqual(len(utterances), 2)
        self.assertLessEqual(len(utterances[0]), 60)
        for u in utterances:
            self.assertLessEqual(len(u), voice.MAX_TEXT)

    def test_voice_prepare_endpoint(self):
        client = studio.app.test_client()
        client.get("/api/state")
        res = post(
            client,
            "/api/agent/voice/prepare",
            {"text": "## 标题\n- 第一句说清楚卖点。\n- 第二句顺势追问顾客需求。"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertIn("utterances", body)
        self.assertTrue(body["utterances"])
        self.assertNotIn("##", body["spoken"])


class MemorySafetyTests(unittest.TestCase):
    def test_redact_sensitive_preserves_store_info(self):
        sample = (
            "门店电话 13800138000，招牌普洱 88元，"
            "支付密码：987654，密钥=sk-abcdef1234567890xyz，"
            "身份证 110101199001011234，卡号 6222021234567890123"
        )
        cleaned, count = context_memory.redact_sensitive(sample)
        self.assertGreaterEqual(count, 4)
        self.assertIn("13800138000", cleaned)
        self.assertIn("88元", cleaned)
        self.assertNotIn("987654", cleaned)
        self.assertNotIn("sk-abcdef1234567890xyz", cleaned)
        self.assertNotIn("110101199001011234", cleaned)
        self.assertNotIn("6222021234567890123", cleaned)

    def test_memory_journal_undo_and_guarded_consolidation(self):
        client = studio.app.test_client()
        client.get("/api/state")
        # Create memory with sensitive secret -> redacted
        r1 = post(
            client,
            "/api/agent/memory",
            {
                "name": "收银备注",
                "value": "营业到晚上十点，收银密码：888999",
                "kind": "fact",
            },
        )
        self.assertEqual(r1.status_code, 200)
        self.assertGreaterEqual(r1.get_json()["redacted"], 1)
        mid1 = r1.get_json()["id"]

        entries = client.get("/api/agent/memory").get_json()["entries"]
        saved = next(e for e in entries if e["id"] == mid1)
        self.assertNotIn("888999", saved["value"])
        self.assertIn("[已脱敏]", saved["value"])

        # Delete and undo -> restored
        d = client.delete(f"/api/agent/memory/{mid1}", json={"version": saved["version"]})
        self.assertEqual(d.status_code, 200)
        journal = client.get("/api/agent/memory/journal").get_json()["entries"]
        del_entry = next(j for j in journal if j["action"] == "delete" and j["memoryId"] == mid1)
        u = post(client, f"/api/agent/memory/journal/{del_entry['id']}/undo", {})
        self.assertEqual(u.status_code, 200)
        entries_after = client.get("/api/agent/memory").get_json()["entries"]
        self.assertTrue(any(e["id"] == mid1 for e in entries_after))

        # Add subset duplicates and consolidate
        post(
            client,
            "/api/agent/memory",
            {"name": "招牌茶1", "value": "主打古树熟茶", "kind": "fact"},
        )
        post(
            client,
            "/api/agent/memory",
            {"name": "招牌茶2", "value": "本店主打冰岛老寨古树熟茶", "kind": "fact"},
        )
        c_res = post(client, "/api/agent/memory/consolidate", {"project": ""})
        self.assertEqual(c_res.status_code, 200)
        c_body = c_res.get_json()
        self.assertEqual(c_body["merged"], 1)
        merge_jid = c_body["changes"][0]["journalId"]

        # Undo consolidation restores both entries
        u2 = post(client, f"/api/agent/memory/journal/{merge_jid}/undo", {})
        self.assertEqual(u2.status_code, 200)
        names = {e["name"] for e in client.get("/api/agent/memory").get_json()["entries"]}
        self.assertIn("招牌茶1", names)
        self.assertIn("招牌茶2", names)

    def test_consolidation_gates_block_manual_drop_and_hallucination(self):
        client = studio.app.test_client()
        state = client.get("/api/state").get_json()
        tenant = state["workspace"]
        r1 = post(
            client,
            "/api/agent/memory",
            {"name": "营业时间", "value": "每天早九点到晚九点", "kind": "fact"},
        ).get_json()
        r2 = post(
            client,
            "/api/agent/memory",
            {"name": "门店特色", "value": "免费品鉴三款茶", "kind": "fact"},
        ).get_json()

        def rogue_llm(rows):
            return [
                {"action": "drop", "id": r1["id"], "reason": "test drop manual"},
                {
                    "action": "merge",
                    "keepId": r1["id"],
                    "dropIds": [r2["id"]],
                    "value": "每天营业并打5折送999元茶礼",
                },
            ]

        with db(True) as c:
            res = context_memory.consolidate_memories(c, tenant, "", llm_propose=rogue_llm)
        self.assertEqual(res["dropped"], 0)
        self.assertEqual(res["merged"], 0)
        self.assertEqual(res["skipped"], 2)


class IntentRouterTests(unittest.TestCase):
    def test_fast_and_decision_model_routing(self):
        self.assertEqual(
            intent_router.classify_fast("帮我记一笔我们周末十点才开门")["intent"],
            "memory_remember",
        )
        self.assertEqual(
            intent_router.classify_fast("把之前那个营业时间删了吧")["intent"],
            "memory_forget",
        )
        sales = intent_router.classify_fast("客人老说网上便宜一半我咋回")
        self.assertEqual(sales["intent"], "fast_consult")
        self.assertEqual(sales["mode"], "sales_coach")

        # Production keyword overrides consult
        prod = intent_router.classify_fast("做个门口放的易拉宝宣传活动")
        self.assertEqual(prod["intent"], "production")

        # Tier-2 decision model escalation
        routed = intent_router.route_message(
            "有点冷清想问问怎么办",
            llm_call=lambda sys_p, user_p: '{"intent":"fast_consult","mode":"playbook","payload":"引流","confidence":0.9}',
        )
        self.assertEqual(routed["intent"], "fast_consult")
        self.assertEqual(routed["mode"], "playbook")
        self.assertEqual(routed["source"], "decision_model")

    def test_colloquial_chat_routes_without_consuming_production_credits(self):
        client = studio.app.test_client()
        initial_credits = client.get("/api/state").get_json()["credits"]
        conv = post(client, "/api/agent/conversations", {}).get_json()
        cid = conv["id"]

        # Colloquial remember
        r_mem = post(
            client,
            f"/api/agent/conversations/{cid}/messages",
            {"text": "帮我记一笔我们每天上午十点才开门", "requestKey": "k-mem-1"},
        )
        self.assertEqual(r_mem.status_code, 200)
        entries = client.get("/api/agent/memory").get_json()["entries"]
        self.assertTrue(any("十点" in e["value"] for e in entries))

        # Colloquial sales consult -> returns consult card, 0 production credits consumed
        r_sales = post(
            client,
            f"/api/agent/conversations/{cid}/messages",
            {"text": "客人老说网上便宜一半我咋回", "requestKey": "k-sales-1"},
        )
        self.assertEqual(r_sales.status_code, 200)
        msgs = r_sales.get_json()["messages"]
        self.assertTrue(any(m["kind"] == "consult" for m in msgs))
        after_credits = client.get("/api/state").get_json()["credits"]
        self.assertEqual(after_credits, initial_credits)


class SentinelTests(unittest.TestCase):
    def test_sentinel_readonly_scan_and_safety(self):
        script = Path(__file__).resolve().parent.parent / "scripts" / "sentinel.py"
        client = studio.app.test_client()
        state = client.get("/api/state").get_json()
        tenant = state["workspace"]
        data_dir = DATA
        old_ts = (dt.datetime.now(dt.UTC) - dt.timedelta(seconds=900)).isoformat(
            timespec="seconds"
        )
        with db(True) as c:
            c.execute(
                "INSERT INTO job(id,tenant,request_key,spec,state,cost,work,version,error,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("job-fail-1", tenant, "rk1", "{}", "failed", 10, "w1", 1, "timeout 504 on 12345678", now()),
            )
            c.execute(
                "INSERT INTO job(id,tenant,request_key,spec,state,cost,work,version,error,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("job-stuck-1", tenant, "rk2", "{}", "queued", 10, "w2", 1, None, old_ts),
            )
            c.execute(
                "INSERT INTO credit_hold(job,lot,amount) VALUES(?,?,?)",
                ("job-fail-1", 1, 10),
            )
            c.execute(
                "INSERT INTO model_call(day,kind,platform,model,ok,ms,error) VALUES(?,?,?,?,?,?,?)",
                (dt.date.today().isoformat(), "text", "demo", "m1", 0, 500, "HTTP 429 rate limit"),
            )
            c.execute(
                "INSERT INTO cos_object(bucket,region,key,action,attempts,due,error) VALUES(?,?,?,?,?,?,?)",
                ("b", "ap-shanghai", "k1", "put", 4, 0, "network error"),
            )

        # 1. Refuses --out inside --data-dir
        bad = subprocess.run(
            [sys.executable, str(script), "--data-dir", str(data_dir), "--out", str(data_dir / "out"), "--once", "--json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 2)

        # 2. Clean scan outside --data-dir finds all seeded issues
        with tempfile.TemporaryDirectory(prefix="trupic-sentinel-out-") as out_dir:
            res = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--data-dir",
                    str(data_dir),
                    "--out",
                    out_dir,
                    "--once",
                    "--json",
                    "--queue-wait",
                    "300",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            report = json.loads(res.stdout)
            self.assertFalse(report["ok"])
            kinds = {i["kind"] for i in report["issues"]}
            self.assertIn("job_failure", kinds)
            self.assertIn("queue_wait", kinds)
            self.assertIn("orphaned_credit_hold", kinds)
            self.assertIn("model_call_failure", kinds)
            self.assertIn("cos_mirror_failure", kinds)
            self.assertTrue((Path(out_dir) / "issues.json").is_file())


if __name__ == "__main__":
    unittest.main()
