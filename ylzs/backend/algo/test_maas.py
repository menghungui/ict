# -*- coding: utf-8 -*-
"""maas.py 的单元测试：地址拼接、错误翻译、缺配置时的降级。

不发真实请求，全部靠纯函数与空配置验证。
"""

import os
import unittest

import maas


class EndpointTests(unittest.TestCase):
    def test_full_url_kept_as_is(self):
        url = "https://api.modelarts-maas.com/v2/chat/completions"
        self.assertEqual(maas.endpoint_of(url), url)

    def test_v2_base_appends_chat_completions(self):
        self.assertEqual(
            maas.endpoint_of("https://api.modelarts-maas.com/v2"),
            "https://api.modelarts-maas.com/v2/chat/completions",
        )

    def test_v1_base_appends_chat_completions(self):
        self.assertEqual(
            maas.endpoint_of("https://example.com/v1"),
            "https://example.com/v1/chat/completions",
        )

    def test_bare_domain_gets_v1(self):
        self.assertEqual(
            maas.endpoint_of("https://example.com"),
            "https://example.com/v1/chat/completions",
        )

    def test_trailing_slash_trimmed(self):
        self.assertEqual(
            maas.endpoint_of("https://api.modelarts-maas.com/v2/"),
            "https://api.modelarts-maas.com/v2/chat/completions",
        )

    def test_empty_returns_empty(self):
        self.assertEqual(maas.endpoint_of(""), "")
        self.assertEqual(maas.endpoint_of(None), "")


class ExplainTests(unittest.TestCase):
    def test_403_with_81004_points_to_service_activation(self):
        msg = maas._explain(
            {"状态码": 403, "详情": '{"error":{"code":"ModelArts.81004"}}'}
        )
        self.assertIn("开通", msg)

    def test_403_with_81006_points_to_frozen_account(self):
        msg = maas._explain(
            {"状态码": 403, "详情": '{"error":{"code":"ModelArts.81006","message":"The resource is frozen."}}'}
        )
        self.assertIn("冻结", msg)
        self.assertNotIn("开通服务", msg)  # 已开通后才可能冻结，不能再让人去开通

    def test_403_with_81112_mentions_thinking_param(self):
        # 2026-11 实测：thinking=disabled 被拒时返回的就是 81112。
        # 提示必须先把人指向参数，否则会误判成"服务被回收"去重新开通。
        msg = maas._explain(
            {"状态码": 403, "详情": '{"error":{"code":"ModelArts.81112"}}'}
        )
        self.assertIn("MAAS_DISABLE_THINKING", msg)

    def test_401_points_to_key(self):
        self.assertIn("密钥", maas._explain({"状态码": 401, "详情": ""}))

    def test_404_with_81016_points_to_model_name(self):
        msg = maas._explain(
            {"状态码": 404, "详情": '{"error":{"code":"ModelArts.81016"}}'}
        )
        self.assertIn("模型名", msg)

    def test_429_points_to_rate_limit(self):
        self.assertIn("限流", maas._explain({"状态码": 429, "详情": ""}))

    def test_timeout_mentions_type(self):
        self.assertIn("TimeoutError", maas._explain({"类型": "TimeoutError"}))


class DegradeTests(unittest.TestCase):
    """配置不全时，chat 必须安静返回 None，绝不抛异常。"""

    def setUp(self):
        self._backup = {
            k: os.environ.pop(k, None) for k in ("MAAS_API_KEY", "MAAS_ENDPOINT")
        }
        # 挡住 .env 自动加载，否则真实密钥会被读回来，测试就会去联网。
        self._orig_load = maas.load_env
        maas.load_env = lambda path=None: None

    def tearDown(self):
        maas.load_env = self._orig_load
        for k, v in self._backup.items():
            if v is not None:
                os.environ[k] = v

    def test_no_key_returns_none(self):
        self.assertIsNone(maas.chat("system", "user"))

    def test_self_check_reports_missing_key(self):
        report = maas.self_check()
        self.assertFalse(report["有密钥"])
        self.assertIn("MAAS_API_KEY", report["错误提示"])


if __name__ == "__main__":
    unittest.main()
