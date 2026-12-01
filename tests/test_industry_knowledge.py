"""Exercise the public catalog, topic selection, evidence and publication controls."""

import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio
from server import daily_assistant as daily
from server.industries import INDUSTRY_PRESETS


class IndustryKnowledgeTests(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.tenant = self.client.get("/api/state").json["workspace"]

    def test_every_preset_has_distinct_offline_topics(self):
        catalog = json.loads((Path(daily.__file__).parent / "data/industry_knowledge.json").read_text())
        self.assertEqual(set(catalog["topics"]), {p["id"] for p in INDUSTRY_PRESETS})
        with studio.db() as db:
            for p in INDUSTRY_PRESETS:
                rows = daily.query_assets(db, self.tenant, p["label"], kinds={"science"})
                self.assertGreaterEqual(len({r["title"] for r in rows}), 2, p["id"])
                self.assertEqual({r["industry"] for r in rows}, {p["label"]})
                for topic in catalog["topics"][p["id"]]:
                    row = next(r for r in rows if r["id"] == f"topic-{p['id']}-{topic['slug']}")
                    self.assertEqual(len(set(row["payload"]["keyPoints"])), 3)
                    self.assertEqual(row["evidenceType"], "public_source" if topic.get("source") else "editorial")
                    if topic.get("source"):
                        self.assertIn(topic["source"], catalog["sources"])
                        self.assertTrue(row["sourceUrl"].startswith("https://"))
            alias = daily.query_assets(db, self.tenant, "街口奶茶店", kinds={"science"})
            self.assertEqual({r["industry"] for r in alias}, {"奶茶 / 果饮"})

    def test_topic_from_home_survives_conversion_and_respects_review(self):
        home = post(self.client, "agent/profile/quick", industry="补胎", businessRole="store_owner").json
        picks = next(s["picks"] for s in home["scenarios"] if s["id"] == "knowledge")
        pick = next(p for p in picks if p.get("assetId") == "topic-auto_repair-pressure")
        with patch.object(daily, "_try_model_consult", side_effect=AssertionError("selected editorial topic should already be complete")):
            reply = post(self.client, "agent/consult", mode="knowledge", query=pick["query"], assetId=pick["assetId"]).json
            card = reply["card"]
            self.assertEqual(card["sourceLink"], "https://www.nhtsa.gov/vehicle-safety/tires")
            self.assertEqual(card["assetId"], pick["assetId"])
            image = post(self.client, "agent/consult/convert", card=card, targetKind="knowledge_diagram",
                         conversation=reply["conversation"]["id"]).json["knowledgeCard"]
            self.assertEqual(image["sourceCard"]["keyPoints"], card["keyPoints"])
        with studio.db() as db:
            db.execute("SAVEPOINT knowledge_test")
            try:
                db.execute("UPDATE knowledge_asset SET review_status='disabled' WHERE id=?", (pick["assetId"],))
                daily.seed_assets(db)
                available = daily.query_assets(db, self.tenant, "补胎")
                self.assertNotIn(pick["assetId"], {r["id"] for r in available})
            finally:
                db.execute("ROLLBACK TO knowledge_test")
                db.execute("RELEASE knowledge_test")
