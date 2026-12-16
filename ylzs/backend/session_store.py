#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""会话存储：优先华为云 DCS Redis，连不上自动退回进程内存。

为什么要把会话从两个字典里搬出来
--------------------------------
原来 main.py 用 _SESSIONS / _HISTORY 两个模块级字典存会话，带来两个死结：

1. 进程一重启，所有进行中的对话全部丢失。演示现场一次 systemctl restart
   就断片，老人上一句刚说完「我头晕」，下一句它就不记得在问什么了。
2. uvicorn 只能开 --workers 1。多 worker 时每个进程各存各的，同一个老人
   上一句落在 A 进程、下一句被调度到 B 进程，表现是「它记不住我刚说的」
   而且**偶发**——演示抽到就是事故。

会话外置到 Redis 后这两个问题一起消失，这是接入 DCS 的真实收益，
不是为了在材料里凑一个服务名。

四条约定
--------
- 没配 REDIS_URL、连不上、超时 —— 一律退回进程内存，绝不抛异常。
  缓存没起来不能让产品整个不能说话。
- 连不上只试一次，之后本进程内永久降级。否则每条请求都先等 1 秒超时，
  老人会觉得它卡住了。（用 /api/demo/reset 或重启进程可重新试探。）
- **写的时候双写**（Redis + 内存），读优先 Redis、失败回内存。
  这样 Redis 中途挂掉，进行中的会话不会断，只是退回单机语义。
- 内存模式保留原来的淘汰策略（最多 500 会话、每会话 200 条），
  Redis 模式交给 TTL，不自己淘汰。
"""

from __future__ import annotations

import json
import os
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))

_CTX_PREFIX = "ylzs:ctx:"
_HIST_PREFIX = "ylzs:hist:"
_ALIVE_KEY = "ylzs:sessions"

_TTL = 60 * 60 * 24          # 会话保留 1 天，够演示与次日回访
MAX_SESSIONS = 500
MAX_HISTORY = 200

_LOCK = threading.RLock()

_MEM_CTX: dict[str, dict] = {}
_MEM_HIST: dict[str, list] = {}
_MEM_SEEN: dict[str, float] = {}

_STATE = {"tried": False, "client": None, "why": ""}


# ---------------------------------------------------------------------------
# 连接
# ---------------------------------------------------------------------------
_ENV_KEYS = ("REDIS_URL", "REDIS_HOST", "REDIS_PORT", "REDIS_PASSWORD", "REDIS_DB")


def _ensure_env() -> None:
    """补 REDIS_* 几个键。

    不复用 maas.load_env()：那个模块在 algo/ 下，单独测本文件时 import 不到。
    这里只认 KEY=VALUE，够用。

    分字段（REDIS_HOST 等）优先于整串 REDIS_URL：DCS 控制台强制密码至少三种
    字符组合，很容易带上 @ : / ? 这些符号，一旦拼进 URL 就把地址切碎，
    症状是「密码明明对，却认证失败或连到错的库」。
    """
    if (os.environ.get("REDIS_HOST") or "").strip():
        return
    if (os.environ.get("REDIS_URL") or "").strip():
        return
    try:
        with open(os.path.join(BASE, ".env"), "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                if key in _ENV_KEYS:
                    os.environ[key] = value.strip().strip('"').strip("'")
    except OSError:
        return


def _client():
    """拿到 Redis 客户端；拿不到返回 None，且本进程内不再重试。"""
    if _STATE["tried"]:
        return _STATE["client"]
    _STATE["tried"] = True
    _ensure_env()
    host = (os.environ.get("REDIS_HOST") or "").strip()
    url = (os.environ.get("REDIS_URL") or "").strip()
    if not host and not url:
        return None
    try:
        import redis  # 延迟导入：没装包也不影响服务启动

        opts = dict(
            decode_responses=True,
            socket_timeout=1,
            socket_connect_timeout=1,
            health_check_interval=30,
        )
        if host:
            client = redis.Redis(
                host=host,
                port=int((os.environ.get("REDIS_PORT") or "6379").strip() or "6379"),
                password=(os.environ.get("REDIS_PASSWORD") or "").strip() or None,
                db=int((os.environ.get("REDIS_DB") or "0").strip() or "0"),
                **opts,
            )
        else:
            client = redis.Redis.from_url(url, **opts)
        client.ping()
        _STATE["client"] = client
        _STATE["why"] = ""
    except Exception as exc:  # noqa: BLE001
        # 记下原因：连不上和密码错都表现为「降级成内存」，不记就没法查
        _STATE["why"] = f"{type(exc).__name__}: {exc}"[:160]
        _STATE["client"] = None
    return _STATE["client"]


def last_error() -> str:
    """上次连接失败的原因，成功时为空串。给 /healthz 排查用。"""
    return _STATE.get("why") or ""


def _die() -> None:
    """运行中出错：断开并永久降级，避免每条请求都先等超时。"""
    client = _STATE["client"]
    _STATE["client"] = None
    try:
        if client is not None:
            client.close()
    except Exception:  # noqa: BLE001
        pass


def backend() -> str:
    """"redis" 或 "memory"。健康检查里会露出来，材料要截图就看这里。"""
    return "redis" if _client() is not None else "memory"


def reset_probe() -> None:
    """重新试探一次连接（Redis 起晚了或已恢复时调用）。"""
    _STATE["tried"] = False
    _STATE["client"] = None


# ---------------------------------------------------------------------------
# 内存侧
# ---------------------------------------------------------------------------
def _evict_mem() -> None:
    if len(_MEM_CTX) <= MAX_SESSIONS:
        return
    oldest = sorted(_MEM_SEEN.items(), key=lambda kv: kv[1])[: len(_MEM_CTX) - MAX_SESSIONS]
    for sid, _ in oldest:
        _MEM_CTX.pop(sid, None)
        _MEM_HIST.pop(sid, None)
        _MEM_SEEN.pop(sid, None)


# ---------------------------------------------------------------------------
# 对外接口（main.py 只用这几个）
# ---------------------------------------------------------------------------
def get_context(sid: str) -> dict:
    client = _client()
    if client is not None:
        try:
            raw = client.get(_CTX_PREFIX + sid)
            if raw:
                return json.loads(raw)
        except Exception:  # noqa: BLE001
            _die()
    with _LOCK:
        return dict(_MEM_CTX.get(sid) or {})


def save_context(sid: str, ctx: dict) -> None:
    with _LOCK:
        _MEM_CTX[sid] = ctx
        _MEM_SEEN[sid] = time.time()
        _evict_mem()

    client = _client()
    if client is None:
        return
    try:
        pipe = client.pipeline()
        pipe.set(_CTX_PREFIX + sid, json.dumps(ctx, ensure_ascii=False), ex=_TTL)
        pipe.sadd(_ALIVE_KEY, sid)
        pipe.expire(_ALIVE_KEY, _TTL * 2)
        pipe.execute()
    except Exception:  # noqa: BLE001
        _die()


def append_history(sid: str, messages: list) -> None:
    if not messages:
        return
    with _LOCK:
        box = _MEM_HIST.setdefault(sid, [])
        box.extend(messages)
        if len(box) > MAX_HISTORY:
            del box[: len(box) - MAX_HISTORY]

    client = _client()
    if client is None:
        return
    try:
        key = _HIST_PREFIX + sid
        pipe = client.pipeline()
        pipe.rpush(key, *[json.dumps(m, ensure_ascii=False) for m in messages])
        pipe.ltrim(key, -MAX_HISTORY, -1)
        pipe.expire(key, _TTL)
        pipe.execute()
    except Exception:  # noqa: BLE001
        _die()


def get_history(sid: str, limit: int = 50) -> list:
    client = _client()
    if client is not None:
        try:
            end = -1
            start = -abs(limit) if limit else 0
            raw = client.lrange(_HIST_PREFIX + sid, start, end)
            if raw:
                return [json.loads(x) for x in raw]
        except Exception:  # noqa: BLE001
            _die()
    with _LOCK:
        box = _MEM_HIST.get(sid) or []
        return list(box[-abs(limit):]) if limit else list(box)


def total() -> int:
    client = _client()
    if client is not None:
        try:
            return int(client.scard(_ALIVE_KEY))
        except Exception:  # noqa: BLE001
            _die()
    with _LOCK:
        return len(_MEM_CTX)


def clear(sid: str = "") -> None:
    client = _client()
    if client is not None:
        try:
            if sid:
                client.delete(_CTX_PREFIX + sid, _HIST_PREFIX + sid)
                client.srem(_ALIVE_KEY, sid)
            else:
                for key in client.scan_iter("ylzs:*", count=200):
                    client.unlink(key)
        except Exception:  # noqa: BLE001
            _die()

    with _LOCK:
        if sid:
            _MEM_CTX.pop(sid, None)
            _MEM_HIST.pop(sid, None)
            _MEM_SEEN.pop(sid, None)
        else:
            _MEM_CTX.clear()
            _MEM_HIST.clear()
            _MEM_SEEN.clear()


if __name__ == "__main__":
    print(f"存储后端：{backend()}")
    print(f"当前会话数：{total()}")
    save_context("demo", {"turn_index": 1})
    append_history("demo", [{"role": "elder", "text": "试一句"}])
    print("写入后读回：", get_context("demo"), get_history("demo"))
    print(f"写入后会话数：{total()}")
    clear("demo")
    print(f"清理后会话数：{total()}")
