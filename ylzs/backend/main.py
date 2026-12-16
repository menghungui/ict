"""银龄智声 · 后端骨架（B1 / B2 / B3 / B5 的可跑实现）

定位：让前端今天就有一条能调的 /api/chat，不用等正式后端。

这不是正式后端。刻意留白的地方：
    - 没有数据库、没有鉴权、没有家属通知的真实投递
    - feed 直接读 static/community 下的演示 JSON（正式版从 MySQL 取）

会话已经不在内存里了：走 session_store.py，配了 REDIS_URL 就用华为云 DCS，
连不上自动退回进程内存。所以 systemctl restart 不会再丢进行中的对话。

接口路径与字段不会再变。后端负责人按下表扩展时不用改前端：
    docs/后端任务清单.md  §3 接口总表、§4 字段定义

启动：
    pip install -r requirements.txt
    python backend/main.py             # 默认 8000
    python backend/main.py 9000

    # 或者
    uvicorn main:app --reload --port 8000     # 在 backend/ 目录下

演示建议：
    POST /api/chat 带 "use_llm": false 走纯规则，比等模型稳。
    当前账号的 MaaS 服务处于冻结状态，模型不通常态，规则层输出不受影响。
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

import session_store

# ---------------------------------------------------------------------------
# 时区：Windows 上没有系统 tzdata 时 ZoneInfo 会抛 ZoneInfoNotFoundError。
# 中国不实行夏令时，固定 +08:00 与 Asia/Shanghai 完全等价，算法层也是这么兜的。
# ---------------------------------------------------------------------------
try:
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo("Asia/Shanghai")
except Exception:  # noqa: BLE001
    TZ = timezone(timedelta(hours=8))

# ---------------------------------------------------------------------------
# sys.path 注入：必须在 import 算法层之前
#
# algo/ 内部是平铺导入（import maas、from triage import triage），
# 不注入下面这三行，`import orchestrator` 会直接报 ModuleNotFoundError。
# 改成包导入要动 algo/ 里三十多处相对引用，不值得。
# ---------------------------------------------------------------------------
_BASE = os.path.dirname(os.path.abspath(__file__))
_ALGO = os.path.join(_BASE, "algo")
if _ALGO not in sys.path:
    sys.path.insert(0, _ALGO)

from fastapi import FastAPI, Request                          # noqa: E402
from fastapi.exceptions import HTTPException                 # noqa: E402
from fastapi.middleware.cors import CORSMiddleware           # noqa: E402
from fastapi.responses import JSONResponse                   # noqa: E402
from fastapi.staticfiles import StaticFiles                  # noqa: E402
from pydantic import BaseModel, Field                        # noqa: E402

import orchestrator                                          # noqa: E402
from orchestrator import handle_turn                         # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
log = logging.getLogger("ylzs")

# 会话上限与淘汰策略都在 session_store.py 里（内存模式 500 会话、Redis 模式走 TTL）。

# 算法层万一抛异常时的兜底。老人看到这句话，不该看到技术错误。
_FALLBACK_TEXT = "我这边有点卡住了，您再说一遍，或者稍等一会儿。"


def _fallback_payload(request_id: str = "-") -> dict:
    return {
        "replies": [
            {
                "speaker": "main",
                "text": _FALLBACK_TEXT,
                "final_text": _FALLBACK_TEXT,
                "speak_text": _FALLBACK_TEXT,
                "kind": "system",
                "priority": 0,
                "options": [],
                "need_confirm": False,
            }
        ],
        "actions": [],
        "risk_level": "none",
        "blocked": False,
        "degraded": True,
        "request_id": request_id,
    }


app = FastAPI(
    title="银龄智声 · 后端骨架",
    version="0.1.0",
    description=(
        "联调桩。对话接口透传算法层 handle_turn，不做任何二次加工。\n\n"
        "**上屏用 final_text，播报用 speak_text，两者不能混。**\n\n"
        "**actions 里的 need_confirm=false 不许弹确认框。**"
    ),
)

# 开发期全开。正式部署时改成前端实际域名，见任务清单 §8。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 六个办事页与社区演示页就在 /static 下，和 serve_static.py 的路径保持一致
app.mount("/static", StaticFiles(directory=os.path.join(_BASE, "static")), name="static")


# ---------------------------------------------------------------------------
# 会话存储：Redis 优先，连不上自动退回内存（见 session_store.py）
# ---------------------------------------------------------------------------
_POSTS: list[dict] = []              # 演示期发的帖子，进程内留着
_next_post_id = [1000]


def _new_session_id() -> str:
    return "s_" + uuid.uuid4().hex[:12]


def _now_iso() -> str:
    return datetime.now(TZ).isoformat()


# ---------------------------------------------------------------------------
# 请求体
# ---------------------------------------------------------------------------
class ChatIn(BaseModel):
    text: str = Field(default="", description="老人原话。语音输入时是 ASR 结果，不要清洗、不要纠错")
    session_id: str = Field(default="", description="同一会话内不变；首次可传空串，服务端生成后回传")
    scene: str = Field(default="main", description="main=主AI，elf=小精灵")
    use_llm: bool | None = Field(
        default=None,
        description="null=算法层自行判断；false=强制纯规则（演示兜底推荐）；true=强制调模型",
    )


class OnboardIn(BaseModel):
    text: str = Field(default="", description="老人这一句。第一步传什么都会被忽略")
    state: dict | None = Field(default=None, description="上一轮返回的 state，首轮传 null")
    profile: dict | None = Field(default=None, description="已有画像，会被合并")


class PostIn(BaseModel):
    text: str = Field(description="老人原话，服务端负责改写")
    kind: str = Field(default="chat", description="chat=闲聊，help=求助，notice=通知")
    session_id: str = Field(default="", description="用于归属作者，演示期可空")


# ---------------------------------------------------------------------------
# 中间件：请求号 + 耗时日志
# ---------------------------------------------------------------------------
@app.middleware("http")
async def _with_request_id(request: Request, call_next):
    rid = uuid.uuid4().hex[:12]
    request.state.request_id = rid
    t0 = time.perf_counter()
    response = await call_next(request)
    cost = (time.perf_counter() - t0) * 1000
    # 不记请求体和密钥。老人原话可能含手机号、卡号，不进普通日志。
    log.info(
        "%s %s -> %s  %.0fms  rid=%s",
        request.method,
        request.url.path,
        response.status_code,
        cost,
        rid,
    )
    response.headers["X-Request-Id"] = rid
    return response


@app.exception_handler(Exception)
async def _on_unhandled(request: Request, exc: Exception):
    rid = getattr(request.state, "request_id", "-")
    if isinstance(exc, HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.status_code, "message": str(exc.detail), "request_id": rid},
        )
    # 算法层理论上不抛异常，但真抛了也不能让老人看见 500。
    # 返回 200 + 兜底话术，前端照常渲染。
    log.exception("未捕获异常 rid=%s path=%s", rid, request.url.path)
    return JSONResponse(status_code=200, content=_fallback_payload(rid))


# ---------------------------------------------------------------------------
# 基础
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def root():
    return {
        "name": "银龄智声 · 后端骨架",
        "docs": "/docs",
        "health": "/healthz",
        "chat": "POST /api/chat",
        "static": "/static/pay/index.html",
    }


@app.get("/healthz", summary="存活检查")
def healthz():
    """给部署和运维看。不联网，秒回。"""
    modules: dict[str, str] = {}
    for name in (
        "orchestrator",
        "style",
        "antifraud",
        "timeparse",
        "triage",
        "vitals",
        "arbitrator",
        "onboarding",
        "elf_daily",
        "feed",
        "maas",
    ):
        try:
            __import__(name)
            modules[name] = "ok"
        except Exception as exc:  # noqa: BLE001
            modules[name] = f"error: {exc}"

    from maas import load_env

    load_env()
    # 只看配置齐不齐，不验证能不能调通——那是 /api/algo/selfcheck 的事，
    # 模型不通不影响健康状态（规则层可独立出结果）。
    return {
        "status": "ok" if all(v == "ok" for v in modules.values()) else "degraded",
        "modules": modules,
        "maas": {
            "api_key": bool(os.environ.get("MAAS_API_KEY")),
            "model": os.environ.get("MAAS_MODEL") or "",
        },
        "sessions": session_store.total(),
        "session_store": session_store.backend(),
        # 配了 Redis 却显示 memory 时，这里写明原因（超时/鉴权失败/密码错）
        "session_store_error": session_store.last_error(),
        "time": _now_iso(),
    }


@app.get("/api/algo/selfcheck", summary="模型连通性自检")
def algo_selfcheck():
    """会真的发一次请求，可能等 1~8 秒。

    当前账号模型服务冻结（81006），这里会返回失败原因，属预期。
    前端不要拿它当页面阻塞条件。
    """
    import maas

    try:
        return maas.self_check()
    except Exception as exc:  # noqa: BLE001
        return {"调用结果": "异常", "错误提示": str(exc)}


# ---------------------------------------------------------------------------
# B3 · 对话（整个产品的命门）
# ---------------------------------------------------------------------------
@app.post("/api/chat", summary="一轮对话")
def chat(body: ChatIn, request: Request):
    """入参 → handle_turn → 原样返回。

    三条硬约束（见任务清单 §4.1）：
        1. final_text 上屏，speak_text 送 TTS，不能混用
        2. replies 是数组，可能 0 条、1 条或多条，按 priority 依次上屏
        3. blocked=true 时前端禁用输入框，只留「我知道了」

    注意：**没有 response_model**。加了 pydantic 响应模型会把 debug、
    next_context 等未声明字段裁掉，后端排查问题就少了一半信息。
    """
    rid = getattr(request.state, "request_id", "-")
    sid = (body.session_id or "").strip() or _new_session_id()

    ctx = session_store.get_context(sid)
    context = {
        **ctx,
        "session_id": sid,
        "scene": body.scene or "main",
        "now": _now_iso(),
    }

    result = handle_turn(body.text, context, use_llm=body.use_llm)

    # next_context 必须整份存回。少存一个键，下一轮就接不上——
    # 尤其是 fraud_history 和 pending_question，见任务清单 §1.2。
    nxt = result.get("next_context")
    if isinstance(nxt, dict):
        session_store.save_context(sid, nxt)

    _record(sid, body.text, result)

    # actions 的副作用。骨架只落日志，正式版要真的发通知/拨号，
    # 且 need_confirm=false 的动作不许弹确认框（危机场景）。
    for act in result.get("actions") or []:
        log.warning(
            "ACTION rid=%s session=%s tool=%s need_confirm=%s params=%s",
            rid,
            sid,
            act.get("tool"),
            act.get("need_confirm"),
            json.dumps(act.get("params") or {}, ensure_ascii=False),
        )

    return {**result, "session_id": sid, "request_id": rid}


def _record(sid: str, utterance: str, result: dict) -> None:
    at = _now_iso()
    batch = [{"role": "elder", "text": utterance, "at": at}]
    for rep in result.get("replies") or []:
        batch.append(
            {
                "role": rep.get("speaker", "main"),
                "final_text": rep.get("final_text", ""),
                "speak_text": rep.get("speak_text", ""),
                "kind": rep.get("kind", ""),
                "at": at,
            }
        )
    # 200 条上限和裁剪都在 session_store 里做，这里只管交一批过去。
    session_store.append_history(sid, batch)


@app.get("/api/chat/history", summary="历史消息")
def chat_history(session_id: str, limit: int = 50):
    box = session_store.get_history(session_id, 0)
    return {
        "session_id": session_id,
        "total": len(box),
        "messages": box[-abs(limit) :] if limit else box,
    }


@app.post("/api/demo/reset", summary="清空会话（演示重来用）")
def demo_reset(session_id: str = ""):
    if session_id:
        session_store.clear(session_id)
        return {"cleared": session_id}
    session_store.clear()
    # 顺手重新试探一次 Redis：万一它比后端起得晚，这里能自愈。
    session_store.reset_probe()
    return {"cleared": "all", "session_store": session_store.backend()}


# ---------------------------------------------------------------------------
# B3 · 首启引导
# ---------------------------------------------------------------------------
@app.post("/api/onboard", summary="首启引导推进一步")
def onboard_step(body: OnboardIn):
    from onboarding import onboard

    result = onboard(body.text, body.state, body.profile)
    # 引导状态跟对话会话是分开的，前端自己保存 state 并回传即可
    return result


# ---------------------------------------------------------------------------
# B10 · 社区
# ---------------------------------------------------------------------------
def _demo_pool() -> tuple[list[dict], dict]:
    """读演示数据。正式版换成 MySQL 查询，这段整个删掉。"""
    path = os.path.join(_BASE, "static", "community", "nation.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        log.warning("演示数据读取失败：%s", exc)
        return [], {}
    return data.get("posts") or [], data.get("viewer_region") or {}


@app.get("/api/feed", summary="社区信息流（三档地域 + 自动补量）")
def feed_api(level: str = "community", limit: int = 20):
    """排序与补量全部交给 feed.build_feed，不要用 SQL 重写。

    region 至少要有 city 和 community 两个键——
    少 community 会把本小区误判成全市，少 city 会全部掉到全国档。
    """
    from feed import build_feed

    posts, viewer = _demo_pool()
    posts = list(posts) + _POSTS
    result = build_feed(posts, viewer, level, datetime.now(TZ))
    if limit and limit > 0:
        result["posts"] = result["posts"][:limit]
    return result


@app.post("/api/posts", summary="发帖（服务端改写）")
def create_post(body: PostIn):
    """原文和改写版都要存。老人投诉「你把我说的改味了」时要有据可查。"""
    from style import style_post

    raw = (body.text or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="内容不能为空")

    styled = style_post(raw)
    _next_post_id[0] += 1
    item = {
        "id": _next_post_id[0],
        "nickname": "我",
        "text": styled.get("text") or raw,
        "raw_text": raw,          # 仅供后台，不返回给信息流
        "kind": body.kind if body.kind in ("chat", "help", "notice") else "chat",
        "replies": 0,
        "region": {},
        "created_at": _now_iso(),
    }
    _POSTS.append(item)
    return {
        "post": {k: v for k, v in item.items() if k != "raw_text"},
        "truncated": bool(styled.get("truncated")),
        "applied_rules": styled.get("applied_rules") or [],
    }


# ---------------------------------------------------------------------------
# 小精灵日报（前端晚上拉一次即可；定时任务由正式后端做）
# ---------------------------------------------------------------------------
@app.get("/api/elf/report", summary="小精灵日报")
def elf_report(session_id: str = ""):
    ctx = session_store.get_context(session_id)
    result = orchestrator.daily_report(ctx)
    return result


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn

    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"后端骨架：http://127.0.0.1:{port}")
    print(f"接口文档：http://127.0.0.1:{port}/docs")
    print(f"办事演示：http://127.0.0.1:{port}/static/pay/index.html")
    print(f"社区演示：http://127.0.0.1:{port}/static/community/index.html")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
