import unittest

from vitals import _cn_number, extract_vitals


class VitalsTests(unittest.TestCase):
    def test_required_chinese_bp_pair(self):
        result = extract_vitals("高压一百三十八，低压八十六")
        self.assertEqual(result["metric"], "bp")
        self.assertEqual(result["values"], {"systolic": 138, "diastolic": 86})
        self.assertEqual(result["unit"], "mmHg")
        self.assertEqual(result["level"], "attention")
        self.assertTrue(result["is_abnormal"])
        self.assertFalse(result["need_confirm"])

    def test_required_de_separator_pair(self):
        result = extract_vitals("138的86")
        self.assertEqual(result["values"], {"systolic": 138, "diastolic": 86})
        self.assertEqual(result["level"], "attention")

    def test_required_consecutive_chinese_pair(self):
        result = extract_vitals("一百三八十六")
        self.assertEqual(result["values"], {"systolic": 138, "diastolic": 86})
        self.assertEqual(result["level"], "attention")
        self.assertTrue(result["need_confirm"])

    def test_required_systolic_only_160_is_danger(self):
        result = extract_vitals("血压160")
        self.assertEqual(result["metric"], "bp")
        self.assertEqual(result["values"], {"systolic": 160})
        self.assertNotIn("diastolic", result["values"])
        self.assertEqual(result["level"], "danger")
        self.assertTrue(result["need_confirm"])
        self.assertIn("缺少舒张压", result["abnormal_reason"])
        self.assertIn("2 级高血压", result["abnormal_reason"])

    def test_required_glucose_68_is_normal_per_spec(self):
        result = extract_vitals("血糖六点八")
        self.assertEqual(result["metric"], "glucose")
        self.assertEqual(result["values"], {"value": 6.8})
        self.assertEqual(result["unit"], "mmol/L")
        self.assertEqual(result["level"], "normal")
        self.assertIsNone(result["abnormal_reason"])
        self.assertTrue(result["need_confirm"])

    def test_required_low_glucose_is_danger(self):
        result = extract_vitals("血糖三点二")
        self.assertEqual(result["values"], {"value": 3.2})
        self.assertEqual(result["level"], "danger")
        self.assertIn("低血糖风险", result["abnormal_reason"])
        self.assertTrue(result["is_abnormal"])

    def test_required_fasting_72_is_danger(self):
        result = extract_vitals("空腹血糖7.2")
        self.assertEqual(result["values"], {"value": 7.2})
        self.assertEqual(result["level"], "danger")
        self.assertFalse(result["need_confirm"])
        self.assertIn("空腹血糖", result["abnormal_reason"])

    def test_required_postprandial_85_is_attention(self):
        result = extract_vitals("餐后两小时8.5")
        self.assertEqual(result["values"], {"value": 8.5})
        self.assertEqual(result["level"], "attention")
        self.assertFalse(result["need_confirm"])
        self.assertEqual(result["measured_at"], "餐后两小时")

    def test_required_date_numbers_are_not_values(self):
        result = extract_vitals("11月7号量的138")
        self.assertEqual(result["values"], {"systolic": 138})
        self.assertEqual(result["raw_span"], "138")
        self.assertEqual(result["measured_at"], "11月7号")
        self.assertNotIn("11", result["values"])
        self.assertNotIn("diastolic", result["values"])

    def test_required_vague_bp_returns_unknown(self):
        result = extract_vitals("血压有点高")
        self.assertEqual(result["metric"], "bp")
        self.assertEqual(result["values"], {})
        self.assertEqual(result["unit"], "mmHg")
        self.assertEqual(result["level"], "unknown")
        self.assertTrue(result["need_confirm"])
        self.assertEqual(result["raw_span"], "")

    def test_required_unrelated_text_has_no_metric(self):
        result = extract_vitals("我头晕")
        self.assertIsNone(result["metric"])
        self.assertEqual(result["values"], {})
        self.assertIsNone(result["unit"])
        self.assertEqual(result["level"], "unknown")
        self.assertTrue(result["need_confirm"])
        self.assertEqual(result["confidence"], 0.2)

    def test_required_high_pressure_160_is_single_systolic(self):
        result = extract_vitals("高压到160了")
        self.assertEqual(result["values"], {"systolic": 160})
        self.assertEqual(result["level"], "danger")
        self.assertTrue(result["need_confirm"])

    def test_slash_pair(self):
        result = extract_vitals("138/86")
        self.assertEqual(result["values"], {"systolic": 138, "diastolic": 86})
        self.assertEqual(result["level"], "attention")
        self.assertFalse(result["need_confirm"])

    def test_enumeration_pair(self):
        result = extract_vitals("138、86")
        self.assertEqual(result["values"], {"systolic": 138, "diastolic": 86})
        self.assertEqual(result["level"], "attention")

    def test_shang_pressure_xia_pressure_pair(self):
        result = extract_vitals("上压140下压90")
        self.assertEqual(result["values"], {"systolic": 140, "diastolic": 90})
        self.assertEqual(result["level"], "attention")
        self.assertIn("1 级高血压", result["abnormal_reason"])

    def test_diastolic_only(self):
        result = extract_vitals("低压有点高，95")
        self.assertEqual(result["values"], {"diastolic": 95})
        self.assertEqual(result["level"], "attention")
        self.assertTrue(result["need_confirm"])
        self.assertIn("缺少收缩压", result["abnormal_reason"])

    def test_systolic_only_138(self):
        result = extract_vitals("血压138")
        self.assertEqual(result["values"], {"systolic": 138})
        self.assertEqual(result["level"], "attention")
        self.assertTrue(result["need_confirm"])

    def test_colloquial_160(self):
        result = extract_vitals("一百六")
        self.assertEqual(result["values"], {"systolic": 160})
        self.assertEqual(result["level"], "danger")
        self.assertTrue(result["need_confirm"])

    def test_glucose_high_with_points(self):
        result = extract_vitals("血糖有点高，10个点")
        self.assertEqual(result["values"], {"value": 10.0})
        self.assertEqual(result["level"], "danger")
        self.assertTrue(result["need_confirm"])
        self.assertIn("请确认空腹或餐后", result["abnormal_reason"])

    def test_fasting_65_is_attention(self):
        result = extract_vitals("空腹血糖6.5")
        self.assertEqual(result["values"], {"value": 6.5})
        self.assertEqual(result["level"], "attention")
        self.assertFalse(result["need_confirm"])
        self.assertIn("空腹血糖受损", result["abnormal_reason"])

    def test_postprandial_115_is_danger(self):
        result = extract_vitals("餐后血糖11.5")
        self.assertEqual(result["values"], {"value": 11.5})
        self.assertEqual(result["level"], "danger")
        self.assertIn("餐后血糖", result["abnormal_reason"])

    def test_low_glucose_overrides_forced_bp_metric(self):
        result = extract_vitals("血糖3.2", metric_type="bp")
        self.assertEqual(result["metric"], "glucose")
        self.assertEqual(result["values"], {"value": 3.2})
        self.assertEqual(result["level"], "danger")
        self.assertIn("低血糖风险", result["abnormal_reason"])

    def test_clock_numbers_are_not_values(self):
        result = extract_vitals("早上8点量的血压138")
        self.assertEqual(result["values"], {"systolic": 138})
        self.assertEqual(result["measured_at"], "早上8点")
        self.assertEqual(result["raw_span"], "血压138")

    def test_elderly_80_plus_systolic_under_150_is_normal(self):
        result = extract_vitals("我82岁，血压145/85")
        self.assertEqual(result["values"], {"systolic": 145, "diastolic": 85})
        self.assertEqual(result["level"], "normal")
        self.assertFalse(result["is_abnormal"])

    def test_elderly_under_80_same_reading_is_attention(self):
        result = extract_vitals("我79岁，血压145/85")
        self.assertEqual(result["values"], {"systolic": 145, "diastolic": 85})
        self.assertEqual(result["level"], "attention")

    def test_grade3_hypertension_reason(self):
        result = extract_vitals("血压180/110")
        self.assertEqual(result["values"], {"systolic": 180, "diastolic": 110})
        self.assertEqual(result["level"], "danger")
        self.assertIn("3 级高血压，立刻就医", result["abnormal_reason"])

    def test_vague_glucose_returns_unknown(self):
        result = extract_vitals("血糖不正常")
        self.assertEqual(result["metric"], "glucose")
        self.assertEqual(result["values"], {})
        self.assertEqual(result["unit"], "mmol/L")
        self.assertEqual(result["level"], "unknown")
        self.assertTrue(result["need_confirm"])

    def test_relative_measure_time(self):
        result = extract_vitals("今天早上血糖6.8")
        self.assertEqual(result["measured_at"], "今天早上")
        self.assertEqual(result["values"], {"value": 6.8})

    def test_normal_fasting_glucose(self):
        result = extract_vitals("空腹血糖5.5")
        self.assertEqual(result["level"], "normal")
        self.assertEqual(result["values"], {"value": 5.5})
        self.assertFalse(result["need_confirm"])
        self.assertIsNone(result["abnormal_reason"])

    def test_clock_only_does_not_create_value(self):
        result = extract_vitals("早上8点量的")
        self.assertEqual(result["values"], {})
        self.assertIsNone(result["metric"])
        self.assertEqual(result["level"], "unknown")
        self.assertTrue(result["need_confirm"])
        self.assertEqual(result["measured_at"], "早上8点")

    def test_cn_number_helper(self):
        cases = {
            "一百三十八": 138,
            "一百六": 160,
            "九十五": 95,
            "二十三": 23,
            "一百零六": 106,
            "一百六十八": 168,
            "138": 138,
            "十": 10,
            "两": 2,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(_cn_number(text), expected)

    def test_cn_number_edge_cases(self):
        self.assertIsNone(_cn_number(""))
        self.assertIsNone(_cn_number("abc"))
        self.assertIsNone(None)  # _cn_number(None) 返回 None


if __name__ == "__main__":
    unittest.main()