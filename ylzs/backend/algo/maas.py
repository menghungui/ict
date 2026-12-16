"""MaaS 调用薄封装：读配置、拼地址、发请求、解响应。

放在这里的原因：style.py 和 orchestrator.py 都要调模型，两处各写一份 urllib
迟早会漂移（一个改了超时、另一个没改）。统一到这一个文件，改一次两边生效。

三条约定：
- 没有密钥、没有地址、网络不通、返回格式不对 —— 一律返回 None，绝不抛异常。
  调用方拿到 None 就退回纯规则模式，主流程不能因为模型挂了而中断。
- 只做一次 POST，不重试。重试会把老人等待的时间从 8 秒拖到 24 秒。
- 密钥只从环境变量或 .env 读，不写进代码、不打印、不落日志。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

__all__ = ["load_env", "endpoint_of", "chat", "self_check", "DEFAULT_MODEL"]

DEFAULT_MODEL = "DeepSeek-V4.1-Flash"
DEFAULT_TIMEOUT = 8

# 最近一次失败的原因，self_check 用它给出可操作的提示。
# 只存状态码与错误码，不存响应正文里的任何密钥信息。
LAST_ERROR: dict = {}

# 找 .env 的顺序：当前目录 → 项目 backend 目录 → algo 的上一级
_ENV_CANDIDATES = (
    ".env",
    os.path.join("..", ".env"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"),
)


def load_env(path: str | None = None) -> str | None:
    """把 .env 里的键值读进 os.environ。已存在的环境变量不覆盖。

    只认「KEY=VALUE」和「# 注释」，不处理引号转义等复杂语法——.env 里不需要。
    返回实际读取到的文件路径，没读到返回 None。
    """
    targets = [path] if path else list(_ENV_CANDIDATES)
    for candidate in targets:
        if not candidate:
            continue
        if not os.path.isfile(candidate):
            continue
        try:
            with open(candidate, "r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = value
        except OSError:
            continue
        return os.path.abspath(candidate)
    return None


def endpoint_of(raw: str) -> str:
    """把用户填的地址补成完整的 chat/completions 地址。

    控制台的地址有三种写法，都要能用：
    - 已经到 .../chat/completions  → 原样
    - 到 .../v1 或 .../v2          → 后面加 /chat/completions
    - 只到域名                     → 加 /v1/chat/completions
    """
    url = (raw or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1") or url.endswith("/v2"):
        return url + "/chat/completions"
    return url + "/v1/chat/completions"


def _config() -> dict | None:
    load_env()
    api_key = os.environ.get("MAAS_API_KEY", "").strip()
    raw_endpoint = os.environ.get("MAAS_ENDPOINT", "").strip()
    if not api_key or not raw_endpoint:
        return None
    return {
        "api_key": api_key,
        "endpoint": endpoint_of(raw_endpoint),
        "model": os.environ.get("MAAS_MODEL", "").strip() or DEFAULT_MODEL,
        "timeout": int(os.environ.get("MAAS_TIMEOUT", DEFAULT_TIMEOUT)),
    }


def chat(
    system_prompt: str,
    user_text: str,
    temperature: float = 0.2,
    max_tokens: int = 600,
) -> str | None:
    """调一次模型，返回正文；任何异常都返回 None。

    max_tokens 默认 600：思考内容也算在 completion_tokens 里——实测一次
    改写用掉 119 个，其中 105 个是 reasoning，正文只占 14 个。原来设 400，
    输入一长思考就能把它吃满，正文变空。600 留足余量，额外成本可忽略。
    """
    config = _config()
    if config is None:
        return None

    payload = {
        "model": config["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    # 这类模型默认先写一大段"思考"再作答。早期版本的 thinking=disabled 能关掉，
    # 但 2026-11 之后的 deepseek-v4.1-flash-1017 实例不再接受这个参数，
    # 而且不报"参数错误"，而是返回一个极具误导性的 403 ModelArts.81112
    # （字面意思是"资源已不再可用"）。实测去掉参数后同 key 同地址立刻通。
    # 所以默认不传；只有确认某个模型支持关闭时才把 MAAS_DISABLE_THINKING 设成 1。
    if os.environ.get("MAAS_DISABLE_THINKING", "0").strip() not in ("0", "false", "False"):
        payload["thinking"] = {"type": "disabled"}
    request = urllib.request.Request(
        config["endpoint"],
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config['api_key']}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config["timeout"]) as response:
            body = response.read().decode("utf-8")
        LAST_ERROR.clear()
        return _extract(json.loads(body))
    except urllib.error.HTTPError as exc:
        # 留住状态码和平台错误码，方便判断是没开通、没权限还是名字填错。
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        LAST_ERROR.clear()
        LAST_ERROR.update({"类型": "HTTP", "状态码": exc.code, "详情": detail})
        return None
    except Exception as exc:  # noqa: BLE001
        LAST_ERROR.clear()
        LAST_ERROR.update({"类型": type(exc).__name__, "详情": str(exc)[:200]})
        return None


def _extract(data: object) -> str | None:
    """从各家略有差异的响应里取正文。"""
    if not isinstance(data, dict):
        return None
    choices = data.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
        # 部分网关把正文放在 choices[0].text
        text = choices[0].get("text")
        if isinstance(text, str) and text.strip():
            return text.strip()
    for key in ("text", "content", "result", "output_text"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def self_check() -> dict:
    """自检：配置齐不齐、地址补成了什么、真调一次通不通。

    返回的字段刻意不含密钥本身，只报有没有、多长。
    """
    load_env()
    api_key = os.environ.get("MAAS_API_KEY", "").strip()
    raw_endpoint = os.environ.get("MAAS_ENDPOINT", "").strip()
    report = {
        "有密钥": bool(api_key),
        "密钥长度": len(api_key),
        "原始地址": raw_endpoint or "(空)",
        "实际请求地址": endpoint_of(raw_endpoint) or "(空)",
        "模型": os.environ.get("MAAS_MODEL", "").strip() or DEFAULT_MODEL,
        "调用结果": None,
        "错误提示": "",
    }
    if not api_key:
        report["错误提示"] = "缺 MAAS_API_KEY"
        return report
    if not raw_endpoint:
        report["错误提示"] = "缺 MAAS_ENDPOINT，控制台的推理服务页面能查到"
        return report

    answer = chat("你是一个只回答一个词的助手。", "回答：好")
    if answer is None:
        report["错误提示"] = _explain(LAST_ERROR)
        report["失败详情"] = LAST_ERROR.get("详情", LAST_ERROR.get("类型", ""))[:200]
        return report
    report["调用结果"] = answer[:40]
    return report


def _explain(error: dict) -> str:
    """把平台的状态码翻译成下一步该干什么。"""
    status = error.get("状态码")
    detail = error.get("详情", "")
    if status == 401:
        return "密钥无效或已删除，去控制台 API Key 管理重新创建"
    if status == 403 and "81006" in detail:
        return (
            "资源被冻结（ModelArts.81006）。密钥和权限都没问题，卡在账号侧："
            "常见是账户欠费、免费额度包到期，或实名认证未完成。"
            "去「费用中心」看有无欠费提示，处理完再跑一次"
        )
    if status == 403 and "81112" in detail:
        return (
            "被拒（ModelArts.81112）。这条错误有两个来源，按可能性排序："
            "① 请求体带了该模型版本不接受的参数——本项目的 thinking=disabled "
            "在 deepseek-v4.1-flash-1017 上就会触发它，返回的正是这个码，"
            "把 MAAS_DISABLE_THINKING 设成 0 即可；"
            "② 服务确实没开通，或账号欠费被停用。"
            "地址和密钥通常是好的，不要急着重建 API Key"
        )
    if status == 403 and "81004" in detail:
        return (
            "密钥能过认证，但没有调用这个模型的权限。"
            "最常见的原因是预置服务还没「开通」——回预置服务列表，"
            "找到 DeepSeek-V4.1-Flash 那一行，点「开通」，状态变成「开通」后再跑一次"
        )
    if status == 403:
        return "被拒绝，检查该密钥绑定的服务范围"
    if status == 404 and "81016" in detail:
        return "模型名和地址不匹配，核对 MAAS_MODEL 是否与控制台写法完全一致"
    if status == 404:
        return "地址不对，检查 MAAS_ENDPOINT 是否从「调用说明」里整段复制"
    if status == 429:
        return "被限流或额度用完，稍后再试或查看套餐余量"
    if status is None:
        return f"没发出请求或没收到响应：{error.get('类型', '未知')}"
    return f"HTTP {status}，看「失败详情」里的错误码"


if __name__ == "__main__":
    for key, value in self_check().items():
        print(f"{key}：{value}")
