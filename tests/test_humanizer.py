"""Unit & integration tests for Humanizer-zh integration in Trupic."""

import unittest
from unittest.mock import patch

from server import humanizer, wenan


class HumanizerZhTests(unittest.TestCase):
    def test_strips_customer_service_and_hype_while_keeping_facts(self):
        raw = (
            "好问题！以下是为您整理的话术：随着茶饮市场的不断发展，"
            "我们家**古树熟普**每饼 198 元，支持进店免费试喝，充分彰显了团队对品质的不懈追求。"
            "希望这对您有所帮助！"
        )
        cleaned = humanizer.humanize_text(raw)
        self.assertIn("古树熟普", cleaned)
        self.assertIn("198 元", cleaned)
        self.assertIn("进店免费试喝", cleaned)
        self.assertNotIn("好问题", cleaned)
        self.assertNotIn("以下是为您整理", cleaned)
        self.assertNotIn("随着茶饮市场的不断发展", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertNotIn("充分彰显了", cleaned)
        self.assertNotIn("希望这对您有所帮助", cleaned)

    def test_strips_decorative_emojis_and_closing_cliches(self):
        raw = "🚀 明天开始全天 7.8 折，仅限菜品。总而言之，让我们拭目以待，期待更多可能！"
        cleaned = humanizer.humanize_text(raw)
        self.assertIn("7.8 折", cleaned)
        self.assertIn("仅限菜品", cleaned)
        self.assertFalse(cleaned.startswith("🚀"))
        self.assertNotIn("拭目以待", cleaned)
        self.assertNotIn("期待更多可能", cleaned)

    def test_preserves_uncertainty_negation_and_compliance(self):
        raw = "在活动开启的情况下，也许可能会提升老客回头率，但目前尚未验证。"
        cleaned = humanizer.humanize_text(raw)
        self.assertIn("可能", cleaned)
        self.assertIn("尚未验证", cleaned)
        self.assertNotIn("也许可能", cleaned)

    def test_humanize_card_preserves_compliance_and_fictional_tag(self):
        card = {
            "mode": "sales_coach",
            "title": "✨ 顾客嫌贵怎么回",
            "sayDirectly": "好问题！这饼熟普 168 元，您先喝一口看看顺不顺口。希望这对您有所帮助！",
            "whyExplain": "值得一提的是，先试喝再谈价更容易建立信任。",
            "followUp": "您平时是自己喝还是送朋友？",
            "complianceNotice": "【虚构情景示例】具体以正式条款为准。",
        }
        out = humanizer.humanize_card(card)
        self.assertEqual(out["title"], "顾客嫌贵怎么回")
        self.assertEqual(out["sayDirectly"], "这饼熟普 168 元，您先喝一口看看顺不顺口。")
        self.assertEqual(out["whyExplain"], "先试喝再谈价更容易建立信任。")
        self.assertEqual(out["complianceNotice"], "【虚构情景示例】具体以正式条款为准。")

    def test_wenan_instructions_include_humanizer_guidance(self):
        plan = {
            "kind": "poster",
            "original": "给古树熟普做一张朋友圈海报",
            "profile": {"industry": "茶叶 / 普洱"},
        }
        prompt = wenan.instructions(plan)
        self.assertIn("Humanizer-zh", prompt)
        self.assertIn("赋能", prompt)

    def test_ai_slop_detector(self):
        issues = humanizer.ai_slop_issues("我们将全方位赋能商家，打造**闭环**生态，让我们拭目以待。")
        self.assertIn("赋能", issues)
        self.assertIn("闭环", issues)
        self.assertIn("装饰性粗体", issues)
        self.assertEqual(humanizer.ai_slop_issues("这饼熟普 168 元，进店可以先试喝一口。"), [])


if __name__ == "__main__":
    unittest.main()
