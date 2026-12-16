# -*- coding: utf-8 -*-
"""session_store 的 Redis 路径测试，用 fakeredis 模拟，不需要真实实例。

这里验的是**接入 Redis 唯一的真实收益**：进程重启后会话还在。
真机上的同一套动作见 deploy/接入Redis与RDS.md §4.3。
"""

import unittest

import fakeredis

import session_store


def _wipe_memory():
    """只清内存侧，模拟进程重启（Redis 里的数据保留）。"""
    with session_store._LOCK:
        session_store._MEM_CTX.clear()
        session_store._MEM_HIST.clear()
        session_store._MEM_SEEN.clear()


class _WithFakeRedis(unittest.TestCase):
    def setUp(self):
        self.fake = fakeredis.FakeRedis(decode_responses=True)
        self._orig_client = session_store._client
        session_store._client = lambda: self.fake
        _wipe_memory()

    def tearDown(self):
        session_store._client = self._orig_client
        _wipe_memory()
        try:
            self.fake.flushall()
        except Exception:  # noqa: BLE001
            pass


class BackendTests(_WithFakeRedis):
    def test_reports_redis(self):
        self.assertEqual(session_store.backend(), "redis")


class SurvivesRestartTests(_WithFakeRedis):
    def test_context_survives_restart(self):
        session_store.save_context("s1", {"turn_index": 2, "pending_symptom": "头晕"})
        _wipe_memory()  # 进程重启，内存全空
        got = session_store.get_context("s1")
        self.assertEqual(got["turn_index"], 2)
        self.assertEqual(got["pending_symptom"], "头晕")

    def test_history_survives_restart(self):
        session_store.append_history("s1", [{"text": "我头晕"}, {"text": "还有点恶心"}])
        _wipe_memory()
        box = session_store.get_history("s1", 0)
        self.assertEqual([m["text"] for m in box], ["我头晕", "还有点恶心"])

    def test_total_survives_restart(self):
        session_store.save_context("a", {})
        session_store.save_context("b", {})
        _wipe_memory()
        self.assertEqual(session_store.total(), 2)


class KeyLayoutTests(_WithFakeRedis):
    def test_context_key_has_prefix_and_ttl(self):
        session_store.save_context("s1", {"x": 1})
        key = "ylzs:ctx:s1"
        self.assertTrue(self.fake.exists(key))
        self.assertGreater(self.fake.ttl(key), 0)

    def test_history_key_has_prefix_and_cap(self):
        session_store.append_history("s1", [{"i": i} for i in range(250)])
        self.assertEqual(self.fake.llen("ylzs:hist:s1"), 200)
        self.assertGreater(self.fake.ttl("ylzs:hist:s1"), 0)

    def test_alive_set_tracks_sessions(self):
        session_store.save_context("s1", {})
        self.assertIn("s1", self.fake.smembers("ylzs:sessions"))


class ClearTests(_WithFakeRedis):
    def test_clear_one_removes_keys(self):
        session_store.save_context("s1", {})
        session_store.append_history("s1", [{"t": 1}])
        session_store.clear("s1")
        self.assertFalse(self.fake.exists("ylzs:ctx:s1"))
        self.assertFalse(self.fake.exists("ylzs:hist:s1"))
        self.assertEqual(session_store.get_context("s1"), {})

    def test_clear_all_removes_everything(self):
        session_store.save_context("a", {})
        session_store.save_context("b", {})
        session_store.clear()
        self.assertEqual(len(list(self.fake.scan_iter("ylzs:*"))), 0)

    def test_clear_one_keeps_others(self):
        session_store.save_context("a", {"x": 1})
        session_store.save_context("b", {"x": 2})
        session_store.clear("a")
        self.assertEqual(session_store.get_context("b")["x"], 2)


class DualWriteTests(_WithFakeRedis):
    def test_memory_still_holds_a_copy(self):
        session_store.save_context("s1", {"x": 1})
        self.assertEqual(session_store._MEM_CTX["s1"]["x"], 1)

    def test_read_falls_back_to_memory_when_key_missing(self):
        # Redis 里没有、内存里有（切换瞬间的极端情况），不能返回空
        session_store._MEM_CTX["s1"] = {"x": 9}
        self.assertEqual(session_store.get_context("s1")["x"], 9)


class _Broken:
    """所有操作都抛错的假客户端，用来验降级。"""

    def get(self, *a, **k):
        raise ConnectionError("boom")

    def set(self, *a, **k):
        raise ConnectionError("boom")

    def pipeline(self, *a, **k):
        raise ConnectionError("boom")

    def close(self):
        pass


class DegradeTests(unittest.TestCase):
    def setUp(self):
        _wipe_memory()
        self._orig_client = session_store._client
        session_store._client = lambda: _Broken()

    def tearDown(self):
        session_store._client = self._orig_client
        _wipe_memory()

    def test_get_returns_empty_without_raising(self):
        self.assertEqual(session_store.get_context("nobody"), {})

    def test_save_does_not_raise(self):
        session_store.save_context("s1", {"x": 1})  # 不能抛异常

    def test_read_still_works_from_memory_after_redis_failure(self):
        # 写的时候 Redis 失败了，但内存里已经有了，读得到
        session_store._MEM_CTX["s1"] = {"x": 7}
        self.assertEqual(session_store.get_context("s1")["x"], 7)

    def test_total_does_not_raise(self):
        self.assertIsInstance(session_store.total(), int)


if __name__ == "__main__":
    unittest.main()
