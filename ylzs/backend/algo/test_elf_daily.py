import unittest
from datetime import date

from elf_daily import build_daily_report


class DailyReportTests(unittest.TestCase):
    def test_empty_day_is_calm(self):
        result = build_daily_report([], today=date(2026, 11, 8))
        self.assertEqual(result["tone"], "calm")
        self.assertIn("平平安安", result["text"])
        self.assertTrue(result["text"].endswith("。"))

    def test_none_records_is_safe(self):
        result = build_daily_report(None)
        self.assertTrue(result["text"])

    def test_single_symptom_gets_specific_advice(self):
        records = [{"utterance": "我头晕", "type": "symptom", "symptom": "头晕"}]
        result = build_daily_report(records)
        self.assertIn("头晕", result["text"])
        self.assertIn("血压", result["text"])
        self.assertEqual(result["tone"], "care")

    def test_repeated_symptom_raises_tone(self):
        records = [
            {"type": "symptom", "symptom": "头晕"},
            {"type": "symptom", "symptom": "头晕"},
            {"type": "symptom", "symptom": "头晕"},
        ]
        result = build_daily_report(records)
        self.assertIn("三回", result["text"])
        self.assertIn("不能不当回事", result["text"])

    def test_sentences_are_split_by_period(self):
        records = [{"type": "symptom", "symptom": "头晕"}, {"type": "task", "task": "交电费"}]
        text = build_daily_report(records)["text"]
        self.assertGreaterEqual(text.count("。"), 2)

    def test_fraud_high_becomes_warning(self):
        records = [{"type": "fraud", "risk_level": "high"}]
        result = build_daily_report(records)
        self.assertEqual(result["tone"], "warn")
        self.assertIn("拦住了", result["text"])

    def test_fraud_inferred_from_risk_level(self):
        records = [{"utterance": "有人说我中奖了", "risk_level": "high"}]
        result = build_daily_report(records)
        self.assertEqual(result["tone"], "warn")

    def test_task_is_mentioned(self):
        records = [{"type": "task", "task": "交电费"}]
        result = build_daily_report(records)
        self.assertIn("交电费", result["text"])

    def test_name_prefix_uses_profile(self):
        records = [{"type": "task", "task": "交电费"}]
        result = build_daily_report(records, {"name": "张桂兰"})
        self.assertTrue(result["text"].startswith("张桂兰，"))
        # 称呼后面只能有一个逗号。曾经拼成「张桂兰，，今天…」，
        # 播报时听起来像卡了一下，屏幕上也不好看。
        self.assertNotIn("，，", result["text"])
        self.assertNotIn("，，", result["speak_text"])

    def test_no_medical_terms_leak(self):
        records = [{"type": "symptom", "symptom": "胸闷"}]
        text = build_daily_report(records)["text"]
        for term in ("收缩压", "舒张压", "分级", "指数"):
            self.assertNotIn(term, text)

    def test_speak_text_equals_text(self):
        result = build_daily_report([{"type": "symptom", "symptom": "发烧"}])
        self.assertEqual(result["speak_text"], result["text"])

    def test_report_ends_with_contact_hint(self):
        result = build_daily_report([{"type": "task", "task": "交水费"}])
        self.assertIn("喊我", result["text"])


if __name__ == "__main__":
    unittest.main()
