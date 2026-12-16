# -*- coding: utf-8 -*-
"""session_store 的单元测试，只覆盖内存降级路径。

不连真实 Redis：测试里把 _ensure_env 打成空函数，并强制 _STATE 已试探过。
Redis 模式的行为要真机验证（见 deploy/接入Redis与RDS.md 的验收清单）。
"""

import os
import unittest

import session_store


class _MemoryOnly(unittest.TestCase):
    def setUp(self):
        # 挡住 .env 里的 REDIS_URL，否则测试会真的去连
        self._orig_env = session_store._ensure_env
        session_store._ensure_env = lambda: None
        os.environ.pop("REDIS_URL", None)
        session_store._STATE["tried"] = True
        session_store._STATE["client"] = None
        session_store.clear()
        session_store.MAX_SESSIONS = 500

    def tearDown(self):
        session_store._ensure_env = self._orig_env
        session_store.clear()
        session_store.MAX_SESSIONS = 500


class BackendTests(_MemoryOnly):
    def test_no_url_falls_back_to_memory(self):
        self.assertEqual(session_store.backend(), "memory")


class ContextTests(_MemoryOnly):
    def test_save_and_get_roundtrip(self):
        session_store.save_context("s1", {"turn_index": 2, "pending_symptom": "头晕"})
        got = session_store.get_context("s1")
        self.assertEqual(got["turn_index"], 2)
        self.assertEqual(got["pending_symptom"], "头晕")

    def test_missing_session_returns_empty_dict(self):
        self.assertEqual(session_store.get_context("nobody"), {})

    def test_save_overwrites(self):
        session_store.save_context("s1", {"turn_index": 1})
        session_store.save_context("s1", {"turn_index": 2})
        self.assertEqual(session_store.get_context("s1")["turn_index"], 2)

    def test_get_returns_copy_not_reference(self):
        session_store.save_context("s1", {"turn_index": 1})
        got = session_store.get_context("s1")
        got["turn_index"] = 99
        self.assertEqual(session_store.get_context("s1")["turn_index"], 1)


class HistoryTests(_MemoryOnly):
    def test_append_and_order(self):
        session_store.append_history("s1", [{"text": "第一句"}])
        session_store.append_history("s1", [{"text": "第二句"}, {"text": "第三句"}])
        box = session_store.get_history("s1", 0)
        self.assertEqual([m["text"] for m in box], ["第一句", "第二句", "第三句"])

    def test_limit_takes_tail(self):
        session_store.append_history("s1", [{"i": i} for i in range(10)])
        box = session_store.get_history("s1", 3)
        self.assertEqual([m["i"] for m in box], [7, 8, 9])

    def test_cap_keeps_last_200(self):
        session_store.append_history("s1", [{"i": i} for i in range(250)])
        box = session_store.get_history("s1", 0)
        self.assertEqual(len(box), 200)
        self.assertEqual(box[0]["i"], 50)
        self.assertEqual(box[-1]["i"], 249)

    def test_empty_batch_is_noop(self):
        session_store.append_history("s1", [])
        self.assertEqual(session_store.get_history("s1", 0), [])


class ClearAndCountTests(_MemoryOnly):
    def test_total_counts_sessions(self):
        session_store.save_context("a", {})
        session_store.save_context("b", {})
        self.assertEqual(session_store.total(), 2)

    def test_clear_one_keeps_others(self):
        session_store.save_context("a", {"x": 1})
        session_store.save_context("b", {"x": 2})
        session_store.clear("a")
        self.assertEqual(session_store.get_context("a"), {})
        self.assertEqual(session_store.get_context("b")["x"], 2)
        self.assertEqual(session_store.total(), 1)

    def test_clear_all(self):
        session_store.save_context("a", {})
        session_store.append_history("a", [{"t": 1}])
        session_store.clear()
        self.assertEqual(session_store.total(), 0)
        self.assertEqual(session_store.get_history("a", 0), [])

    def test_clear_one_also_clears_its_history(self):
        session_store.save_context("a", {})
        session_store.append_history("a", [{"t": 1}])
        session_store.clear("a")
        self.assertEqual(session_store.get_history("a", 0), [])


class EvictionTests(_MemoryOnly):
    def test_oldest_session_evicted_over_cap(self):
        session_store.MAX_SESSIONS = 3
        for i in range(5):
            session_store.save_context(f"s{i}", {"i": i})
        self.assertEqual(session_store.total(), 3)
        # 最后写入的三个留下，最早的两个被淘汰
        self.assertEqual(session_store.get_context("s0"), {})
        self.assertEqual(session_store.get_context("s4")["i"], 4)


if __name__ == "__main__":
    unittest.main()
