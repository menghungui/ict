import os
import re
import unittest
from unittest.mock import patch

from style import style_reply, style_post


class StyleReplyTests(unittest.TestCase):
    def test_markdown_stars_are_removed_from_speech(self):
        result = style_reply("**血压 160/100**", use_llm=False)
        self.assertNotIn("*", result["speak_text"])
        self.assertIn("strip_markdown", result["applied_rules"])

    def test_list_numbers_are_removed_from_speech(self):
        raw = "1. 早上量血压\n2. 中午量血压\n3. 晚上量血压"
        result = style_reply(raw, use_llm=False)
        speak = result["speak_text"]
        self.assertIsNone(re.search(r"\d+\s*[.、]", speak))
        self.assertIn("strip_list_markers", result["applied_rules"])
        self.assertIn("早上量血压", speak)

    def test_parentheses_content_is_removed_from_speech(self):
        result = style_reply("血压有点高（昨天量的）", use_llm=False)
        self.assertNotIn("昨天量的", result["speak_text"])
        self.assertIn("strip_parentheses", result["applied_rules"])

    def test_written_blood_pressure_phrase_is_replaced(self):
        result = style_reply("建议您及时监测血压变化", use_llm=False)
        self.assertIn("您量一下血压", result["speak_text"])
        self.assertIn("written_phrases", result["applied_rules"])

    def test_blood_pressure_pair_is_spoken_in_chinese(self):
        result = style_reply("血压 160/100", use_llm=False)
        self.assertIn("高压一百六", result["speak_text"])
        self.assertIn("低压一百", result["speak_text"])
        self.assertIn("speech_numbers", result["applied_rules"])

    def test_time_is_spoken_in_chinese(self):
        result = style_reply("明天08:00量血压", use_llm=False)
        self.assertIn("早上八点", result["speak_text"])
        self.assertIn("speech_time", result["applied_rules"])

    def test_long_sentence_is_split_within_twenty_chars(self):
        raw = (
            "今天天气很好我们一起去公园散步顺便看看花然后回家吃饭休息一下"
            "准备明天的活动"
        )
        result = style_reply(raw, use_llm=False)
        sentences = [part for part in result["speak_text"].split("。") if part]
        self.assertGreater(len(sentences), 1)
        for sentence in sentences:
            self.assertLessEqual(len(sentence) + 1, 20)
        self.assertIn("sentence_split", result["applied_rules"])

    def test_emoji_are_removed_from_speech(self):
        result = style_reply("记得量血压😀👍", use_llm=False)
        self.assertNotIn("😀", result["speak_text"])
        self.assertNotIn("👍", result["speak_text"])
        self.assertIn("strip_emoji", result["applied_rules"])

    def test_url_is_removed_from_speech(self):
        result = style_reply("详情看 https://example.com/a?x=1 或者问医生", use_llm=False)
        self.assertNotIn("http", result["speak_text"])
        self.assertNotIn("example.com", result["speak_text"])
        self.assertIn("strip_url", result["applied_rules"])

    def test_elf_greeting_is_warm(self):
        result = style_reply("您好，今天感觉怎么样？", role="elf", use_llm=False)
        self.assertTrue("咱们" in result["speak_text"] or "呀" in result["speak_text"])
        self.assertLessEqual(result["speak_text"].count("！"), 1)
        self.assertIn("elf_tone", result["applied_rules"])

    def test_elf_does_not_stack_particles(self):
        """「呢呀」叠用是病句（2026-11-18 修）。

        老写法把「我在呢，您慢慢说。」变成「我在呢呀，您慢慢说。」，
        播报出来两个句末语气词连着，听着就是机器串词。
        """
        result = style_reply("我在呢，您慢慢说。", role="elf", use_llm=False)
        self.assertNotIn("呢呀", result["speak_text"])
        self.assertIn("呀", result["speak_text"])
        self.assertIn("我在呀", result["speak_text"])

    def test_elf_is_not_playful_for_transactional_content(self):
        result = style_reply("请尽快缴费，金额100元", role="elf", use_llm=False)
        self.assertIn("transactional_guard", result["applied_rules"])
        self.assertNotIn("咱们", result["final_text"])
        self.assertNotIn("呀", result["speak_text"])

    def test_120_is_not_removed(self):
        result = style_reply("紧急情况请打120", use_llm=False)
        self.assertIn("120", result["speak_text"])
        self.assertIn("120", result["final_text"])

    def test_numbers_are_preserved_in_both_texts(self):
        result = style_reply("血压160/100，3天内复测", use_llm=False)
        for number in ("160", "100", "3"):
            self.assertIn(number, result["final_text"])
        self.assertIn("一百六", result["speak_text"])
        self.assertIn("三天内", result["speak_text"])

    def test_llm_failure_falls_back_to_rule_mode(self):
        with patch.dict(
            os.environ,
            {"MAAS_API_KEY": "", "MAAS_ENDPOINT": ""},
            clear=False,
        ):
            result = style_reply("您好，记得量血压", use_llm=True)
        self.assertEqual(result["mode"], "rule")
        self.assertIn("final_text", result)
        self.assertIn("speak_text", result)

    def test_empty_input_is_safe(self):
        result = style_reply("", use_llm=False)
        self.assertEqual(result["final_text"], "")
        self.assertEqual(result["speak_text"], "")
        self.assertFalse(result["changed"])
        self.assertEqual(result["mode"], "rule")
        self.assertEqual(result["applied_rules"], [])

    def test_main_always_uses_you_honorific(self):
        result = style_reply("你好，我是小智", use_llm=False)
        self.assertNotIn("你", result["speak_text"])
        self.assertIn("您", result["speak_text"])

    def test_gender_pronouns_are_neutralized(self):
        result = style_reply("她会帮您联系家里人", use_llm=False)
        self.assertNotIn("她", result["speak_text"])
        self.assertIn("对方", result["speak_text"])
        self.assertIn("gender_neutral", result["applied_rules"])

    def test_short_written_replacements(self):
        result = style_reply("请立即服用", use_llm=False)
        self.assertIn("马上", result["speak_text"])
        self.assertNotIn("服用", result["speak_text"])

    def test_elf_never_uses_more_than_one_exclamation(self):
        result = style_reply("太好了！！！", role="elf", use_llm=False)
        self.assertLessEqual(result["speak_text"].count("！"), 1)
        self.assertTrue("呀" in result["speak_text"] or "咱们" in result["speak_text"])

    def test_markdown_link_keeps_label(self):
        result = style_reply("[点这里](https://example.com/x)", use_llm=False)
        self.assertIn("点这里", result["speak_text"])
        self.assertNotIn("http", result["speak_text"])

    def test_english_words_are_removed(self):
        result = style_reply("血压稳定 OK", use_llm=False)
        self.assertNotIn("OK", result["speak_text"])
        self.assertIn("strip_english", result["applied_rules"])

    def test_use_llm_none_without_key_uses_rule_mode(self):
        with patch.dict(
            os.environ,
            {"MAAS_API_KEY": "", "MAAS_ENDPOINT": ""},
            clear=False,
        ):
            result = style_reply("记得量血压", use_llm=None)
        self.assertEqual(result["mode"], "rule")

    def test_transactional_guard_applies_to_main_role_too(self):
        result = style_reply("请到医院挂号", role="main", use_llm=False)
        self.assertIn("transactional_guard", result["applied_rules"])
        self.assertNotIn("咱们", result["speak_text"])
        self.assertNotIn("呀", result["speak_text"])

    def test_comma_sentences_are_split_within_limit(self):
        raw = (
            "请记得早上量一次血压，中午量一次血压，"
            "晚上量一次血压，还要把结果写在纸上"
        )
        result = style_reply(raw, use_llm=False)
        sentences = [part for part in result["speak_text"].split("。") if part]
        for sentence in sentences:
            self.assertLessEqual(len(sentence) + 1, 20)

    def test_result_has_fixed_fields(self):
        result = style_reply("记得量血压", use_llm=False)
        self.assertEqual(
            set(result),
            {
                "final_text",
                "speak_text",
                "changed",
                "applied_rules",
                "mode",
                "confidence",
            },
        )
        self.assertGreaterEqual(result["confidence"], 0.0)
        self.assertLessEqual(result["confidence"], 1.0)


class CriticalNumberTests(unittest.TestCase):
    """模型改写不得篡改读数。这里是防线的单测。"""

    def test_bp_reading_is_extracted(self):
        from style import _critical_numbers
        self.assertEqual(
            _critical_numbers("血压160/100时请遵医嘱"), {"160", "100"}
        )

    def test_time_and_date_are_not_readings(self):
        from style import _critical_numbers
        # 20:00 的 20、2026年11月7号的日期都不算读数，改写成「晚上八点」是正常的。
        self.assertEqual(
            _critical_numbers("2026年11月7号晚上20:00量了160/100"),
            {"160", "100"},
        )

    def test_decimal_always_counts(self):
        from style import _critical_numbers
        # 3.2 这种血糖值比两位数还关键，不能因为小于 11 就放过。
        self.assertIn("3.2", _critical_numbers("血糖3.2偏低"))

    def test_tampered_reading_is_rejected(self):
        from style import _critical_numbers_kept
        self.assertFalse(
            _critical_numbers_kept("血压160/100", "血压60/100，注意休息")
        )

    def test_changed_decimal_is_rejected(self):
        from style import _critical_numbers_kept
        self.assertFalse(_critical_numbers_kept("血糖3.2偏低", "血糖5.2偏低"))

    def test_kept_reading_passes(self):
        from style import _critical_numbers_kept
        self.assertTrue(
            _critical_numbers_kept("血压160/100", "血压到160/100，听医生的")
        )

    def test_small_ordinals_may_be_rewritten(self):
        from style import _critical_numbers_kept
        # 序号 1/2/3 改写成「第一条」属于正常口语化，不该拦。
        self.assertTrue(
            _critical_numbers_kept("1. 每日2次 2. 多喝水", "每天两回。多喝水。")
        )


class NeedLlmTests(unittest.TestCase):
    """什么时候值得等模型：短句不值得，长句和带结构的才调。"""

    def test_short_reply_skips_llm(self):
        from style import _need_llm
        self.assertFalse(_need_llm("好的，我帮您打开交电费。"))

    def test_long_reply_uses_llm(self):
        from style import _need_llm
        self.assertTrue(_need_llm("血压偏高的时候要注意休息，每天按时吃药，不要自己停药，有不舒服及时去医院看看。" * 2))

    def test_markdown_reply_uses_llm(self):
        from style import _need_llm
        self.assertTrue(_need_llm("**建议**多喝水"))


class PostStyleTests(unittest.TestCase):
    """发帖改写：只去填充词与超长截断，不改老人原意。"""

    def test_fillers_removed(self):
        result = style_post("嗯，那个，我今天去公园了，然后然后碰见老王")
        self.assertNotIn("嗯", result["text"])
        self.assertNotIn("那个", result["text"])
        self.assertNotIn("然后然后", result["text"])
        self.assertIn("碰见老王", result["text"])

    def test_legitimate_reduplication_kept(self):
        self.assertIn("看看", style_post("看看今天天气")["text"])
        self.assertIn("坐坐", style_post("进来坐坐")["text"])

    def test_short_post_untouched(self):
        text = "家里灯泡坏了，够不着，谁家有梯子借我用用"
        self.assertEqual(style_post(text)["text"], text)

    def test_markdown_and_url_stripped(self):
        result = style_post("**急** 我家水管漏了 https://example.com/x 谁来帮忙")
        self.assertNotIn("*", result["text"])
        self.assertNotIn("http", result["text"])
        self.assertIn("水管漏了", result["text"])

    def test_long_post_truncated(self):
        raw = "我今天早上起来以后先去公园转了一圈然后又去菜市场买了点菜回来做饭" * 3
        result = style_post(raw, limit=40)
        self.assertTrue(result["truncated"])
        self.assertLessEqual(len(result["text"]), 40)

    def test_truncate_prefers_punctuation(self):
        result = style_post("一二三四五六七八九十，十一十二", limit=12)
        self.assertFalse(result["text"].endswith("，"))

    def test_empty_returns_empty(self):
        result = style_post("   ")
        self.assertEqual(result["text"], "")
        self.assertFalse(result["changed"])

    def test_non_str_input(self):
        self.assertEqual(style_post(None)["text"], "")

    def test_trailing_period_removed(self):
        self.assertEqual(style_post("今天天气不错。")["text"], "今天天气不错")

    def test_orig_len_reported(self):
        self.assertEqual(style_post("  今天天气不错  ")["orig_len"], 6)


class SpeechBreakTests(unittest.TestCase):
    """播报断句：孤零零的「时」要补成「的时候」，否则 TTS 连读成一串。"""

    def test_bare_shi_becomes_de_shihou(self):
        result = style_reply("高压一百六时要注意", use_llm=False)
        self.assertEqual(result["speak_text"], "高压一百六的时候要注意。")

    def test_screen_text_keeps_original(self):
        # 只在播报文本改，屏幕上保持原样
        result = style_reply("高压一百六时要注意", use_llm=False)
        self.assertEqual(result["final_text"], "高压一百六时要注意。")

    def test_word_shihou_untouched(self):
        result = style_reply("血压高的时候别干活", use_llm=False)
        self.assertEqual(result["speak_text"], "血压高的时候别干活。")

    def test_word_shijian_untouched(self):
        result = style_reply("时间是八点", use_llm=False)
        self.assertEqual(result["speak_text"], "时间是八点。")

    def test_word_xiaoshi_untouched(self):
        result = style_reply("一个小时以后", use_llm=False)
        self.assertEqual(result["speak_text"], "一个小时以后。")

    def test_hundred_sixty_untouched(self):
        result = style_reply("一百六十", use_llm=False)
        self.assertEqual(result["speak_text"], "一百六十。")


if __name__ == "__main__":
    unittest.main()