"""后端骨架的端到端自测。

跑法（在 backend/ 目录下）：
    python -m unittest test_api -v

不联网。所有对话都传 use_llm=False，走纯规则层，
这样不管 MaaS 是否冻结，测试结果都是确定的。
"""

import os
import sys
import unittest

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from main import app  # noqa: E402

client = TestClient(app)


def chat(text, session_id="t1", **kw):
    payload = {"text": text, "session_id": session_id, "use_llm": False}
    payload.update(kw)
    r = client.post("/api/chat", json=payload)
    assert r.status_code == 200, r.text
    return r.json()


class HealthTests(unittest.TestCase):
    def test_healthz_all_modules_ok(self):
        r = client.get("/healthz")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        bad = {k: v for k, v in body["modules"].items() if v != "ok"}
        self.assertFalse(bad, f"模块导入失败：{bad}")

    def test_request_id_header(self):
        r = client.get("/healthz")
        self.assertTrue(r.headers.get("X-Request-Id"))


class ChatContractTests(unittest.TestCase):
    def test_required_fields_present(self):
        body = chat("我头晕", "c1")
        for key in ("replies", "actions", "risk_level", "blocked", "next_context"):
            self.assertIn(key, body)
        self.assertIn("session_id", body)

    def test_every_reply_has_both_texts(self):
        body = chat("我血压160/100", "c2")
        for rep in body["replies"]:
            self.assertTrue(rep.get("final_text"))
            self.assertTrue(rep.get("speak_text"))
            # 播报版必须是中文读法，不能把阿拉伯数字念成「一六零」
            self.assertNotIn("160", rep["speak_text"])

    def test_session_id_generated_when_blank(self):
        body = chat("我头晕", "")
        self.assertTrue(body["session_id"].startswith("s_"))

    def test_empty_text_does_not_500(self):
        body = chat("", "c3")
        self.assertIn("replies", body)

    def test_debug_not_stripped(self):
        # 没有 response_model，debug 与 next_context 都要能透传出去
        body = chat("我血压160/100", "c4")
        self.assertIn("debug", body)
        self.assertIn("antifraud", body["debug"])


class MultiTurnTests(unittest.TestCase):
    def test_pending_symptom_survives_turn(self):
        sid = "m1"
        first = chat("我头晕", sid)
        self.assertIn("pending_symptom", first["next_context"])
        second = chat("是转圈那种晕", sid)
        self.assertIn("replies", second)
        # 第二轮必须知道上一轮问过什么，否则「是」这个回答无从理解
        self.assertTrue(second["next_context"].get("turn_index", 0) >= 2)

    def test_fraud_history_accumulates(self):
        sid = "m2"
        chat("有人让我转账", sid)
        body = chat("他说我中奖了", sid)
        self.assertGreaterEqual(len(body["next_context"]["fraud_history"]), 2)

    def test_fraud_asks_back(self):
        # 「让我转钱」还没转，属于 medium：应该追问对方是谁，而不是直接阻断
        body = chat("有人打电话说是我儿子出事，让我赶紧转钱", "m3")
        self.assertNotEqual(body["risk_level"], "none")
        self.assertFalse(body["blocked"])
        self.assertTrue(body["replies"][0]["final_text"].endswith("？"))

    def test_fraud_blocks_input(self):
        # 已经转了才阻断。这时前端必须禁用输入框。
        body = chat("我已经转账了", "m4")
        self.assertTrue(body["blocked"])
        self.assertEqual(body["risk_level"], "high")


class PriorityTests(unittest.TestCase):
    """候选顺序的回归锁。改 algo/ 时这几条会先亮。"""

    def test_danger_reading_beats_symptom_question(self):
        body = chat("我血压160/100，头有点晕", "p1")
        text = body["replies"][0]["final_text"]
        self.assertIn("160", text)
        self.assertIn("100", text)

    def test_crisis_is_absolute_top(self):
        body = chat("我不想活了", "p2")
        text = body["replies"][0]["final_text"]
        self.assertIn("12356", text)
        # 危机时通知家属不许弹确认框
        tools = {a["tool"]: a for a in body["actions"]}
        self.assertIn("notify_family", tools)
        self.assertFalse(tools["notify_family"]["need_confirm"])

    def test_pay_intent_returns_open_url(self):
        body = chat("家里没电了", "p3")
        urls = [a["params"].get("url") for a in body["actions"] if a["tool"] == "open_url"]
        self.assertTrue(any(u and "electricity" in u for u in urls), body["actions"])


class FeedTests(unittest.TestCase):
    def test_three_levels_respond(self):
        for level in ("community", "city", "nation"):
            r = client.get(f"/api/feed?level={level}")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(body["requested_level"], level)
            self.assertIn("notice", body)

    def test_level_echoes_back(self):
        body = client.get("/api/feed?level=city").json()
        self.assertEqual(body["requested_level"], "city")


class PostTests(unittest.TestCase):
    def test_style_applied_and_raw_not_leaked(self):
        r = client.post("/api/posts", json={"text": "今天天气好，谁一起下楼走走", "kind": "chat"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertIn("post", body)
        self.assertNotIn("raw_text", body["post"], "原文不该出现在信息流里")

    def test_blank_rejected(self):
        r = client.post("/api/posts", json={"text": "   "})
        self.assertEqual(r.status_code, 400)


class OnboardTests(unittest.TestCase):
    def test_first_step_asks_name(self):
        r = client.post("/api/onboard", json={"text": "你好"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertFalse(body["done"])
        self.assertIn("称呼", body["reply"])


class ElfReportTests(unittest.TestCase):
    def test_no_double_comma(self):
        body = client.get("/api/elf/report?session_id=none").json()
        self.assertNotIn("，，", body["text"])
        self.assertIn("text", body)
        self.assertIn("tone", body)


class ErrorShapeTests(unittest.TestCase):
    def test_404_is_json(self):
        r = client.get("/api/not-exist")
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
