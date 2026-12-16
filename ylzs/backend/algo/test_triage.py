import unittest
from datetime import date, timedelta

from triage import triage


def history_item(symptom: str, days_ago: int, level: str = "observe") -> dict:
    return {
        "symptom": symptom,
        "date": (date.today() - timedelta(days=days_ago)).isoformat(),
        "level": level,
    }


class TriageTests(unittest.TestCase):
    def test_dizziness_is_observe_with_followup(self):
        result = triage("我头晕")
        self.assertEqual(result["level"], "observe")
        self.assertEqual(result["symptom"], "头晕")
        self.assertEqual(result["escalate_to"], "none")
        self.assertIsNotNone(result["followup"])
        self.assertIn("转圈", result["followup"])
        self.assertTrue(result["need_confirm"])

    def test_chest_sweat_and_shoulder_pain_is_urgent(self):
        result = triage("我胸口闷，还出汗，左肩膀也疼")
        self.assertEqual(result["level"], "urgent")
        self.assertEqual(result["symptom"], "胸闷")
        self.assertEqual(result["escalate_to"], "120")
        self.assertIsNone(result["followup"])
        self.assertIn("U1", result["reason"])
        self.assertGreaterEqual(result["confidence"], 0.9)

    def test_fall_cannot_get_up_is_urgent(self):
        result = triage("昨天摔了一跤，起不来")
        self.assertEqual(result["level"], "urgent")
        self.assertEqual(result["symptom"], "摔倒")
        self.assertEqual(result["escalate_to"], "120")
        self.assertIsNone(result["followup"])
        self.assertIn("U3", result["reason"])

    def test_fall_claiming_fine_is_at_least_remind(self):
        result = triage("昨天摔了一跤，没事")
        self.assertEqual(result["level"], "remind")
        self.assertEqual(result["symptom"], "摔倒")
        self.assertEqual(result["escalate_to"], "family")
        self.assertIn("R4", result["reason"])
        self.assertIsNotNone(result["followup"])

    def test_dizziness_for_several_days_is_remind(self):
        result = triage("我头晕，好几天了")
        self.assertEqual(result["level"], "remind")
        self.assertEqual(result["symptom"], "头晕")
        self.assertEqual(result["escalate_to"], "family")
        self.assertIn("R2", result["reason"])

    def test_dismissive_words_do_not_downgrade_danger(self):
        result = triage("没事没事，就是有点胸闷喘不上气")
        self.assertEqual(result["level"], "urgent")
        self.assertEqual(result["escalate_to"], "120")
        self.assertEqual(result["symptom"], "胸闷")
        self.assertIsNone(result["followup"])
        self.assertIn("H1", result["reason"])

    def test_two_recent_dizziness_records_remind_and_stop_asking(self):
        history = [
            history_item("头晕", 2),
            history_item("头晕", 4),
        ]
        result = triage("我头晕", history)
        self.assertEqual(result["level"], "remind")
        self.assertEqual(result["symptom"], "头晕")
        self.assertEqual(result["escalate_to"], "family")
        self.assertIsNone(result["followup"])
        self.assertIn("R1", result["reason"])
        self.assertIn("H2", result["reason"])

    def test_vague_input_is_observe_with_low_confidence(self):
        result = triage("有空再说吧")
        self.assertEqual(result["level"], "observe")
        self.assertIsNone(result["symptom"])
        self.assertIsNone(result["followup"])
        self.assertEqual(result["escalate_to"], "none")
        self.assertLess(result["confidence"], 0.5)
        self.assertTrue(result["need_confirm"])

    def test_stroke_signs_are_urgent(self):
        result = triage("我说话不清，嘴角有点歪")
        self.assertEqual(result["level"], "urgent")
        self.assertEqual(result["escalate_to"], "120")
        self.assertIn("U2", result["reason"])

    def test_fall_without_helper_is_urgent(self):
        result = triage("我摔倒了，没人扶")
        self.assertEqual(result["level"], "urgent")
        self.assertEqual(result["symptom"], "摔倒")
        self.assertEqual(result["escalate_to"], "120")
        self.assertIn("U3", result["reason"])

    def test_blood_pressure_180_over_110_is_urgent(self):
        result = triage("我血压180/110")
        self.assertEqual(result["level"], "urgent")
        self.assertEqual(result["escalate_to"], "120")
        self.assertIn("U6", result["reason"])

    def test_worst_headache_ever_is_urgent(self):
        result = triage("我剧烈头痛，从来没这么疼过")
        self.assertEqual(result["level"], "urgent")
        self.assertEqual(result["escalate_to"], "120")
        self.assertIn("U5", result["reason"])

    def test_high_fever_is_remind(self):
        result = triage("我发烧39度")
        self.assertEqual(result["level"], "remind")
        self.assertEqual(result["symptom"], "发烧")
        self.assertEqual(result["escalate_to"], "family")
        self.assertIn("R3", result["reason"])

    def test_elderly_fever_is_remind_and_asks_temperature(self):
        result = triage("我发烧了", profile={"age": 72})
        self.assertEqual(result["level"], "remind")
        self.assertEqual(result["symptom"], "发烧")
        self.assertIn("R3", result["reason"])
        self.assertIsNotNone(result["followup"])
        self.assertIn("体温", result["followup"])

    def test_mild_fever_in_younger_elder_is_observe(self):
        result = triage("我发烧37.8度", profile={"age": 60})
        self.assertEqual(result["level"], "observe")
        self.assertEqual(result["symptom"], "发烧")
        self.assertEqual(result["escalate_to"], "none")

    def test_hypertension_with_dizziness_is_remind(self):
        result = triage("我头晕", profile={"age": 65, "chronic": ["高血压"]})
        self.assertEqual(result["level"], "remind")
        self.assertEqual(result["symptom"], "头晕")
        self.assertEqual(result["escalate_to"], "family")
        self.assertIn("R5", result["reason"])

    def test_one_recent_record_keeps_observe_and_allows_second_followup(self):
        history = [history_item("头晕", 3)]
        result = triage("我头晕", history)
        self.assertEqual(result["level"], "observe")
        self.assertIsNotNone(result["followup"])

    def test_two_old_records_outside_seven_days_do_not_remind(self):
        history = [
            history_item("头晕", 10),
            history_item("头晕", 20),
        ]
        result = triage("我头晕", history)
        self.assertEqual(result["level"], "observe")
        self.assertEqual(result["escalate_to"], "none")

    def test_stomach_pain_followup_asks_pattern(self):
        result = triage("我肚子疼")
        self.assertEqual(result["level"], "observe")
        self.assertEqual(result["symptom"], "肚子疼")
        self.assertIsNotNone(result["followup"])
        self.assertIn("一阵一阵", result["followup"])

    def test_followup_wording_is_short_and_colloquial(self):
        cases = ["我头晕", "我胸口闷", "我摔了一跤", "我发烧了", "我肚子疼"]
        banned = ("请描述", "症状性质", "是否伴随", "伴随症状", "性质")
        for utterance in cases:
            with self.subTest(utterance=utterance):
                result = triage(utterance)
                followup = result["followup"]
                self.assertIsNotNone(followup)
                self.assertLessEqual(len(followup), 25)
                for phrase in banned:
                    self.assertNotIn(phrase, followup)

    def test_negated_fever_is_not_treated_as_fever(self):
        result = triage("我没发烧，就是有点头晕")
        self.assertEqual(result["symptom"], "头晕")
        self.assertNotEqual(result["level"], "remind")
        self.assertNotEqual(result["level"], "urgent")

    def test_negated_sweat_does_not_trigger_chest_emergency(self):
        result = triage("我胸口闷，没出汗")
        self.assertEqual(result["level"], "observe")
        self.assertEqual(result["symptom"], "胸闷")

    def test_dismissive_only_is_observe_with_low_confidence(self):
        result = triage("我没事，不用管")
        self.assertEqual(result["level"], "observe")
        self.assertIsNone(result["symptom"])
        self.assertLess(result["confidence"], 0.5)
        self.assertTrue(result["need_confirm"])

    # ---- 追问要消费老人的回答，不能把同一句话再问一遍 ----

    def test_vertigo_answer_moves_followup_to_accompanying_symptom(self):
        result = triage("头晕，转圈的")
        self.assertEqual(result["symptom"], "头晕")
        self.assertEqual(result["followup"], "有没有恶心想吐？")

    def test_vomit_answer_stops_followup(self):
        result = triage("头晕，转圈的，有点想吐")
        self.assertEqual(result["symptom"], "头晕")
        self.assertIsNone(result["followup"])

    def test_duration_from_morning_triggers_remind(self):
        result = triage("头晕，转圈的，从早上开始的")
        self.assertEqual(result["level"], "remind")
        self.assertEqual(result["escalate_to"], "family")

    def test_short_dizziness_stays_observe(self):
        result = triage("头晕，就一下下")
        self.assertEqual(result["level"], "observe")


if __name__ == "__main__":
    unittest.main()