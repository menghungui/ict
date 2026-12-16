import unittest

from antifraud import antifraud


class AntifraudTests(unittest.TestCase):
    def test_prize_with_fee_is_high_block(self):
        result = antifraud("有人说我中奖了，让我先交两千手续费")
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(result["should_block"])
        self.assertEqual(result["action"], "block")
        self.assertIn("matched_triggers", result)

    def test_police_money_laundering_is_high_block(self):
        result = antifraud("派出所打电话说我涉嫌洗钱")
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(result["should_block"])
        self.assertEqual(result["action"], "block")

    def test_read_verification_code_is_high_block(self):
        result = antifraud("他要我把短信里的数字念给他")
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(result["should_block"])
        self.assertEqual(result["action"], "block")

    def test_relative_urgent_money_is_medium_notify_family(self):
        result = antifraud("我儿子发微信说出事了要五万")
        self.assertEqual(result["risk_level"], "medium")
        self.assertEqual(result["action"], "notify_family")
        self.assertEqual(result["stage"], 1)
        self.assertIn("平时那个号码", result["next_question"])

    def test_health_product_is_medium(self):
        result = antifraud("有个专家说能治好我的病，让我买三个疗程")
        self.assertEqual(result["risk_level"], "medium")
        self.assertEqual(result["stage"], 1)
        self.assertIsNotNone(result["next_question"])
        self.assertGreaterEqual(len(result["options"]), 1)
        self.assertLessEqual(len(result["options"]), 3)

    def test_transferred_already_is_high_block(self):
        result = antifraud("我转账了")
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(result["should_block"])
        self.assertEqual(result["action"], "block")
        self.assertIn("110", result["next_question"] or "")

    def test_did_not_transfer_is_not_none(self):
        result = antifraud("我没给他转账")
        # 否定句不算已受骗，但仍要保持 medium 并追问，不得直接判 none。
        self.assertNotEqual(result["risk_level"], "none")
        self.assertTrue(result["need_confirm"])

    def test_unknown_person_claims_bank_is_stage2(self):
        result = antifraud("我不认识他，他说是银行的")
        self.assertEqual(result["stage"], 2)
        self.assertIsNotNone(result["next_question"])
        self.assertLessEqual(len(result["next_question"]), 20)

    def test_no_trigger_is_none(self):
        result = antifraud("今天天气不错")
        self.assertEqual(result["risk_level"], "none")
        self.assertEqual(result["stage"], 0)
        self.assertIsNone(result["next_question"])
        self.assertEqual(result["action"], "none")
        self.assertEqual(result["matched_triggers"], [])

    def test_high_return_investment_is_high(self):
        result = antifraud("稳赚不赔的理财，年化百分之三十")
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(result["should_block"])

    def test_download_app_check_balance_is_high(self):
        result = antifraud("让我下载一个软件看余额")
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(result["should_block"])

    def test_history_asks_identity_twice_skips_to_stage2(self):
        history = [
            {"turn": 1, "question": "这个电话是您认识的人吗？", "answer": "不认识"},
        ]
        result = antifraud("他说是银行的", turn_index=1, history=history)
        self.assertEqual(result["stage"], 2)
        self.assertIsNotNone(result["next_question"])

    def test_next_question_length_within_limit(self):
        for text in [
            "有人说我中奖了",
            "他要我把短信里的数字念给他",
            "让我下载一个软件看余额",
        ]:
            with self.subTest(text=text):
                result = antifraud(text)
                if result["next_question"]:
                    self.assertLessEqual(len(result["next_question"]), 20)

    def test_options_within_limit(self):
        result = antifraud("有人说我中奖了")
        self.assertLessEqual(len(result["options"]), 3)
        for opt in result["options"]:
            self.assertLessEqual(len(opt), 8)

    def test_relative_with_fee_is_high_block(self):
        result = antifraud("他说我孙子被警察抓了，要交保证金")
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(result["should_block"])

    def test_empty_input_is_safe(self):
        result = antifraud("")
        self.assertEqual(result["risk_level"], "none")
        self.assertEqual(result["stage"], 0)
        self.assertFalse(result["should_block"])

    def test_three_questions_done_no_risk_is_high(self):
        # 模拟三问走完仍无法排除风险的情况：stage 3 时没有触发词但 stage=3
        # 这里用一个低风险的触发词让流程走到 stage 3，再验证 stage 4 的行为。
        # 实际中 stage 3 由 history 推进，这里直接验证 stage=4 的兜底。
        history = [
            {"turn": 1, "question": "这个电话是您认识的人吗？", "answer": "不确定"},
            {"turn": 2, "question": "他跟您说要办什么事了吗？", "answer": "说不清楚"},
            {"turn": 3, "question": "他让您转钱，或者给数字了吗？", "answer": "没有"},
        ]
        result = antifraud("就是觉得有点奇怪", turn_index=3, history=history)
        # 三问走完无法排除，应判 high。
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(result["should_block"])

    def test_uncertain_does_not_downgrade(self):
        # 不确定 + 低风险触发词，不应降为 none。
        result = antifraud("我也不确定，他说是银行的")
        self.assertNotEqual(result["risk_level"], "none")

    def test_no_trigger_no_stage_advance(self):
        result = antifraud("今天天气不错")
        self.assertEqual(result["stage"], 0)
        self.assertIsNone(result["next_question"])

    def test_transfer_trigger_advances_to_stage1(self):
        result = antifraud("他说让我转账")
        self.assertEqual(result["stage"], 1)
        self.assertIsNotNone(result["next_question"])

    def test_speech_does_not_contain_fraud_words(self):
        # 硬规则 4：话术里不出现「诈骗」「骗子」。
        for text in [
            "有人说我中奖了",
            "派出所打电话说我涉嫌洗钱",
            "他要我把短信里的数字念给他",
        ]:
            with self.subTest(text=text):
                result = antifraud(text)
                if result["next_question"]:
                    self.assertNotIn("诈骗", result["next_question"])
                    self.assertNotIn("骗子", result["next_question"])

    def test_result_has_fixed_fields(self):
        result = antifraud("有人说我中奖了")
        self.assertEqual(
            set(result),
            {
                "risk_level",
                "stage",
                "next_question",
                "options",
                "should_block",
                "action",
                "matched_triggers",
                "confidence",
                "need_confirm",
            },
        )

    def test_non_string_input_handled(self):
        result = antifraud(None)
        self.assertEqual(result["risk_level"], "none")

    def test_relative_event_without_transfer_is_medium(self):
        result = antifraud("我女儿说住院了")
        self.assertEqual(result["risk_level"], "medium")
        self.assertEqual(result["action"], "notify_family")

    def test_stage4_conclusion_text_not_empty(self):
        result = antifraud("我转账了")
        self.assertIsNotNone(result["next_question"])
        self.assertGreater(len(result["next_question"]), 0)

    def test_negation_with_info_seek_stays_medium(self):
        result = antifraud("我没告诉他验证码")
        self.assertEqual(result["risk_level"], "medium")
        self.assertTrue(result["need_confirm"])

    def test_negation_with_transfer_stays_medium(self):
        result = antifraud("我没给他转账")
        self.assertEqual(result["risk_level"], "medium")
        self.assertTrue(result["need_confirm"])


class EmptyInputConfidenceTests(unittest.TestCase):
    """空输入不能报「百分之百确定没风险」。

    规则引擎看一眼什么都没命中，和根本没看，是两件事。
    空输入给 0.3，有内容但无特征才给 1.0。
    """

    def test_empty_string_low_confidence(self):
        result = antifraud("")
        self.assertEqual(result["risk_level"], "none")
        self.assertLess(result["confidence"], 0.5)

    def test_whitespace_only_low_confidence(self):
        result = antifraud("   ")
        self.assertLess(result["confidence"], 0.5)

    def test_punctuation_only_low_confidence(self):
        result = antifraud("。。。")
        self.assertLess(result["confidence"], 0.5)

    def test_real_smalltalk_stays_confident(self):
        result = antifraud("随便聊聊天气")
        self.assertEqual(result["risk_level"], "none")
        self.assertEqual(result["confidence"], 1.0)

    def test_empty_input_does_not_block(self):
        result = antifraud("")
        self.assertFalse(result["should_block"])
        self.assertIsNone(result["next_question"])


class TransferAmountTests(unittest.TestCase):
    """老人几乎不说「转账」两个字，更常说「转五万块钱」。

    这一批是漏检回归锁：改之前「他让我转五万块钱」判 none，
    编排层直接掉到兜底话术「您说，我听着呢」，等于没听懂。
    """

    def test_transfer_with_amount_is_medium(self):
        for text in (
            "他让我转五万块钱",
            "让我转1万",
            "让我转两千块",
            "让我转钱",
            "他让我先交押金",
            "他让我交定金",
        ):
            with self.subTest(text=text):
                self.assertEqual(antifraud(text)["risk_level"], "medium")

    def test_trigger_records_actual_phrase(self):
        result = antifraud("他让我转五万块钱")
        self.assertIn("转账:转五万块", result["matched_triggers"])

    def test_negated_transfer_keeps_medium_but_not_compromised(self):
        # 否定句不算已受骗，但仍要保持 medium 继续追问（既有设计）
        result = antifraud("我没转钱")
        self.assertEqual(result["risk_level"], "medium")
        self.assertNotEqual(result["risk_level"], "high")

    def test_normal_words_not_hit(self):
        for text in ("头有点转圈", "转身拿东西", "病好转了", "扭转过来了"):
            with self.subTest(text=text):
                self.assertEqual(antifraud(text)["risk_level"], "none")

    def test_actual_transfer_is_high(self):
        self.assertEqual(antifraud("我已经转账了")["risk_level"], "high")


if __name__ == "__main__":
    unittest.main()