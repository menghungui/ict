import unittest
from datetime import datetime, timedelta, timezone

from timeparse import parse_time

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 11, 7, 16, 20, tzinfo=TZ)


class ParseTimeTests(unittest.TestCase):
    def test_daily_morning_eight(self):
        result = parse_time("每天早上八点", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-08T08:00:00+08:00")
        self.assertEqual(result["repeat"], "daily")
        self.assertGreaterEqual(result["confidence"], 0.9)
        self.assertFalse(result["need_confirm"])

    def test_afternoon_half_past_rolls_to_tomorrow(self):
        result = parse_time("下午三点半", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-08T15:30:00+08:00")
        self.assertEqual(result["repeat"], "none")
        self.assertGreaterEqual(result["confidence"], 0.9)
        self.assertFalse(result["need_confirm"])

    def test_next_wednesday_without_time_defaults_and_confirms(self):
        result = parse_time("下周三", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-11T09:00:00+08:00")
        self.assertEqual(result["repeat"], "none")
        self.assertLessEqual(result["confidence"], 0.7)
        self.assertTrue(result["need_confirm"])

    def test_in_a_while(self):
        result = parse_time("一会儿", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-07T16:30:00+08:00")
        self.assertEqual(result["repeat"], "none")
        self.assertLessEqual(result["confidence"], 0.5)
        self.assertTrue(result["need_confirm"])

    def test_unrecognized_returns_blank_result(self):
        result = parse_time("有空再说吧", NOW, TZ)
        self.assertEqual(
            result,
            {
                "parsed": None,
                "repeat": "none",
                "confidence": 0.0,
                "need_confirm": True,
                "raw_span": "",
            },
        )

    def test_tomorrow_morning_ten(self):
        result = parse_time("明天上午十点", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-08T10:00:00+08:00")
        self.assertEqual(result["repeat"], "none")
        self.assertGreaterEqual(result["confidence"], 0.9)
        self.assertFalse(result["need_confirm"])

    def test_tonight_eight(self):
        result = parse_time("今晚八点", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-07T20:00:00+08:00")
        self.assertEqual(result["repeat"], "none")
        self.assertGreaterEqual(result["confidence"], 0.9)
        self.assertFalse(result["need_confirm"])

    def test_numeric_time_with_minutes_rolls_to_tomorrow(self):
        result = parse_time("8点15分", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-08T08:15:00+08:00")
        self.assertEqual(result["repeat"], "none")
        self.assertGreaterEqual(result["confidence"], 0.9)
        self.assertFalse(result["need_confirm"])

    def test_weekly_wednesday_afternoon(self):
        result = parse_time("每周三下午三点", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-11T15:00:00+08:00")
        self.assertEqual(result["repeat"], "weekly")
        self.assertGreaterEqual(result["confidence"], 0.8)
        self.assertFalse(result["need_confirm"])

    def test_monthly_fifth_morning(self):
        result = parse_time("每月5号上午九点", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-12-05T09:00:00+08:00")
        self.assertEqual(result["repeat"], "monthly")
        self.assertGreaterEqual(result["confidence"], 0.75)
        self.assertFalse(result["need_confirm"])

    def test_workdays_morning(self):
        result = parse_time("工作日早上九点", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-09T09:00:00+08:00")
        self.assertEqual(result["repeat"], "weekdays")
        self.assertGreaterEqual(result["confidence"], 0.9)
        self.assertFalse(result["need_confirm"])

    def test_chinese_numeral_evening(self):
        result = parse_time("晚上十一点", NOW, TZ)
        self.assertEqual(result["parsed"], "2026-11-07T23:00:00+08:00")
        self.assertEqual(result["repeat"], "none")
        self.assertGreaterEqual(result["confidence"], 0.9)
        self.assertFalse(result["need_confirm"])


class RawSpanTests(unittest.TestCase):
    """raw_span 要把原话里的时间表达整段切出来，给后端做确认话术和前端高亮。"""

    def test_relative_date_time_phrase_merged(self):
        # 「后天」「下午」「三点半」是三段分开命中，必须拼回一整段，否则丢掉日期
        result = parse_time("后天下午三点半提醒我吃药", NOW, TZ)
        self.assertEqual(result["raw_span"], "后天下午三点半")

    def test_repeat_prefix_kept(self):
        result = parse_time("每天早上八点吃降压药", NOW, TZ)
        self.assertEqual(result["raw_span"], "每天早上八点")

    def test_weekday_phrase(self):
        result = parse_time("下周三上午十点开会", NOW, TZ)
        self.assertEqual(result["raw_span"], "下周三上午十点")

    def test_no_time_expression_returns_empty(self):
        result = parse_time("提醒我吃药", NOW, TZ)
        self.assertIsNone(result["parsed"])
        self.assertEqual(result["raw_span"], "")

    def test_blood_pressure_digits_not_mistaken_for_time(self):
        # 「160/100」不是时间，不能被切进 raw_span
        result = parse_time("我血压160/100", NOW, TZ)
        self.assertEqual(result["raw_span"], "")

    def test_span_matches_parsed_or_is_empty(self):
        # 有 parsed 才给 span，两者不能一个有一个没有
        for text in ("明天早上七点", "一会儿", "随便说说", "晚上九点"):
            result = parse_time(text, NOW, TZ)
            if result["parsed"]:
                self.assertTrue(result["raw_span"], text)
            else:
                self.assertEqual(result["raw_span"], "", text)


if __name__ == "__main__":
    unittest.main()