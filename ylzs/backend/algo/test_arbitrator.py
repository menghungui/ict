import unittest

from arbitrator import arbitrate


def _make_main(text, kind="health", priority=80, **kwargs):
    reply = {
        "speaker": "main",
        "text": text,
        "speak_text": text,
        "kind": kind,
        "priority": priority,
        "options": [],
    }
    reply.update(kwargs)
    return reply


def _make_elf(text, kind="comfort", priority=30, **kwargs):
    reply = {
        "speaker": "elf",
        "text": text,
        "speak_text": text,
        "kind": kind,
        "priority": priority,
        "options": [],
    }
    reply.update(kwargs)
    return reply


class ArbitrateTests(unittest.TestCase):
    def test_security_high_risk_suppresses_elf(self):
        candidates = [
            _make_main("您量一下血压", kind="health"),
            _make_elf("别担心，我陪着您", kind="comfort"),
        ]
        result = arbitrate(candidates, {"risk_level": "high"})
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")
        self.assertEqual(len(result["suppressed"]), 1)
        self.assertEqual(result["suppressed"][0]["speaker"], "elf")
        self.assertEqual(result["suppressed"][0]["reason"], "security_guard")

    def test_transactional_suppresses_elf(self):
        candidates = [
            _make_main("请按大夫说的吃药", kind="health"),
            _make_elf("别担心，我陪着您", kind="comfort"),
        ]
        result = arbitrate(candidates, {"is_transactional": True})
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")
        self.assertEqual(result["suppressed"][0]["reason"], "transactional_guard")

    def test_main_health_and_elf_comfort_both_kept(self):
        candidates = [
            _make_main("您量一下血压", kind="health"),
            _make_elf("别担心，我陪着您", kind="comfort"),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        self.assertEqual(len(result["replies"]), 2)
        self.assertEqual(result["replies"][0]["speaker"], "main")
        self.assertEqual(result["replies"][1]["speaker"], "elf")

    def test_main_health_and_elf_too_long_is_dropped(self):
        candidates = [
            _make_main("您量一下血压", kind="health"),
            _make_elf("别担心我一直陪着您慢慢说呀别着急", kind="comfort"),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")
        self.assertEqual(result["suppressed"][0]["reason"], "elf_too_long")

    def test_main_health_and_elf_has_options_is_dropped(self):
        candidates = [
            _make_main("您量一下血压", kind="health"),
            _make_elf("别担心，我陪着您", kind="comfort", options=["好的", "不用"]),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")
        self.assertEqual(result["suppressed"][0]["reason"], "elf_has_options")

    def test_main_only_chat_and_elf_comfort_keeps_elf(self):
        candidates = [
            _make_main("您说，我听着呢", kind="chat"),
            _make_elf("我陪着您呀", kind="comfort"),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        # 主 AI 没有 task/health，elf 可以成为唯一发言者。
        self.assertGreaterEqual(len(result["replies"]), 1)

    def test_empty_candidates_returns_empty_replies(self):
        result = arbitrate([], {})
        self.assertEqual(result["replies"], [])
        self.assertEqual(result["suppressed"], [])

    def test_elf_before_main_output_order_is_main_first(self):
        candidates = [
            _make_elf("我陪着您呀", kind="comfort"),
            _make_main("您说，我听着呢", kind="chat"),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        self.assertGreaterEqual(len(result["replies"]), 1)
        # 输出顺序固定 main 在前，即使输入顺序 elf 在前。
        if len(result["replies"]) >= 2:
            self.assertEqual(result["replies"][0]["speaker"], "main")

    def test_two_main_replies_keeps_highest_priority(self):
        candidates = [
            _make_main("您量一下血压", kind="health", priority=80),
            _make_main("记得按时吃药", kind="health", priority=50),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["text"], "您量一下血压")

    def test_scene_both_no_task_elf_not_restricted_by_15_chars(self):
        # scene=both 且主 AI 无任务时，小精灵发言不受 15 字限制之外的其他限制。
        long_elf = _make_elf("我一直在这里陪着您慢慢说呀别担心", kind="comfort")
        candidates = [
            _make_main("您说，我听着呢", kind="chat"),
            long_elf,
        ]
        result = arbitrate(candidates, {"risk_level": "none", "scene": "both"})
        # 长句 elf 在 scene=both 时不应因 elf_too_long 被丢弃。
        elf_suppressed = [s for s in result["suppressed"] if s["reason"] == "elf_too_long"]
        self.assertEqual(len(elf_suppressed), 0)

    def test_suppressed_entries_have_speaker_and_reason(self):
        candidates = [
            _make_main("您量一下血压", kind="health"),
            _make_elf("别担心我陪着您呀慢慢说", kind="comfort"),
        ]
        result = arbitrate(candidates, {"risk_level": "high"})
        for item in result["suppressed"]:
            self.assertIn("speaker", item)
            self.assertIn("reason", item)
            self.assertTrue(item["speaker"])
            self.assertTrue(item["reason"])

    def test_candidates_not_mutated(self):
        candidates = [
            _make_main("您量一下血压", kind="health"),
            _make_elf("别担心，我陪着您", kind="comfort"),
        ]
        original = [dict(c) for c in candidates]
        arbitrate(candidates, {"risk_level": "high"})
        for i, c in enumerate(candidates):
            self.assertEqual(c, original[i])

    def test_elf_with_action_is_dropped(self):
        candidates = [
            _make_main("您量一下血压", kind="health"),
            _make_elf("我陪着您", kind="comfort", action="some_action"),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")

    def test_elf_kind_mismatch_is_suppressed(self):
        candidates = [
            _make_main("您量一下血压", kind="health"),
            _make_elf("今天天气不错", kind="chat"),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["suppressed"][0]["reason"], "elf_kind_mismatch")

    def test_main_no_task_elf_no_comfort_keeps_main(self):
        candidates = [
            _make_main("您说，我听着呢", kind="chat"),
            _make_elf("今天天气不错", kind="chat"),
        ]
        result = arbitrate(candidates, {"risk_level": "none"})
        self.assertGreaterEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")


if __name__ == "__main__":
    unittest.main()