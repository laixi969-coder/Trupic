"""Regression coverage for sales consults, provider accounting, and retry safety."""

import io
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from test_workflows import post, studio
from server import daily_assistant
from server.store import db


class SalesCoachTests(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.tenant = self.client.get("/api/state").json["workspace"]
        profile = post(self.client, "agent/profile/quick", industry="家居销售", businessRole="staff_sales", product="沙发")
        self.assertEqual(profile.status_code, 200)

    @staticmethod
    def config(kind):
        return {
            "url": "https://mock.example/v1/chat/completions",
            "model": "test-model",
            "provider": "fixture",
            "key": "",
        }

    @staticmethod
    def model_response(card):
        body = {
            "choices": [{"message": {"content": json.dumps(card, ensure_ascii=False)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 30},
        }
        return io.BytesIO(json.dumps(body, ensure_ascii=False).encode())

    def test_cloud_consult_reserves_budget_and_reuses_request_without_conversation(self):
        payload = {
            "mode": "sales_coach",
            "query": "顾客说沙发网上便宜一千，怎么回？",
            "requestKey": uuid.uuid4().hex,
        }
        card = {
            "title": "核对价格差异",
            "sayDirectly": "您方便给我看看具体款式吗？我们把价格和规格核对清楚。",
            "whyExplain": "根据已确认的条件比较。",
            "followUp": "您更在意价格还是尺寸？",
            "caution": "价格和服务条件请先核实。",
        }
        requests = []
        with db() as c:
            before = c.execute("SELECT COUNT(*) FROM model_call WHERE platform='fixture' AND kind='text' AND ok=1").fetchone()[0]

        def respond(request, timeout):
            requests.append(json.loads(request.data))
            return self.model_response(card)

        with patch("server.model.route", side_effect=self.config), patch("server.model.urllib.request.urlopen", side_effect=respond):
            first = post(self.client, "agent/consult", **payload)
            second = post(self.client, "agent/consult", **payload)

        self.assertEqual(first.status_code, 200, first.json)
        self.assertEqual(second.status_code, 200, second.json)
        self.assertEqual(first.json["card"]["source"], "model")
        self.assertEqual(first.json["card"]["sayDirectly"], card["sayDirectly"])
        self.assertEqual(first.json["conversation"]["id"], second.json["conversation"]["id"])
        self.assertEqual(first.json["consultQuota"]["used"], 1)
        self.assertEqual(second.json["consultQuota"]["used"], 1)
        self.assertEqual(len(requests), 1)
        self.assertIn("客户比价时", requests[0]["messages"][0]["content"])
        with db() as c:
            calls = c.execute("SELECT COUNT(*) FROM model_call WHERE platform='fixture' AND kind='text' AND ok=1").fetchone()[0]
            stored = c.execute(
                "SELECT input FROM agent_consult_request WHERE tenant=? AND conversation=?",
                (self.tenant, first.json["conversation"]["id"]),
            ).fetchone()[0]
        self.assertEqual(calls - before, 1)
        self.assertEqual(stored, "{}")

    def test_concurrent_same_request_does_not_duplicate_provider_call_or_quota(self):
        entered = threading.Event()
        release = threading.Event()
        card = {"title": "继续了解", "sayDirectly": "您现在最想先确认哪一点？", "followUp": "您方便说说吗？"}
        payload = {"mode": "sales_coach", "query": "顾客说想再看看怎么回", "requestKey": uuid.uuid4().hex}

        def respond(request, timeout):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test provider timed out")
            return self.model_response(card)

        def send():
            client = studio.app.test_client()
            with client.session_transaction() as session:
                session["tenant"] = self.tenant
            return post(client, "agent/consult", **payload)

        with patch("server.model.route", side_effect=self.config), patch("server.model.urllib.request.urlopen", side_effect=respond) as provider:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(send)
                try:
                    self.assertTrue(entered.wait(5))
                    second = pool.submit(send)
                    # A different database writer can proceed while the model waits.
                    with db(True) as c:
                        c.execute("SELECT 1")
                finally:
                    release.set()
                a, b = first.result(timeout=10), second.result(timeout=10)

        self.assertEqual(a.status_code, 200, a.json)
        self.assertEqual(b.status_code, 200, b.json)
        self.assertEqual(a.json["conversation"]["id"], b.json["conversation"]["id"])
        self.assertEqual(a.json["card"], b.json["card"])
        self.assertEqual(b.json["consultQuota"]["used"], 1)
        self.assertEqual(provider.call_count, 1)
        self.assertEqual([m["role"] for m in b.json["conversation"]["messages"]], ["user", "assistant"])

    def test_retry_resumes_an_interrupted_consult_without_an_extra_quota(self):
        payload = {"mode": "sales_coach", "query": "客户说想再考虑怎么回复", "requestKey": uuid.uuid4().hex}
        card = {"mode": "sales_coach", "title": "了解顾虑", "sayDirectly": "您还有哪一项想先确认？"}
        with patch("server.daily_assistant.run_consult", side_effect=[ValueError("临时故障"), card]) as consult:
            first = post(self.client, "agent/consult", **payload)
            retry = post(self.client, "agent/consult", **payload)
        self.assertNotEqual(first.status_code, 200)
        self.assertEqual(retry.status_code, 200, retry.json)
        self.assertEqual(retry.json["consultQuota"]["used"], 1)
        self.assertEqual(retry.json["card"], card)
        self.assertEqual(consult.call_count, 2)
        self.assertEqual([m["role"] for m in retry.json["conversation"]["messages"]], ["user", "assistant"])

    def test_screenshot_vision_response_uses_same_sales_guidance(self):
        image = io.BytesIO()
        Image.new("RGB", (40, 40), "white").save(image, "PNG")
        image.seek(0)
        uploaded = self.client.post(
            "/api/assets", data={"image": (image, "chat.png"), "authorized": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(uploaded.status_code, 200)
        vision = {
            "customerConcern": "客户想比较价格",
            "replies": [
                {"style": "gentle", "label": "温和", "text": "我们先把价格和规格核对清楚。"},
                {"style": "pro", "label": "专业", "text": "您方便发一下具体款式吗？"},
            ],
            "followUp": "您最关心哪项条件？",
            "caution": "以已核实的价格为准。",
        }
        seen = []

        def respond(request, timeout):
            seen.append(json.loads(request.data))
            return self.model_response(vision)

        with patch("server.model.route", side_effect=self.config), patch("server.model.urllib.request.urlopen", side_effect=respond):
            result = post(self.client, "agent/consult/screenshot", reviewedScreenshot=True, asset=uploaded.json["id"], requestKey=uuid.uuid4().hex)

        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json["card"]["source"], "vision")
        self.assertEqual(result.json["card"]["customerConcern"], vision["customerConcern"])
        self.assertEqual(len(result.json["card"]["replies"]), 2)
        self.assertIn("客户比价时", seen[0]["messages"][0]["content"])

    def test_chat_and_knowledge_conversion_call_the_model(self):
        conversation = post(self.client, "agent/conversations").json["id"]
        card = {
            "title": "核对需求",
            "sayDirectly": "您现在最想先确认哪一项？",
            "followUp": "您方便说说使用场景吗？",
        }
        requests = []

        def respond(request, timeout):
            requests.append(json.loads(request.data))
            return self.model_response(card)

        with patch("server.model.route", side_effect=self.config), patch("server.model.urllib.request.urlopen", side_effect=respond):
            chat = post(
                self.client, f"agent/conversations/{conversation}/messages",
                text="顾客说价格太贵怎么回", requestKey=uuid.uuid4().hex,
            )
            converted = post(
                self.client, "agent/consult/convert", conversation=conversation,
                targetKind="sales_coach", card={"title": "测量空间", "socialPost": "下单前先核对门口宽度。"},
            )

        self.assertEqual(chat.status_code, 200, chat.json)
        self.assertEqual(chat.json["messages"][-1]["card"]["source"], "model")
        self.assertEqual(converted.status_code, 200, converted.json)
        self.assertEqual(converted.json["card"]["source"], "model")
        self.assertEqual(len(requests), 2)
        self.assertIn("下单前先核对门口宽度", requests[1]["messages"][1]["content"])

    def test_unrelated_seed_is_not_used_for_custom_question(self):
        unrelated = {
            "kind": "sales_script",
            "title": "顾客说网上同款便宜一半怎么自然回应",
            "payload": {"sayDirectly": "普洱喝着不对可以换。"},
        }
        query = "顾客不懂茶，看着茶单不知道怎么点，怎么帮他选择？"
        self.assertIsNone(daily_assistant._pick_best_asset([unrelated], query, "sales_coach"))
        self.assertIs(daily_assistant._pick_best_asset([unrelated], "顾客说网上同款便宜一半怎么回", "sales_coach"), unrelated)
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            result = post(self.client, "agent/consult", mode="sales_coach", query=query, requestKey=uuid.uuid4().hex)
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json["card"]["source"], "cold_start")
        self.assertNotIn("普洱", result.json["card"]["sayDirectly"])
        self.assertNotIn("随时找我处理", result.json["card"]["sayDirectly"])

    def test_residue_question_and_reply_stay_together_through_review(self):
        industry = "蔬菜 / 生鲜商超"
        asset_id = "inc-" + uuid.uuid4().hex
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            home = post(self.client, "agent/profile/quick", industry=industry, businessRole="staff_sales").json
        lead = home["recommendations"][0]
        # An industry recommendation can finish generating while the first reply is on screen.
        payload = {
            "scenario": "顾客反复问“这菜打药了吗”，犹豫不敢买",
            "sayDirectly": "我们每天基地直采，每批都有检测报告，保证零农残。",
            "followUp": "要不给您称点小葱？",
        }
        with db(True) as c:
            c.execute("""INSERT INTO knowledge_asset
                (id,tenant,industry,kind,title,payload,source_url,updated)
                VALUES (?,?,?,'sales_script',?,?,'auto://incubated',?)""",
                (asset_id, self.tenant, industry, "应对担心农药残留", json.dumps(payload), studio.now()))
        with db() as c:
            library = daily_assistant.build_recommendations(c, vars(studio), self.tenant,
                {"industry": industry, "businessRole": "staff_sales"}, limit=50)
        asset = next(item for item in library if item.get("assetId") == asset_id)
        self.assertNotIn(asset["title"], [r["title"] for r in home["recommendations"]])
        rec = asset
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            self.assertEqual(self.client.get("/api/agent").json["recommendations"][0]["homeKey"], lead["homeKey"])
            self.assertIn("这菜", rec["title"])
            self.assertIn("？", rec["title"])
            self.assertNotIn("应对", rec["title"] + rec["query"])
            self.assertIn("农残", rec["copyText"])
            self.assertIn("这批", rec["copyText"])
            self.assertIn("有没有", rec["copyText"])
            body = dict(mode=rec["mode"], assetId=asset_id, query=rec["query"], requestKey=uuid.uuid4().hex)
            result = post(self.client, "agent/consult", **body).json
            card = result["conversation"]["messages"][-1]["card"]
            self.assertEqual(card["sayDirectly"], rec["copyText"])
            self.assertEqual(card["title"], rec["title"])
            self.assertIn("批次", card["whyExplain"])
            self.assertTrue(any("报告" in row["label"] for row in card["nextReplies"]))
            self.assertTrue(any("查不到" in row["label"] for row in card["nextReplies"]))
            public = card["sayDirectly"] + card["followUp"] + "".join(row["text"] for row in card["nextReplies"])
            self.assertNotRegex(public, "最在意|预算|价格|小葱|零农残|每批都有|基地直采|盐水")
            replay = post(self.client, "agent/consult", **body).json
            self.assertEqual(replay["conversation"]["id"], result["conversation"]["id"])
            self.assertEqual(replay["consultQuota"]["used"], home["consultQuota"]["used"] + 1)

    def test_residue_in_free_text_precedes_generic_sales_questions(self):
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            post(self.client, "agent/profile/quick", industry="蔬菜 / 生鲜商超", businessRole="staff_sales")
            for query in ("顾客问这菜打药了吗，怎么回？", "这么便宜，会不会有农残？", "应对担心农药残留"):
                with self.subTest(query=query):
                    result = post(self.client, "agent/consult", mode="sales_coach", query=query)
                    self.assertEqual(result.status_code, 200)
                    reply = result.json["card"]["sayDirectly"]
                    self.assertIn("检测", reply)
                    self.assertNotRegex(reply, "预算|最在意|合适选择|款式")

    def test_pasted_customer_question_gets_a_reply_and_not_a_production_task(self):
        from server import intent_router
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            post(self.client, "agent/profile/quick", industry="蔬菜 / 生鲜商超", businessRole="staff_sales")
            conversation = post(self.client, "agent/conversations").json["id"]
            result = post(self.client, f"agent/conversations/{conversation}/messages",
                          text="这菜打过药吗？我有点担心农药残留。", requestKey=uuid.uuid4().hex)
            self.assertEqual(result.json["tasks"], [])
            card = result.json["messages"][-1]["card"]
            self.assertEqual(card["mode"], "sales_coach")
            self.assertIn("检测记录", card["sayDirectly"])
        for text in ("这菜打过药吗？", "有农药残留吗？", "我担心农残"):
            self.assertEqual(intent_router.classify_fast(text).get("mode"), "sales_coach")
        for text in ("给顾客科普一下农残是什么", "小猫打过药吗？", "做一张讲农残的海报"):
            self.assertNotEqual(intent_router.classify_fast(text).get("mode"), "sales_coach")

    def test_sales_examples_keep_the_customer_words_and_skip_unmatched_topics(self):
        industry = "烧烤 / 夜宵"
        with db(True) as c:
            for title, scenario in [("应对嫌贵", "客人说：“你家羊肉串比隔壁贵两块。”"),
                                    ("应对特殊要求", "顾客提出一项不明确的要求")]:
                c.execute("""INSERT INTO knowledge_asset
                    (id,tenant,industry,kind,title,payload,source_url,updated)
                    VALUES (?,?,?,'sales_script',?,?,'auto://incubated',?)""",
                    (studio.ident(), self.tenant, industry, title,
                     json.dumps({"scenario": scenario, "sayDirectly": "本店全部包退换。"}), studio.now()))
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            home = post(self.client, "agent/profile/quick", industry=industry, businessRole="staff_sales").json
            self.assertNotIn("你家羊肉串比隔壁贵两块。", [r["title"] for r in home["recommendations"]])
            with db() as c:
                library = daily_assistant.build_recommendations(c, vars(studio), self.tenant,
                    {"industry": industry, "businessRole": "staff_sales"}, limit=50)
            rec = next(r for r in library if r["title"] == "你家羊肉串比隔壁贵两块。")
            self.assertIn("分量", rec["copyText"])
            self.assertNotIn("包退换", rec["copyText"])
            other = self.client.get("/api/agent?refresh=1").json["recommendations"][0]
            self.assertNotIn("应对", other["title"])

    def test_seed_recommendation_does_not_copy_unconfirmed_return_policy(self):
        profile = {"industry": "茶叶 / 普洱", "product": "茶", "businessRole": "staff_sales"}
        with db() as c:
            recommendations = daily_assistant.build_recommendations(c, vars(studio), self.tenant, profile, limit=50)
        seed = next(item for item in recommendations if item["id"] == "seed-tea-script-price")
        self.assertNotIn("随时来找我换", seed["copyText"])
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            response = post(
                self.client, "agent/consult", mode="sales_coach", assetId=seed["id"],
                query=seed["query"], requestKey=uuid.uuid4().hex,
            )
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json["card"]["source"], "cold_start")
        self.assertNotIn("随时来找我换", response.json["card"]["sayDirectly"])

    def test_unconfirmed_promises_are_removed_from_the_model_reply(self):
        card = {
            "title": "比较沙发价格",
            "sayDirectly": "两款差了1000元，我们先核对规格。咱店里包送货安装。",
            "followUp": "您方便把链接发我吗？",
            "nextReplies": [{"label": "包送吗？", "text": "包送货安装。"}],
        }
        query = "顾客说店里沙发4800元，网上相似款3800元，运费还没核实，怎么回？"
        with patch("server.model.route", side_effect=self.config), patch(
            "server.model.urllib.request.urlopen", side_effect=lambda request, timeout: self.model_response(card)
        ):
            result = post(self.client, "agent/consult", mode="sales_coach", query=query, requestKey=uuid.uuid4().hex)
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json["card"]["source"], "model")
        self.assertIn("1000元", result.json["card"]["sayDirectly"])
        self.assertNotIn("包送货", result.json["card"]["sayDirectly"])
        self.assertFalse(result.json["card"].get("nextReplies"))
        self.assertEqual(
            daily_assistant._ground_sales_text("我们包送货。", "顾客问你们包送货吗？", {}, []), ""
        )
        self.assertEqual(
            daily_assistant._ground_sales_text("我们包送货。", "我们店包送货，客户说价格贵。", {}, []), "我们包送货。"
        )
