import unittest

from onboarding import onboard


class OnboardTests(unittest.TestCase):
    def test_first_turn_asks_name(self):
        result = onboard("你好")
        self.assertEqual(result["step"], "greet")
        self.assertIn("怎么称呼", result["reply"])
        self.assertTrue(result["options"])
        self.assertFalse(result["done"])
        self.assertEqual(result["state"]["step"], "ask_name")

    def test_name_is_extracted(self):
        result = onboard("我叫张桂兰", {"step": "ask_name"})
        self.assertEqual(result["profile_patch"]["name"], "张桂兰")
        self.assertIn("张桂兰", result["reply"])
        self.assertEqual(result["state"]["step"], "ask_chronic")

    def test_skip_name_still_moves_on(self):
        result = onboard("不用问了", {"step": "ask_name"})
        self.assertNotIn("name", result["profile_patch"])
        self.assertEqual(result["state"]["step"], "ask_chronic")

    def test_irrelevant_answer_does_not_stall(self):
        result = onboard("今天有点热", {"step": "ask_name"})
        self.assertEqual(result["state"]["step"], "ask_chronic")
        self.assertTrue(result["reply"])

    def test_chronic_is_normalized(self):
        result = onboard("有高血压", {"step": "ask_chronic"})
        self.assertEqual(result["profile_patch"]["chronic"], ["高血压"])
        self.assertEqual(result["state"]["step"], "ask_med")

    def test_multiple_chronic(self):
        result = onboard("有高血压，还有血糖高", {"step": "ask_chronic"})
        self.assertEqual(result["profile_patch"]["chronic"], ["高血压", "糖尿病"])

    def test_no_chronic_finishes_quickly(self):
        result = onboard("没有", {"step": "ask_chronic"})
        self.assertEqual(result["profile_patch"]["chronic"], [])
        self.assertTrue(result["done"])

    def test_med_adherence_sometimes(self):
        result = onboard("有时候忘", {"step": "ask_med"})
        self.assertEqual(result["profile_patch"]["med_adherence"], "sometimes")
        self.assertTrue(result["done"])

    def test_med_adherence_stopped(self):
        result = onboard("没吃药", {"step": "ask_med"})
        self.assertEqual(result["profile_patch"]["med_adherence"], "no")

    def test_done_step_is_stable(self):
        result = onboard("随便说点什么", {"step": "done", "done": True})
        self.assertEqual(result["step"], "done")
        self.assertTrue(result["done"])
        self.assertEqual(result["profile_patch"], {})

    def test_name_with_suffix_is_kept(self):
        result = onboard("叫我张阿姨", {"step": "ask_name"})
        self.assertEqual(result["profile_patch"]["name"], "张阿姨")

    def test_turn_counter_increments(self):
        state = {"step": "greet", "turns": 2}
        result = onboard("你好", state)
        self.assertEqual(result["state"]["turns"], 3)

    def test_never_raises_on_weird_input(self):
        for text in ("", "   ", "……", "12345", None):
            with self.subTest(text=text):
                result = onboard(text if isinstance(text, str) else "", {"step": "ask_name"})
                self.assertTrue(result["reply"])


if __name__ == "__main__":
    unittest.main()
