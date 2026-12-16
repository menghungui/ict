#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""v2 会话键值：华为云 DCS Redis 优先，连不上退回进程内存。

为什么需要这个
--------------
v2api 原来把会话放在 `_SESSIONS` 字典里，问题跟主线改造前一模一样：
进程重启即清（演示现场一次 restart 就断片），且 uvicorn 只能开 1 个 worker
（多 worker 各存各的，老人上一句就「记不住」且偶发）。

key 与主线 `backend/session_store.py` 完全一致（`ylzs:ctx:{sid}`），
所以两个后端共享同一份会话，从 8011 切到 8010 不会丢上下文。

三条约定
--------
- 没配 REDIS_URL、连不上、超时 —— 一律退回内存，绝不抛异常。
- 连不上只试一次，之后本进程内永久降级。否则每条请求先等 1 秒超时，
  老人会觉得它卡住。
- 写双写（Redis + 内存），读优先 Redis、失败回内存。Redis 中途挂掉
  不会把进行中的会话断掉。
"""

from __future__ import annotations

import json
import os
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))

_CTX_PREFIX = "ylzs:ctx:"
_ALIVE_KEY = "ylzs:sessions"
_TTL = 60 * 60 * 24
MAX_SESSIONS = 500

# ── 长记忆（2026-12-05 晚，拍板③）────────────────────────────────
# 会话 24 小时到期。老人昨天说完、今天这个点儿之后再说，ctx 整个没了 ——
# 「我有糖尿病」「我闺女半个月没来看我」跟着一起没。
# 这两类东西不该按「会话」算寿命，所以单独存一份，30 天。
#
# 只存这三项，故意存得很窄：多存一项，就多一项会在 30 天后变成
# 「它还在说上个月那件事」。病与人是老人自己交代过的长期事实，
# 进行中的对话（问诊槽位、上一句问话）一律不进来。
_MEM_KEY = "ylzs:mem:"
_MEM_TTL = 60 * 60 * 24 * 30
_MEM_LONG = ("hl", "kin", "social_name")
_MEMKEEP: dict[str, dict] = {}

_LOCK = threading.RLock()
_MEM: dict[str, dict] = {}
_SEEN: dict[str, float] = {}
_STATE = {"tried": False, "client": None, "why": ""}

# .env 的两个候选：v2api 自己的，和主线 backend 的（线上在后者）
_ENV_CANDIDATES = (
    os.path.join(BASE, ".env"),
    os.path.join(BASE, os.pardir, "backend", ".env"),
)

_ENV_KEYS = ("REDIS_URL", "REDIS_HOST", "REDIS_PORT", "REDIS_PASSWORD", "REDIS_DB")


def _ensure_env() -> None:
    """分字段优先于整串 URL：DCS 密码带 @ : / ? 时，拼进 URL 会解析错。"""
    if (os.environ.get("REDIS_HOST") or "").strip():
        return
    if (os.environ.get("REDIS_URL") or "").strip():
        return
    for path in _ENV_CANDIDATES:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    if key in _ENV_KEYS:
                        os.environ[key] = value.strip().strip('"').strip("'")
        except OSError:
            continue


def _client():
    if _STATE["tried"]:
        return _STATE["client"]
    _STATE["tried"] = True
    _ensure_env()
    host = (os.environ.get("REDIS_HOST") or "").strip()
    url = (os.environ.get("REDIS_URL") or "").strip()
    if not host and not url:
        return None
    try:
        import redis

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
        _STATE["why"] = f"{type(exc).__name__}: {exc}"[:160]
        _STATE["client"] = None
    return _STATE["client"]


def last_error() -> str:
    """上次连接失败的原因，成功时为空串。给健康检查排查用。"""
    return _STATE.get("why") or ""


def _die() -> None:
    client = _STATE["client"]
    _STATE["client"] = None
    try:
        if client is not None:
            client.close()
    except Exception:  # noqa: BLE001
        pass


def backend() -> str:
    return "redis" if _client() is not None else "memory"


def _evict() -> None:
    if len(_MEM) <= MAX_SESSIONS:
        return
    oldest = sorted(_SEEN.items(), key=lambda kv: kv[1])[: len(_MEM) - MAX_SESSIONS]
    for sid, _ in oldest:
        _MEM.pop(sid, None)
        _SEEN.pop(sid, None)


def get(sid: str) -> dict:
    client = _client()
    if client is not None:
        try:
            raw = client.get(_CTX_PREFIX + sid)
            if raw:
                return json.loads(raw)
        except Exception:  # noqa: BLE001
            _die()
    with _LOCK:
        return dict(_MEM.get(sid) or {})


def set(sid: str, ctx: dict) -> None:  # noqa: A001 - 这里 set 就是最自然的命名
    with _LOCK:
        _MEM[sid] = ctx
        _SEEN[sid] = time.time()
        _evict()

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


def keep_long(sid: str, ctx: dict) -> None:
    """把「病与人」另存一份，活得比会话长（30 天）。

    只存 `_MEM_LONG` 三项，而且只存**确实有内容**的：
    空档也存的话，读回来是 `{"hl": {}}`，下游还得再判一次空。
    """
    if not isinstance(ctx, dict):
        return
    d = {}
    for k in _MEM_LONG:
        v = ctx.get(k)
        if isinstance(v, dict) and v.get("items"):
            d[k] = v
        elif isinstance(v, str) and v.strip():
            d[k] = v
    if not d:
        return

    with _LOCK:
        old = dict(_MEMKEEP.get(sid) or {})
        old.update(d)
        _MEMKEEP[sid] = old
        # 内存后端也要封顶，否则 30 天不重启会一直长。
        # dict 保插入序，先来的先丢 —— 和 _evict 的顺序一致。
        if len(_MEMKEEP) > MAX_SESSIONS:
            for k in list(_MEMKEEP)[: len(_MEMKEEP) - MAX_SESSIONS]:
                _MEMKEEP.pop(k, None)
        snap = old

    client = _client()
    if client is None:
        return
    try:
        client.set(_MEM_KEY + sid, json.dumps(snap, ensure_ascii=False), ex=_MEM_TTL)
    except Exception:  # noqa: BLE001
        _die()


def long_of(sid: str) -> dict:
    """读长记忆。没有就返回空 dict —— 首次使用的老人不该看见任何东西。"""
    client = _client()
    if client is not None:
        try:
            raw = client.get(_MEM_KEY + sid)
            if raw:
                d = json.loads(raw)
                return d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001
            _die()
    with _LOCK:
        return dict(_MEMKEEP.get(sid) or {})


def total() -> int:
    client = _client()
    if client is not None:
        try:
            return int(client.scard(_ALIVE_KEY))
        except Exception:  # noqa: BLE001
            _die()
    with _LOCK:
        return len(_MEM)


def clear(sid: str = "") -> None:
    client = _client()
    if client is not None:
        try:
            if sid:
                client.delete(_CTX_PREFIX + sid)
                client.srem(_ALIVE_KEY, sid)
        except Exception:  # noqa: BLE001
            _die()
    with _LOCK:
        if sid:
            _MEM.pop(sid, None)
            _SEEN.pop(sid, None)
        else:
            _MEM.clear()
            _SEEN.clear()
