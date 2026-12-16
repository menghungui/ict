#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 自带薄后端（8011）

它只做两件事，都是主线后端（8010）没做或做不了的：

1. **给对话加一道急症前哨**（guard.py）
   实测过：主线对「吐血了」「他突然抽过去了」「说话不利索了」「一只手麻得抬不起来」
   一律回「您说，我听着呢。」（兜底）。这里只在**编排结果本身是兜底**时接管，
   所以不抢防骗、轻生、危险读数的优先级，零回归。

2. **给社区九页真数据**（store.py）
   浏览、顶、发帖、回应、举报、意见反馈、街访公告全部落盘，重启不丢。
   原来 community/post/me 三页的数字是写死在 HTML 里的，评委一问就露。

跑法（本地）：
    YLZS_ALGO=D:/ylzs/backend/algo python v2api/main.py 8011
服务器上由 systemd 拉起，nginx 把 /api/v2/ 反代到这里。
"""

import hmac
import io
import os
import sys
import datetime

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import guard          # noqa: E402
import moderation     # noqa: E402  发帖审核：脏话当场不让过（2026-12-10）
import anti_live      # noqa: E402
import factbook       # noqa: E402  常识库：偏方、维权、中药毒性、吃药忌口
import belief         # noqa: E402  信念层：信偏方 / 信神佛 / 保健品推销
import childcare      # noqa: E402  隔代育儿：孩子受伤 / 发育 / 皮疹 / 话术
import elfsay         # noqa: E402  小包插话：三轮一次 + 重要信息必辅助
import emotion        # noqa: E402  情感计算：情绪→强度→意图→策略，以及回复校验
import kin            # noqa: E402  人物与医嘱记忆：他儿子、他闺女、大夫说过什么
import route          # noqa: E402  统一路由：需求分层（求助/倾诉/闲聊/危机）+ 主导角色
import ocr            # noqa: E402  图片认字：老人截图/单据 → 文字（华为云 OCR）
import symp           # noqa: E402  症状追问：把「肚子疼」后面那几句接住（2026-11-25）
import healthlog      # noqa: E402  健康档案：他说过的慢病 / 用药 / 一个人住（2026-11-26）
import chatplay       # noqa: E402  闲聊：棋牌 / 兵法 / 给人出主意（2026-11-30）
import service        # noqa: E402  陪您办：多轮办事会话（2026-12-11 重写，原三格作废）
import netinfo        # noqa: E402  联网查：今日要闻 / 民生政策（2026-12-11 用户要求「必须有联网能力」）
import daybreak       # noqa: E402  跨天上下文：隔天清「进行中的对话」，留下病与人
import easter         # noqa: E402  彩蛋词条：表在 easter.json，加一条不用改引擎（2026-12-01）
import hospital       # noqa: E402  医院指路：不给诊断，给真大夫的入口（2026-12-02）
import sis            # noqa: E402
import stats          # noqa: E402  分层命中计数：哪一层在接话、兜底率多少
import store          # noqa: E402
import weather        # noqa: E402


# ── 找 algo：只 import，不改一个字符 ─────────────────────────────
def _find_algo():
    cands = []
    env = os.environ.get("YLZS_ALGO")
    if env:
        cands.append(env)
    cands += [
        os.path.join(BASE, "backend", "algo"),          # 部署包里的位置
        os.path.join(os.path.dirname(BASE), "ylzs", "backend", "algo"),
        r"D:/ylzs/backend/algo",                        # 本地开发
    ]
    for c in cands:
        if c and os.path.isdir(c) and os.path.isfile(os.path.join(c, "orchestrator.py")):
            return c
    return None


ALGO = _find_algo()
orchestrator = None
ALGO_ERR = ""
if ALGO:
    sys.path.insert(0, ALGO)
    try:
        import orchestrator            # noqa: E402
    except Exception as e:             # pragma: no cover
        ALGO_ERR = "%s: %s" % (type(e).__name__, e)
else:
    ALGO_ERR = "找不到 algo 目录（可用环境变量 YLZS_ALGO 指定）"

from fastapi import FastAPI, HTTPException, Header       # noqa: E402
from fastapi.responses import Response                  # noqa: E402  语音合成要回二进制
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from pydantic import BaseModel                      # noqa: E402

import kv                                           # noqa: E402  会话键值，Redis 优先


# 启动时把「每天从官方站取防骗内容」的线程拉起来。
# 它自己 sleep 20 秒再动，不跟端口启动抢网络；抓不到就留着上一份并标 stale。
from contextlib import asynccontextmanager  # noqa: E402


@asynccontextmanager
async def _lifespan(_app):
    anti_live.start()
    yield


app = FastAPI(title="银龄智声 v2", version="1.0", lifespan=_lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])


def _now_iso():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


# ── 1. 对话 ─────────────────────────────────────────────────────
class ChatIn(BaseModel):
    session_id: str = "demo"
    text: str = ""
    context: dict | None = None


def _final_text(res: dict) -> str:
    """取这一轮真正说出口的那句。结构可能有两种，两种都吃。"""
    replies = res.get("replies") or []
    if replies and isinstance(replies[0], dict):
        one = replies[0]
        return (one.get("final_text") or one.get("text") or "").strip()
    return (res.get("final_text") or "").strip()


@app.post("/api/v2/chat")
def chat(inp: ChatIn):
    if orchestrator is None:
        raise HTTPException(503, "算法层未就绪：%s" % ALGO_ERR)
    text = (inp.text or "").strip()
    ctx = kv.get(inp.session_id)
    if inp.context:
        ctx.update(inp.context)
    ctx["session_id"] = inp.session_id
    _now = _now_iso()
    ctx["now"] = _now

    # 把「病与人」从长记忆里补回来（2026-12-05 晚，拍板③）。
    # 会话存在 kv 里，Redis TTL 是 24 小时 —— 老人昨天说完、今天这个点儿之后
    # 再说，ctx 整个是空的。hl（糖尿病、吃着什么药）和 kin（儿子开出租、
    # 闺女半个月没来）不该跟着会话一起到期，所以另有一份 30 天的。
    #
    # **只在 ctx 里没有这一项时才补**：会话里现成的永远是最新的，
    # 拿 30 天前的老档去盖它，等于把老人昨天刚改的说法又改回去。
    try:
        _lm = kv.long_of(inp.session_id)
        for _k in ("hl", "kin", "social_name"):
            if _lm.get(_k) and not ctx.get(_k):
                ctx[_k] = _lm[_k]
    except Exception as e:  # noqa: BLE001
        print("[longmem] 读跳过：", e)

    # 跨天复位（2026-12-05 晚，拍板③）。
    # 必须排在 healthlog / kin / orchestrator 之前 —— 它要清的正是
    # 「进行中的对话」（昨天那句 last_ask、问到一半的症状槽位）。
    # 晚一步，下面几层就已经按昨天那半句话走过一遍了，再清也白清。
    #
    # 只清「进行中」，不清「长期」：hl（病）和 kin（人）一律留着，
    # 那是老人昨天交代过、今天不该让他再说一遍的东西。
    # 判据写在 daybreak.py 文件头：跨自然日 且 间断 ≥ 3 小时。
    try:
        _day = daybreak.roll(ctx, _now)
        if _day.get("new_day"):
            print("[daybreak] 换天，间断 %s 小时，清掉：%s"
                  % (_day.get("gap_h"), _day.get("dropped")))
    except Exception as e:  # noqa: BLE001
        _day = {"new_day": False}
        print("[daybreak] 跳过：", e)

    # 先记档案（2026-11-26）：老人这一句里有没有「我有糖尿病」「我吃着降压药」
    # 这种一辈子只说一次的事。记在最前面，后面的问诊、分诊、小包都要用。
    try:
        new_facts = healthlog.absorb(text, ctx)
    except Exception as e:  # noqa: BLE001
        new_facts = []
        print("[healthlog] 抽取失败：", e)

    # 再记「人」（2026-12-04）：老人这一句里有没有「我儿子是开出租的」
    # 「我闺女前天来看我了」「大夫让我少吃盐」。
    # 和上面分工不同：healthlog 记他自己身上有什么，这里记他身边有谁、谁干了什么。
    # 必须分开 —— healthlog 见到「我儿子」会整句跳过（那是别人的病），
    # 一起塞进去，人物这条就永远抽不出来。
    try:
        new_kin = kin.absorb(text, ctx)
    except Exception as e:  # noqa: BLE001
        new_kin = []
        print("[kin] 抽取失败：", e)

    res = orchestrator.handle_turn(text, ctx)

    # ── 同一句追问不连续问第二次（2026-11-18 实测缺陷）───────────────
    # 老人说「我头晕」，小智问「转圈还是站不稳」；老人接着说「我好开心」，
    # 算法层把这句当「对追问的补充」，拼成「头晕，我好开心」再判一次，
    # 判出来还是头晕、还是缺信息，于是原封不动又问一遍 —— 现场表现为
    # 「不管我说什么，它都回同一句话」，聊天根本进行不下去。
    # 判据：这一轮说出口的和上一轮一字不差，说明老人没在回答那个问题。
    # 处置：把 pending 摘掉重跑一次，让后面的情绪/兜底分支接住，而不是继续复读。
    prev_ask = (ctx.get("last_ask") or "").strip()
    said = _final_text(res)
    if prev_ask and said and said == prev_ask:
        ctx2 = {k: v for k, v in ctx.items() if k not in ("pending_symptom", "pending_question")}
        res2 = orchestrator.handle_turn(text, ctx2)
        said2 = _final_text(res2)
        if said2 and said2 != prev_ask:
            res = res2

    # 只在编排结果是兜底时才接管——已有分支一律不动
    # 上一轮最后一句要传进守卫（2026-12-05 晚）：兜底靠它判断
    # 「刚刚已经问过」，同一节奏不连着问两遍。
    _prev = str(ctx.get("last_ask") or "")

    # ── 陪您办会话（2026-12-11 按用户重述的流程重写）────────────────────
    # 位置必须在 guard.apply **之前**，理由有两条：
    #   ① 老人答「要」时，social 的 pip_yes 也在 guard 里认这一个字。
    #      两个都认，谁先跑谁说了算 —— 办事会话知道自己在问什么，让它先判。
    #   ② 「我要办事」在 guard 里会被 route_task 顺手接成一句旧话术，
    #      而 route_task 跑在 apply 最前面（MEMORY 36b），晚了就抢不回来。
    # 让路原则写进 service.turn：会话中只认明确推进／求助／软件名，
    # 剩下的一律返回 None —— 老人正说「下一步」，下一句可能是「我胸口疼」。
    _svc_st = None
    _svc_r, _svc_st = service.turn(text, ctx)
    if _svc_r:
        res = service.to_res(res, _svc_r, _svc_st)
        _hit = "service"
        _svc_elf = res.get("elf_say") or ""
    else:
        res, _hit = guard.apply(text, res, _prev)
        _svc_elf = ""

    # 症状追问（2026-11-25）。
    # 为什么必须排在 guard 之后：急症、防骗、育儿、血压都归 guard 管，
    # 这一层只管「老人说肚子疼，然后一句一句答」这种慢问题。
    # 排在 guard 之前的话，「肚子疼还吐血」会被它接成追问，把要命的事问没了。
    #
    # 对 hit="sleep" / "body_ache" 放行（2026-11-25 晚、11-26 补）：
    #   「夜里咳得睡不着」会被 social 的睡眠条目接走，回一段「躺下别刷手机、安眠药别加量」；
    #   「我腰疼」会被「身上疼」那条通用安慰接走，回「疼起来磨人，坐下歇歇」。
    #   这两句听着都对，但都问不下去 —— 老人想说的是哪儿疼、疼多久。
    #   它们都不在要命那一档，让给症状层；真正的急症（guard_emergency）照旧不许碰。
    # 先给个默认值：这行以前靠短路求值侥幸不报错
    # （第 187 行 `if new_facts and not _hit and not _symp_hit`，
    #   _hit 非空时短路，永远读不到它）。加闲聊层要读它，必须显式初始化。
    # 医院指路（2026-12-02）：老人问「这病要不要紧」「会不会是癌」。
    # 排在问诊**之前** —— 他心里那个疙瘩不解开，问「疼多久了」他听不进去。
    # 排在 guard **之后** —— 急症已经在上面管了，这里不许抢「胸口疼还冒冷汗」。
    # 只给真大夫的入口，不给诊断：五条红线第 5 条。
    _hosp_hit = None
    if not _hit:
        res, _hosp_hit = hospital.apply(text, res, ctx)

    _symp_hit = None
    if not _hosp_hit and (not _hit or str(_hit) in ("sleep", "body_ache")):
        res, _symp_hit = symp.apply(text, res, ctx)

    # 联网查（2026-12-11，用户原话「小智小包必须有联网获取信息的能力」）。
    #
    # 位置：在 guard / hospital / symp **之后**（急症、指路、症状都要先跑），
    # 又在 easter / chatplay **之前**（那两个是闲聊接话，会把「养老金涨了吗」
    # 接成「嗯，您说说」—— 等于一句没答，这是这一层存在的唯一理由）。
    #
    # 只在他**明说要查**的时候动，判据在 netinfo.want()：整句短语，不用宽词。
    # 为什么不用宽词：见 MEMORY 第 6 条，「新闻」两个字能出现在
    # 「我看新闻上说吃这个好」里，「补贴」能出现在「我闺女单位发补贴」里 ——
    # 宽词一进判据，老人聊天就被当成在下命令。
    _net_hit = None
    if not _hit and not _symp_hit and not _hosp_hit:
        try:
            _net = netinfo.answer(text)
        except Exception:                    # noqa: BLE001
            _net = None                      # 联网层自己出事，不许拖垮这一轮
        if _net and _net.get("say"):
            _say = _net["say"]
            _kind = str(_net.get("kind") or "")
            res["replies"] = [{
                "speaker": "main", "text": _say,
                "speak_text": _say.replace("\n", " "),
                # kind 用 "net" 是有意的：前端不读 kind（grep 过），
                # 但它能让人一眼看出这句是查来的，不是model编的。
                # priority 给 60：兜底判据是 chat + priority≤10，
                # 60 不会被 `guard.is_fallback()` 当成兜底。
                "kind": "net", "priority": 60, "options": [],
                "need_confirm": False, "final_text": _say,
                "source": "netinfo_" + _kind,
            }]
            # 出处随话一起递出去：页面上要能指着它说「这是哪儿说的」。
            res["net"] = {
                "kind": _kind,
                "ok": bool(_net.get("ok")),
                "items": _net.get("items") or [],
                "src": _net.get("src") or {},
                "why": _net.get("why") or "",
            }
            _net_hit = _net

    # 彩蛋词条（2026-12-01）排在闲聊之前：彩蛋是「故意点名问的那一句」，
    # 被闲聊层按词表接走就听不到原话了。但仍在 guard/symp 之后 ——
    # 老人说「XX 说我胸口疼」，先管胸口，不念彩蛋。
    # 联网查命中时两个都不跑：他要的是外面那条消息，不是听梗，也不是闲聊。
    _ep_hit = None
    _cp_hit = None
    if not _hit and not _symp_hit and not _hosp_hit and not _net_hit:
        res, _ep_hit = easter.apply(text, res, ctx)

    if (not _hit and not _symp_hit and not _hosp_hit and not _ep_hit
            and not _net_hit):
        res, _cp_hit = chatplay.apply(text, res, ctx)

    # 兜底那句也换着说（2026-11-28）。
    # 放在这里而不是 guard 最后一步：apply 有几处「不接管就早退」的分支
    # （818/864/955），那些早退走的正是兜底，加在最后就一次都执行不到。
    # 判据很窄（kind=chat + priority≤10 + 就是那句「您说，我听着呢」），
    # 急症、防骗、轻生、健康都有自己的 kind/priority，进不来。
    try:
        guard.soft_fallback(res, text, _prev)
    except Exception:  # noqa: BLE001
        pass

    # 老人只是在告知病史（「我有糖尿病」），主线接不住，回的是兜底
    # 「您说，我听着呢」。这一句把它换成「记下了」——
    # 他把一辈子的病交给你，回一句「请讲」，比不回还冷。
    # 只在 guard/symp 都没接管、且确实是兜底时才动。
    if new_facts and not _hit and not _symp_hit and not _hosp_hit:
        r0 = (res.get("replies") or [{}])[0]
        if (str(r0.get("kind") or "") == "chat"
                and int(r0.get("priority") or 0) <= 10):
            _say = healthlog.ack(new_facts)
            if _say:
                res["replies"] = [{
                    "speaker": "main", "text": _say,
                    "speak_text": _say.replace("\n", " "),
                    "kind": "chat", "priority": 40, "options": [],
                    "need_confirm": False, "final_text": _say,
                    "source": "healthlog_ack",
                }]
                # 不清空 new_facts：小智只是确认了事实，
                # 「这肯定很不好受吧」那句要给小包说 —— 两头分工，不抢同一件事。

    # 「人」的事（2026-12-04）。老人说「我儿子是开出租的」「我闺女前天来看我了」
    # 「大夫让我少吃盐」—— 主线一句都接不住，回的是兜底「哦，是这样啊」。
    # 那正是他最想让人接住的一类话：说儿女，是说给别人听的陪伴需求。
    #
    # 为什么排在 healthlog 之后：两句同时命中时（「大夫说我有糖尿病」），
    # 病那一条更重要 —— 后面问诊要用它，让 healthlog 先接管，这里不抢。
    # happy 单独放行（2026-12-04）：老人说「我孙子考上大学了」，guard 的喜事分支
    # 会先接管，回一句「是刚发生的，还是憋了好几天才想起来说」—— 有点像审问。
    # 家常层能把他说的那个人和那件事原样讲一遍，比通用喜事句贴得多。
    # 只放行 happy 这一种，急症/防骗/轻生照旧进不来。
    if (not _hit or str(_hit) == "happy") and not _symp_hit and not _hosp_hit:
        r0 = (res.get("replies") or [{}])[0]
        _is_fb = (str(r0.get("kind") or "") == "chat"
                  and int(r0.get("priority") or 0) <= 10)
        # 有新的「人」的事实、而 guard 一条都没命中时也接管：
        # 「我孙子考上大学了，全家就我一个最高兴」这类会落进 soft 回复
        # 「那太好了。您多说说，我听着呢」—— 又是句尾关门，而且没接住他说的那个人。
        _happy = bool(new_kin) and (_hit is None or str(_hit) == "happy")
        if (_is_fb or _happy) and str(r0.get("source") or "") != "healthlog_ack":
            _tn = int(ctx.get("turn_n") or 0)
            _say = kin.ack(new_kin, _tn, text) if new_kin else ""
            if not _say:
                # 这一轮没有新事，但他又提起了某个人 —— 引一句他以前说过的。
                # 判据要窄：**这一句里确实出现了那个人**才算，
                # 不是「他以前提过任何一个人」就翻旧账。翻错人比不翻更伤。
                _who = kin.who_in(text)
                if _who:
                    _say = kin.recall_line(ctx.get("kin"), _who, _tn,
                                           again=kin.asking(text))
            if _say:
                res["replies"] = [{
                    "speaker": "main", "text": _say,
                    "speak_text": _say.replace("\n", " "),
                    "kind": "chat", "priority": 40, "options": [],
                    "need_confirm": False, "final_text": _say,
                    "source": "kin_ack",
                }]

    # 第四层（2026-12-09）：连着两轮谁都没接住 → 主动提一句他刚说过的事。
    #
    # 为什么单独一段、不并进上面那块：上面要求 `_hit` 为空（guard 一条都没命中），
    # 可这一轮往往是被"通用承接"接走的 —— `guard_follow` 的「嗯，还有呢，我听着」、
    # `guard_invite` 的「哦，是这样啊」。那两句听起来在听，其实一个字都没接上，
    # 连着两轮下来他一样会停口。所以判据看的是**这一轮有没有真内容**，
    # 不是 guard 有没有命中。
    #
    # 两个前提同时成立才开口：
    #   ① 上一轮也是弱承接（`fb_streak ≥ 1`）—— 第一轮就翻旧账像答非所问；
    #   ② 记忆里真有他刚说过的条目（`recall_last` 挑不到就返回空串）。
    # 只说一条、说一次（说过标 `said`）——「宁可不说，不许编」。
    if int(ctx.get("fb_streak") or 0) >= 1:
        _r0q = (res.get("replies") or [{}])[0]
        _sq = str(_r0q.get("source") or "")
        _weak = ((str(_r0q.get("kind") or "") == "chat"
                  and int(_r0q.get("priority") or 0) <= 10)
                 or _sq in ("guard_follow", "guard_invite"))
        if _weak:
            _line = kin.recall_last(ctx.get("kin"), int(ctx.get("turn_n") or 0))
            if _line:
                res["replies"] = [{
                    "speaker": "main", "text": _line,
                    "speak_text": _line.replace("\n", " "),
                    "kind": "chat", "priority": 40, "options": [],
                    "need_confirm": False, "final_text": _line,
                    "source": "kin_recall",
                }]

    # 小包要不要在这轮补一句（2026-11-24）。
    # 必须排在 guard 之后：风险等级是守卫改过的，先算会判反。
    # 它只往 res 上挂一个 elf_say，不动小智那一句；前端是否显示
    # 还要看老人有没有把小包拉进聊天页（inChat）。
    res = elfsay.attach(text, res, ctx, new_facts)

    # 办事会话里小包说什么，**完全由 service 定**：它要在「您在意哪一样」那一步
    # 帮老人把选择拆开；别的轮次不该插话。
    # 交给 elfsay 会被它按情绪桶改写（实测退出那轮回了「听得出来，您挺在意的」
    # —— 老人刚说「算了不办了」，这句等于在替他难受，方向反了）。
    if _svc_r:
        if _svc_elf:
            res["elf_say"] = _svc_elf
        else:
            res.pop("elf_say", None)

    # ── 情感计算层（2026-12-02）─────────────────────────────────────
    # 判四件事：他是什么情绪、有多重、要的是什么、该用哪种策略。
    # 结果挂在 `emotion` 字段上，前端可据此显示状态，日志可回答
    # 「这一轮为什么这么回」，答辩时能指着判据说清依据。
    #
    # **不改话术**，这是有意的：现有 893 项断言全部建立在
    # 「同输入同输出」上，半路换一套话术会把它们全打红，
    # 而收益只是换个说法。这一层产出的是**判断**，不是台词。
    #
    # 位置也有讲究：放在 elfsay 之后、写 next_context 之前。
    # 之后 —— 要校验的是最终说出口的那两句（小智 + 小包）；
    # 之前 —— ctx 里还是上一轮的情绪历史，才能判「是否已连续三轮」。
    emo = None
    try:
        emo = emotion.analyze(text, ctx)
        # 生成完的话过一遍禁语校验。**只报不拦** ——
        # 拦了老人会收到空回复，那比一句不完美的话更糟；
        # 报出来是为了让人看见（写日志），下一轮能改。
        _flag = emotion.check_reply(_final_text(res))
        _elf = str(res.get("elf_say") or "").strip()
        if _elf:
            _flag = _flag + [(t, w, "小包：" + d)
                             for (t, w, d) in emotion.check_reply(_elf)]
        if _flag:
            emo["reply_flag"] = _flag
            print("[emotion] 禁语:", _flag, "|", _final_text(res)[:40])
        res["emotion"] = emo
    except Exception as e:  # noqa: BLE001
        # 这一层坏了不许影响说话 —— 它是解释层，不是必经路径
        print("[emotion] 跳过：", e)

    # 统一路由：把「核心说法 / 程度词 / 语气 / 情绪强度」合成
    # 「需求分层（求助·倾诉·闲聊·危机）+ 主导角色」。
    # **同样只打标签，不改一个字的话术** —— 理由写在 route.py 文件头：
    # 我们这两个角色不是同时说话的两个 AI，按权重拆句子会变成抢话。
    try:
        res["route"] = route.classify(text, ctx, res)
    except Exception as e:  # noqa: BLE001
        print("[route] 跳过：", e)

    nxt = res.get("next_context")
    if isinstance(nxt, dict):
        nxt = dict(nxt)
        # 记下本轮的问句，下一轮用来识别「同一句追问」
        nxt["last_ask"] = _final_text(res)
        # 情绪历史留三条：连续三轮同一种情绪，说明不是一时难受，
        # 该换更稳的说法（比如不再逗他开心，先认下来）。
        if emo:
            nxt.update(emotion.hist_patch(emo, ctx, text))
        # 档案跟着会话走：下一轮问诊时 symp 会拿它补一句
        # 「您有糖尿病，这条更得当心」，不用老人再说一遍。
        if isinstance(ctx.get("hl"), dict) and ctx["hl"].get("items"):
            nxt["hl"] = ctx["hl"]
        # 人物档案跟着会话走（2026-12-04）。不带下去，下一轮就「忘了他说过谁」——
        # 那正是「我记着呢」变成假话的地方。
        if isinstance(ctx.get("kin"), dict) and ctx["kin"].get("items"):
            nxt["kin"] = ctx["kin"]
        # 记下「今天是哪天」与「刚刚说过话」（2026-12-05）。
        # 下一轮靠这两个字段判要不要复位；不写进 ctx，隔天复位就没有依据。
        #
        # day_roll 也要显式递下去。现在 `next_context` 恰好和 ctx 是同一份
        # （orchestrator 递回来的），roll 写的条子顺手就到了 nxt 上 ——
        # 但那是**碰巧**，不是约定。哪天编排层改成返回一个新 dict，
        # 这条就静默消失，而换天功能照样在跑，只是没人再看得见它跑过。
        # 凡是「靠共享对象顺带传下去」的东西，都要显式写一次（D-43 同族）。
        if isinstance(ctx.get("day_roll"), dict):
            nxt["day_roll"] = ctx["day_roll"]
        # 连续兜底计数（2026-12-09）：第四层（`kin.recall_last`）靠它判
        # 「连着两轮谁都没接住」。判据与 `guard.soft_fallback` 同一条：
        # kind=chat 且 priority≤10，就是这一轮没人接住。
        # 一旦有别的层接住（办事、问诊、防骗）就归零 —— 该断就断，
        # 不断的话「一旦兜底过，往后每轮都当接不上」，是另一种僵。
        _r0f = (res.get("replies") or [{}])[0]
        # 判据比 `soft_fallback` 宽一档（2026-12-09）：除了真兜底，
        # 通用承接（`guard_follow` / `guard_invite`）也算「没接住」——
        # 那些句子听起来在听（「嗯，还有呢」），其实一个字都没接上，
        # 连着两轮下来他一样会停口。只认这三种来源，
        # 办事、问诊、防骗任何一条真接住的都不进来。
        _src0 = str(_r0f.get("source") or "")
        _fb_now = ((str(_r0f.get("kind") or "") == "chat"
                    and int(_r0f.get("priority") or 0) <= 10)
                   or _src0 in ("guard_follow", "guard_invite"))
        nxt["fb_streak"] = (int(ctx.get("fb_streak") or 0) + 1) if _fb_now else 0
        daybreak.stamp(nxt, _now)
        kv.set(inp.session_id, nxt)
        # 病与人另存一份（2026-12-05 晚）。用 ctx 而不是 nxt ——
        # nxt 只在这两项**有内容**时才带上，ctx 才是这一轮真正在用的那份。
        try:
            kv.keep_long(inp.session_id, ctx)
        except Exception as e:  # noqa: BLE001
            print("[longmem] 写跳过：", e)

    # 分层命中计数（2026-12-05）。**放在 return 前最后一步**，
    # 因为上面还有几处会改写最终那句（healthlog_ack / kin_ack / elfsay），
    # 早记就把「谁最后接住的」记错了。
    # 整段包在 try 里：统计坏了不许影响老人这一句回答 —— 它是解释层，不是必经路径。
    try:
        stats.record(stats.layer_of(
            res,
            {"guard": _hit, "hospital": _hosp_hit, "symp": _symp_hit,
             "easter": _ep_hit, "chatplay": _cp_hit},
            guard.is_fallback))
    except Exception as e:  # noqa: BLE001
        print("[stats] 跳过：", e)

    return res


def _store_backend():
    try:
        import db
        return db.status()
    except Exception as e:
        return {"backend": "json", "error": str(e)[:80]}


@app.get("/api/v2/health")
def health():
    return {
        "status": "ok" if orchestrator is not None else "degraded",
        "algo": ALGO or None,
        "algo_error": ALGO_ERR,
        "sessions": kv.total(),
        "session_store": kv.backend(),
        # 配了 Redis 却显示 memory 时，这里写明原因（超时/鉴权失败/密码错）
        "session_store_error": kv.last_error(),
        # 社区数据写在哪：mysql=真的进了 RDS，json=退回本地文件。
        # 和 session_store 一样，这是接入 RDS 唯一可信的现场证据，别看控制台。
        "community_store": _store_backend(),
        # 语音识别：backend=sis 表示 SDK 在且 AK/SK 配齐；off 表示没开通。
        # 和 session_store / community_store 一样，这是现场证据，别看控制台。
        "asr": sis.status(),
        # 图片认字的现场证据。backend=ocr 表示 SDK 在且 AK/SK 配齐；
        # off 表示没配 —— 这时前端会明确说「图我认不出」，不假装看懂。
        "ocr": ocr.status(),
        "weather": weather.fetch().get("ok", False),
        # 防骗内容的现场证据：count=0 表示今天没取到官方内容，页面会退回本地八条。
        # stale=true 表示这次没抓到，展示的是上一次的成功结果（页面会写明日期）。
        "anti": anti_live.status(),
        "belief": belief.status(),
        # 常识库的现场证据：不是「页面上有」，是「后端装了多少条」。
        # 页面自己写死的数字会和代码走散，这个不会。
        "facts": {"n": factbook.count(),
                  "cats": [c[1] for c in factbook.CATS]},
        "time": _now_iso(),
    }


@app.get("/api/v2/stats")
def stats_api():
    """分层命中计数（2026-12-05）。**内部用，不在演示路径出现。**

    评委问「这些规则真的在接话吗」，原来只能指代码；现在能指一个数。
    不记原话，所以能给人看也不泄露老人说了什么。
    """
    return stats.get()


# ── 1.7.5 它记得我什么（2026-12-05）──────────────────────────────
# 老人自己的档案（ctx["hl"]）一直只进不出：记了 24 条，他一条都看不见，
# 也没有一处能删。这不合第五条红线的本意 —— 那条说的是
# **不给家里人看**（family.html 一个字段都不接），不是不给他自己看。
#
# 只认 session_id，页面上不出现「记住 / 删除」之外的任何操作：
# 不给导出、不给分享、不给同步。能删就够，能删才是他的东西。
#
# 家属页（family.html）靠六位码进来，手里没有老人的 session_id，
# 这两个接口它调不到 —— 这条边界写在代码里，不靠自觉。
_MEM_KIND = {
    "chronic": "身上的病",
    "drug": "在吃的药",
    "allergy": "过敏",
    "habit": "习惯",
    "live": "跟谁住",
}


class MemDropIn(BaseModel):
    session_id: str = "demo"
    k: str = ""
    v: str = ""


@app.get("/api/v2/me/memory")
def mem_get(session_id: str = "demo"):
    """他现在记着的那些事。每条带一个中文类别，老人不用猜「chronic」是什么。"""
    ctx = kv.get(session_id) or {}
    hl = ctx.get("hl") if isinstance(ctx.get("hl"), dict) else {}
    items = []
    for it in (hl.get("items") or []):
        if not isinstance(it, dict):
            continue
        k = str(it.get("k") or "")
        v = str(it.get("v") or "")
        if not v:
            continue
        items.append({"k": k, "v": v, "label": _MEM_KIND.get(k, "记着的事")})
    return {
        "ok": True,
        "n": len(items),
        "items": items,
        # 这句要给老人看，所以写「它怎么知道的」，不写「系统已存储」。
        "note": "这些都是您自己说过的，我没添一个字。哪条不对，点「删掉」。",
    }


@app.post("/api/v2/me/memory/drop")
def mem_drop(inp: MemDropIn):
    """删掉一条。**真删**，不是打个标记藏起来。

    为什么必须真删：老人来删的时候，往往是记错了（「我没糖尿病」）。
    留着一条看不见的错记录，下次分诊还会说「您有糖尿病」——
    那比不让他删更伤人。
    """
    sid = inp.session_id or "demo"
    ctx = kv.get(sid) or {}
    hl = ctx.get("hl") if isinstance(ctx.get("hl"), dict) else {}
    old = [it for it in (hl.get("items") or []) if isinstance(it, dict)]
    keep = [it for it in old
            if not (str(it.get("k")) == inp.k and str(it.get("v")) == inp.v)]
    dropped = len(old) - len(keep)
    if dropped:
        hl = dict(hl)
        hl["items"] = keep
        ctx = dict(ctx)
        if keep:
            ctx["hl"] = hl
        else:
            # 一条不剩就把整个 hl 摘掉：留一个空壳，下一轮
            # `if ctx.get("hl")` 判真，会白跑一遍。
            ctx.pop("hl", None)
        kv.set(sid, ctx)
    return {
        "ok": True,
        "dropped": dropped,
        "n": len(keep),
        "items": [{"k": str(i.get("k")), "v": str(i.get("v")),
                   "label": _MEM_KIND.get(str(i.get("k")), "记着的事")}
                  for i in keep],
        # 不哄人：删了就是真删，但他再说一次，它还会记下来。
        "note": "删了。您要是再说一次，它还会记下来 —— 它是照您的话记的。",
    }


# ── 1.8 常识手册（help.html 的数据源）──────────────────────────────
# 47 条知识全在 factbook.py 里，前端一条都不写死 —— 这和防骗那一条同一个道理：
# 知识只有一份，改一次全站生效；写在页面里，改了 A 页忘了 B 页，两处就吵架了。
@app.get("/api/v2/service/plan")
def service_plan(task: str = "pay_elec", app_name: str = ""):
    """办事步骤（给 browse.html 那一页读，也方便任何端自己渲染）。

    为什么要有这个接口：那一页原来把四步写死在 JS 里（「微信里搜网上国网」）。
    老人用支付宝交费，那四步一句都用不上 —— 用户原话「具体软件一换，
    如微信缴费换支付宝，直接全没用了」。
    现在步骤只存在 `service.py` 一处，页面问一句拿一句，换软件就换一份。

    参数 `app_name` 用拼音而非 `app`：`app` 在这个模块里已经被 FastAPI 实例占了，
    重名会把路由对象遮掉（同族：常量重名互相覆盖）。
    """
    import service as _svc
    return _svc.plan(task, app_name or None)


@app.get("/api/v2/lookup")
def lookup(q: str = "", who: str = "main"):
    """联网查一句 —— 给小包屋（elf.html）用（2026-12-11）。

    为什么单开一个接口、而不是让小包屋直接走 /api/v2/chat：
    小包屋里老人是跟小包单独说话，不走小智那条主链路（不进 guard、
    不写会话上下文）。为了让它能查一次新闻就把他塞进小智的会话，
    会把他跟小包的对话记到小智账上 ——「记得」的地方必须指得出存在哪儿
    （MEMORY 第 19 条），混着存等于哪天都说不清。

    判据不在前端也不在这里复制一份：都交给 `netinfo.want()`。
    这里只做一件事 —— 认得出就查，认不出就 `ok:false, why:"not_mine"`，
    前端据此退回本地那套小包话术（单一真源，MEMORY 第 20 条）。
    """
    try:
        r = netinfo.answer(q, who=("elf" if who == "elf" else "main"))
    except Exception as e:                     # noqa: BLE001
        return {"ok": False, "why": "error", "detail": type(e).__name__,
                "say": "", "items": [], "src": {}}
    if not r:
        return {"ok": False, "why": "not_mine", "say": "",
                "items": [], "src": {}}
    return {
        "ok": bool(r.get("ok")),
        "why": r.get("why") or "",
        "kind": r.get("kind") or "",
        "say": r.get("say") or "",
        "items": r.get("items") or [],
        "src": r.get("src") or {},
        "label": r.get("label") or "",
    }


@app.get("/api/v2/facts")
def facts():
    return {
        "ok": True,
        # 62 条常识 + 24 条带孩子。手册页把它们排在一起，前端只认 cats 这个数组。
        "n": factbook.count() + childcare.count(),
        "cats": factbook.all_items() + childcare.as_facts(),
        # 这一页底下的官方咨询电话，也由后端给，省得前端硬编码一串号码
        "hotlines": [
            {"n": "120", "what": "急救"},
            {"n": "110", "what": "有人动手、有人闯进门"},
            {"n": "12320", "what": "卫生健康咨询"},
            {"n": "12348", "what": "法律咨询、免费律师"},
            {"n": "12333", "what": "欠薪、工伤、社保"},
            {"n": "12350", "what": "工地安全举报"},
        ],
    }


# ── 1.7 防骗内容（每天从官方站取）──────────────────────────────
# 为什么不让前端写死：写死的八条永远在讲同一年的骗局，也没有原文可点。
# 这里返回的每一条都带官方原网址，点开是官网真文章。
# 取不到就 ok:false —— 页面据此退回本地八条并标明「本地整理」。
@app.get("/api/v2/anti")
def anti():
    return anti_live.get()


@app.get("/api/v2/read")
def read_official(u: str = ""):
    """把官方原文抓回来，按我们的大字号重排。白名单外的网址一律不抓。"""
    r = anti_live.read(u)
    if not r.get("ok"):
        raise HTTPException(404, r.get("why") or "这篇文章读不下来")
    return r


# ── 1.6 天气 ────────────────────────────────────────────────────
# 只在两个地方用得上：提醒页的天气块、小包到点发的那句提醒。
# 取不到就返回 ok:false —— 页面据此说「今天没法提前说，您出门看一眼」，
# 绝不填一个假温度。这条底线比「功能看起来完整」重要。
@app.get("/api/v2/weather")
def get_weather(lat: float | None = None, lon: float | None = None):
    d = weather.fetch(lat or weather.LAT, lon or weather.LON)
    if d.get("ok"):
        d["say"] = {
            "today": weather.line(d.get("today"), "今天"),
            "tomorrow": weather.line(d.get("tomorrow"), "明天"),
        }
    return d


# ── 1.5 语音识别（华为云 SIS 一句话识别）─────────────────────────
# 前端录 16k/16bit/单声道 PCM，加 WAV 头，base64 后 POST 过来。
#
# 方言就在这里：property 换成方言模型串就能识别，**只在北京四支持**
#   mandarin  chinese_16k_common     普通话（能带方言口音）
#   sichuan   sichuan_16k_common     四川话
#   cantonese cantonese_16k_common   粤语
#   shanghai  shanghai_16k_common    上海话
#
# 为什么方言识别只能走这条路（H5 那条走不通）：
#   浏览器只在 https 或 localhost 下给麦克风。现在是 http://YOUR_SERVER_HOST，
#   navigator.mediaDevices 是 undefined，网页根本录不到音，请求都发不出来。
#   上 https 要域名 + ICP 备案（20 天），来不及。所以方言识别必须由
#   鸿蒙 App 录音后上传 —— 原生应用有麦克风权限，不受这条限制。
#
# 失败一律给老人一句人话，不把 SIS 的错误码抛到界面上。
class AsrIn(BaseModel):
    audio: str = ""               # base64 的 wav（16k / 16bit / 单声道）
    fmt: str = "wav"
    # auto：先按普通话认，认不出或者只认出两三个字，再依次试四川话、粤语、上海话。
    #       老人不需要在任何地方选语言 —— 这是 2026-11-22 定下来的默认值。
    # 也可以指定 mandarin / sichuan / cantonese / shanghai，只跑那一个模型。
    dialect: str = "auto"


@app.post("/api/v2/asr")
def asr(inp: AsrIn):
    audio = (inp.audio or "").strip()
    if not audio:
        raise HTTPException(400, "没收到声音，您再说一遍")
    if not sis.available():
        raise HTTPException(
            501,
            # 2026-12-12 改：原来写「方言也能认」，这是**做不到的承诺**。
            # 能认的只有普通话（带口音）和四川话/粤语/上海话三种模型，
            # 河南话、山东话这些只有普通话模型，靠口音硬听。
            # 说成「方言都能认」，老人一句土话没听清，就再也不信这个功能了。
            "语音识别还没开通（缺华为云 AK/SK）。您先用键盘打字，一样能办事。",
        )

    want = (inp.dialect or "auto").strip().lower()
    if want != "auto":
        text, err = sis.recognize(audio, inp.fmt, want)
        if text:
            return {"ok": True, "text": text, "dialect": want}
        raise HTTPException(502, "没听清：" + (err or "识别失败"))

    # ── auto：老人不该先做一道「你说什么话」的题 ─────────────────────
    # 第一枪永远打普通话：带口音的普通话占绝大多数，一次就命中，1 秒半出字。
    # 只认出两三个字（普通话模型听四川话常吐"的的的"）就再并行试剩下三种，
    # 谁给出的字多就用谁。并行是为了不让老人等四倍时间。
    text, err = sis.recognize(audio, inp.fmt, "mandarin")
    if text and len(text) >= 4:
        return {"ok": True, "text": text, "dialect": "mandarin"}

    best = text or ""
    best_d = "mandarin" if text else ""
    last_err = "" if text else err

    others = ["sichuan", "cantonese", "shanghai"]
    try:
        from concurrent.futures import ThreadPoolExecutor

        def _one(d):
            return d, sis.recognize(audio, inp.fmt, d)

        with ThreadPoolExecutor(max_workers=3) as ex:
            for d, (t2, e2) in ex.map(_one, others):
                if t2 and len(t2) > len(best):
                    best, best_d = t2, d
                if not t2 and e2:
                    last_err = e2
    except Exception as e:  # noqa: BLE001
        last_err = "%s: %s" % (type(e).__name__, e)

    if best:
        return {"ok": True, "text": best, "dialect": best_d}
    raise HTTPException(502, "没听清：" + (last_err or "识别失败"))


# ── 1.6 图片认字（华为云 OCR 通用文字识别）──────────────────────
# 2026-11-24 用户实测点名：「老人经常是直接给截图，无法识别会导致很多隐患」。
# 之前这里是「照片我收着了」—— 一张写着「您的银行卡被冻结」的截图，
# 和一张风景照得到同一句回答，等于这个产品在最该看的时候闭上了眼。
#
# 只做「认字」，不做「看图说话」：
#   认出来的字原样交给对话引擎，由 guard / factbook / 育儿层按既有规则回答。
#   为什么不直接让模型看图：MaaS 那个模型是纯文本的（deepseek 系列不吃图片），
#   而多模态模型会顺着图编内容 —— 对着化验单瞎解释一句，比不解释更危险。
class OcrIn(BaseModel):
    image: str = ""      # 可以带 data:image/...;base64, 前缀，也可以只给裸 base64
    # 2026-12-01 从 True 改成 False。前端从来没传过这个字段，
    # 所以它恒等于 True —— 等于全站一直在跑「快速模式」，
    # 一整屏截图只认出两个字（用户真机实测：「中春」）。
    # 要「快」可以显式传 true，但默认必须是认得出的那一档。
    quick: bool = False


@app.get("/api/v2/tts")
def tts(t: str = "", s: str = "0"):
    """念一句话（2026-12-01 加）。

    为什么需要服务端念：用户手机上的浏览器 `window.speechSynthesis` 是 undefined，
    前端只能弹「这个浏览器不能朗读，您换手机自带的浏览器试试」——
    可他已经用的就是手机浏览器。老人不会为了听一句话去挑浏览器，
    所以把「念得出」这件事从浏览器手里拿回来。

    前端策略是**先试自带的、不行再要这里的**：自带合成零延迟、不花流量，
    服务端合成慢半拍但什么浏览器都能放。

    为什么用 GET：前端直接把它当 <audio src> 用，不必先 fetch 成 blob 再播放；
    同一句话还能被浏览器缓存一天（Cache-Control 在下面），重复播报不再走网络。
    """
    text = (t or "").strip()
    if not text:
        raise HTTPException(400, "没给要念的字")
    # 老人一句话很少超过 100 字。截断是防有人拿它当免费 TTS 刷我们的流量。
    text = text[:200]
    # 快慢（2026-12-04 晚加）：华为云认 -500~500 的整数，0 是标准。
    # 前端只发三个值：慢 -200 / 正好 0 / 快 150，这里再夹一次 ——
    # 不夹的话有人拿 ?s=99999 就能让我们把一句话拖成十秒，白烧流量。
    #
    # 2026-12-10：`s` 的参数类型从 int 改成 str。原来写 int，FastAPI 在进函数前
    # 就把 `?s=abc`、`?s=` 判成 422，下面这段 try 永远接不到脏值 —— 防御写了，
    # 但一步都走不到。后果是前端参数只要脏一次，老人就一个字都听不到，
    # 而报错还是英文的 422。宁可把脏值当标准速度念出来。
    try:
        speed = max(-500, min(500, int(s or 0)))
    except (TypeError, ValueError):
        speed = 0
    audio, err = sis.synth(text, speed=speed)
    if not audio:
        # 501 还是「能力没开通」的语义：前端据此告诉老人「这台手机念不了，
        # 您慢慢看字」，而不是让他一遍遍点喇叭。
        raise HTTPException(501, err or "语音合成不可用")
    return Response(content=audio, media_type="audio/mpeg",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.post("/api/v2/ocr")
def ocr_read(inp: OcrIn):
    img = (inp.image or "").strip()
    if not img:
        raise HTTPException(400, "没收到图片")
    # 前端压到宽 1200 / jpeg 0.72，一般 80-200KB；再大就是原图直传，
    # 华为云单张上限是 10MB，超过直接拒，不让它白等 20 秒。
    if len(img) > 13 * 1024 * 1024:
        raise HTTPException(413, "这张图太大了，换一张小点的")
    if not ocr.available():
        st = ocr.status()
        why = "识别服务没配好"
        if not st["sdk"]:
            why = "识别服务没装（缺 huaweicloudsdkocr）"
        elif not (st["ak"] and st["sk"]):
            why = "识别服务没配密钥（缺 OCR_AK/SK 或 SIS_AK/SK）"
        elif not st.get("project_id"):
            # 2026-11-25 补：只配 AK/SK 不够。SDK 会先去 IAM 查 project id，
            # 在 ECS 内网这一步可能被拦，表现就是「发了图认不出来」。
            why = "识别服务没配 project_id（.env 里缺 SIS_PROJECT_ID）"
        # 501 而不是 502：这不是「调失败了」，是「这个能力还没开通」。
        # 前端据此给一句有出路的话，而不是「稍后再试」。
        raise HTTPException(501, why)
    text, err = ocr.read(img, quick=bool(inp.quick))
    if not text:
        if "没认出" in (err or ""):
            raise HTTPException(422, "图里没认出字。您说一句这是什么，我照着答。")
        raise HTTPException(502, "图认不出来：" + (err or "识别失败"))
    # lines：前端要按行显示给自己核对的，不能把一大坨字糊成一段
    return {"ok": True, "text": text, "lines": text.split("\n")}


# ── 2. 社区 ─────────────────────────────────────────────────────
class PostIn(BaseModel):
    text: str = ""
    kind: str = "chat"
    nickname: str = "我"
    region: str = "community"
    # 2026-12-10：发帖支持图片（data URL）、标签、圈子。
    # 图不落文件盘，直接随帖子存进数据库 —— 老人一次发两三张，
    # 不需要为一个「传图」再养一个 OBS 桶和白名单。
    images: list[str] = []
    # 2026-12-12：列表用的小图（240px，约 8KB）。
    # 图本体一条 20 张、一屏 10 条就是几十 MB，列表不能带；
    # 但不带就等于社区里看不见图，老人以为没发上去 —— 所以单独压一张小的。
    thumb: str = ""
    tags: str = ""
    circle: str = ""


class ReplyIn(BaseModel):
    text: str = ""
    nickname: str = "我"


class UpIn(BaseModel):
    viewer: str = "我"


class SolvedIn(BaseModel):
    """标「解决了」时带哪张凭据。

    2026-12-13 改：认 `owner`（发帖时后端发的那串），**不再认昵称**。
    原来只带 `by`，而前端传的 `by` 就是这条帖子的昵称 —— 拿对方的名字
    证明自己是对方，于是别人的求助也能被这台手机标成「解决了」（用户抓到的 bug）。
    `by` 留着只为接口不破坏兼容，后端不再拿它判权限。
    """
    by: str = ""
    owner: str = ""


class FlagIn(BaseModel):
    reason: str = ""
    note: str = ""


class FeedbackIn(BaseModel):
    text: str = ""
    contact: str = ""


class NotifyIn(BaseModel):
    """给家属留一条。前端在收到 actions 里的 notify_family 时自动调，
    不需要老人做任何操作 —— 他已经在那个情境里了，不能再让他点东西。"""
    kind: str = ""
    reason: str = ""
    snippet: str = ""
    code: str = ""


class ComplaintIn(BaseModel):
    kind: str = ""
    text: str = ""
    contact: str = ""
    code: str = ""


@app.get("/api/v2/feed")
def feed(level: str = "community"):
    return store.feed(level)


@app.get("/api/v2/posts/{pid}")
def post(pid: int, viewer: str = "", t: str = ""):
    # t 是发帖时后端发的那张凭据（2026-12-13）。带上它，返回体里 mine 才是 true。
    # 不带 —— 或者带的是别人的 —— mine 一律 false，前端不画删除按钮。
    p = store.get_post(pid, viewer, t)
    if not p:
        raise HTTPException(404, "这条帖子不在了")
    return p


@app.post("/api/v2/posts")
def new_post(inp: PostIn):
    # 审核在入库之前当场做完（2026-12-10 用户定的方式：脏话不让过）。通过的直接进社区，
    # 不再排人工队列。
    # 分两层：
    #   规则层 —— 词表 + 标点模式，实测 42 项全对、0.0 秒，这是必过的那道闸；
    #   模型层 —— 补「没有脏字但在骂人」的，只在 MODERATION_AI=1 时开。
    # 模型层为什么默认关：实测「妈的，这楼吵死了」同一提问三次全判「没有骂人」，
    # 最该拦的那类它放过；却把每条正常帖拖慢 1.7～3 秒。
    # 想开就设环境变量 MODERATION_AI=1 —— 别在这行写死，写死就等于开关是摆设，
    # tools/eval_moderation.py 有一条源码断言专门守这个。
    ok, why = moderation.review(inp.text or "")
    if not ok:
        raise HTTPException(400, why)
    # 只收 data:image/ 开头的图，别的字符串一律丢掉 —— 不能让任意串进库再回显出来。
    # 20 张是前端定的上限（用户要求）；总长再卡一道，防止 20 张原图把请求撑到几十 MB。
    # 前端已压到单张 80–200KB，这条是兜底，正常路径碰不到。
    pics = [x for x in (inp.images or []) if isinstance(x, str)
            and x.startswith("data:image/")][:20]
    if sum(len(x) for x in pics) > 8_000_000:
        raise HTTPException(413, "图太多了，先挑几张最要紧的，剩下的下次再发")
    th = inp.thumb or ""
    if not (isinstance(th, str) and th.startswith("data:image/")):
        th = ""
    p, msg = store.add_post(inp.text, inp.kind, inp.nickname, inp.region,
                            images=pics, thumb=th, tags=inp.tags, circle=inp.circle)
    if not p:
        # 400 而不是 403：这是「内容不合规，改一句就能发」，不是权限问题
        raise HTTPException(400, msg)
    return p


@app.get("/api/v2/review/pending")
def review_pending():
    """运营看这里：哪些帖子还在排队等二次审核。

    路径故意不写成 /api/v2/posts/pending —— 那会跟 GET /api/v2/posts/{pid}
    抢同一条路由，pending 被当成 id 解析成 422。
    """
    return {"items": store.pending_posts()}


class MyPostsIn(BaseModel):
    """「我的帖子」按本机记下的 id 反查（2026-12-10）。

    为什么不做「按作者查」：老人端没有登录，帖子上的昵称是他随口说的称呼，
    同名的人多了去了。用本机存的那串 id 反查，是唯一不会认错人的办法，
    也不用让老人为此填一次手机号。
    id 上限 50：这是本机列表的上限，超了说明客户端状态脏了，直接截断。
    """
    ids: list[int] = []
    # id → 凭据（2026-12-13）。带上它，只有真的是这台手机发的帖子才会被返回。
    # 不带的调用方（老版本页面）退化成「只按 id」，所以前端必须跟着改。
    owners: dict = {}


@app.post("/api/v2/me/posts")
def me_posts(inp: MyPostsIn):
    return {"posts": store.posts_by_ids(inp.ids[:50], inp.owners or None)}



@app.post("/api/v2/review/{pid}/approve")
def review_approve(pid: int):
    if not store.approve(pid):
        raise HTTPException(404, "这条帖子不在了")
    return {"id": pid, "review_status": "ok"}


@app.post("/api/v2/posts/{pid}/up")
def post_up(pid: int, inp: UpIn):
    r = store.up(pid, inp.viewer)
    if r is None:
        raise HTTPException(404, "这条帖子不在了")
    return r


@app.post("/api/v2/posts/{pid}/reply")
def post_reply(pid: int, inp: ReplyIn):
    r, msg = store.reply(pid, inp.text, inp.nickname)
    if r is None:
        raise HTTPException(400, msg)
    return r


@app.post("/api/v2/posts/{pid}/replies/{rid}/up")
def post_reply_up(pid: int, rid: int, inp: UpIn):
    """给一条回应点赞（2026-12-15）。同一个人同一条只算一次。"""
    r = store.up_reply(pid, rid, inp.viewer)
    if r is None:
        raise HTTPException(404, "这条回应不在了")
    return r


@app.post("/api/v2/posts/{pid}/flag")
def post_flag(pid: int, inp: FlagIn):
    r = store.flag(pid, inp.reason, inp.note)
    if r is None:
        raise HTTPException(404, "这条帖子不在了")
    return r


@app.delete("/api/v2/posts/{pid}")
def post_delete(pid: int, by: str = "", owner: str = ""):
    """删自己的帖子（软删）。

    2026-12-13：只认 `owner`（发帖时后端发的那张凭据）。
    原来只收 `by`，而前端传的 `by` 就是**这条帖子的昵称** ——
    等于拿对方的名字证明自己是对方，谁的帖子都能删（用户截图抓到的）。
    现在：没带凭据 / 凭据对不上 / 老帖根本没有凭据 → 403。
    不是 404，因为帖子确实在，只是不归这台手机管。
    """
    r = store.del_post(pid, by, owner)
    if r is None:
        raise HTTPException(403, "这条不是您发的，删不了。")
    return r


@app.post("/api/v2/posts/{pid}/solved")
def post_solved(pid: int, inp: SolvedIn):
    """求助帖标「已经解决了」（2026-12-13）。

    用户原话：「求助贴需要可手动结束，不然已解决的帖子就占资源了」。
    标完就从「求助」那一段退出去，但仍留在「最新」里带一个「已解决」标 ——
    事办完了不等于这条不该被看见，邻居可能还想看看是怎么解决的。
    不是自己的 / 不是求助帖 → 403；403 而不是 404，因为帖子确实在，
    只是不归他管（和删帖同一个口径）。
    """
    r = store.solve(pid, inp.by, inp.owner)
    if r is None:
        raise HTTPException(403, "这条不是您发的求助，标不了。")
    return r


# 2026-11-24 删掉 GET /api/v2/notice。
# 它读 store.load()["notice"]，但**全项目没有任何一处写这个键** ——
# 永远返回空字符串，一个页面也没调。留着只会在答辩时被问「这是干什么的」
# 而答不上来。要放社区公告，走 posts 的 kind 就够，不必另开一条死路。

@app.post("/api/v2/feedback")
def feedback(inp: FeedbackIn):
    r, msg = store.add_feedback(inp.text, inp.contact)
    if r is None:
        raise HTTPException(400, msg)
    return r


@app.get("/api/v2/feedback")
def feedback_list():
    return {"items": store.list_feedback()}


# ── 转述与投诉（2026-11-24）─────────────────────────────────────
# 用户第②条：不主动给子女打电话，只发通知，绝不强制打扰。
# 所以这里没有任何「推送 / 短信 / 外呼」的代码，只有一条落库的记录 ——
# 家属自己打开 family.html 看。宁可慢一点，也不替老人把门敲开。
@app.post("/api/v2/notify")
def notify(inp: NotifyIn):
    r, msg = store.add_notify(inp.kind, inp.reason, inp.snippet, inp.code)
    if r is None:
        raise HTTPException(400, msg or "没记上")
    return r


@app.get("/api/v2/notify")
def notify_list(code: str = ""):
    """家属那页用。没码就空 —— 不认人只认码，翻不到别人家的事。"""
    return {"items": store.list_notify(code), "code": code}


@app.post("/api/v2/complaint")
def complaint(inp: ComplaintIn):
    """老人的投诉。可以不写文字，只选一个「哪儿不痛快」—— 说不出来也该有个出口。"""
    r, msg = store.add_complaint(inp.kind, inp.text, inp.contact, inp.code)
    if r is None:
        raise HTTPException(400, msg)
    return r


# ── 运营后台的口令 ──────────────────────────────────────────────
def _ops_token():
    """读 OPS_TOKEN。先看进程环境（systemd 注进来的），再自己翻 .env。

    为什么要自己翻：db.py 的 _ensure_env 只认 RDS_*，kv.py 只认 REDIS_*，
    sis.py 只认 SIS_*。谁都没把 OPS_TOKEN 捞进来，.env 里写一行等于白写 ——
    这个坑 11-21 在 SIS_AK 上踩过一次，不重犯。
    """
    v = (os.environ.get("OPS_TOKEN") or "").strip()
    if v:
        return v
    for p in (os.path.join(HERE, ".env"), os.path.join(BASE, ".env")):
        if not os.path.isfile(p):
            continue
        try:
            with io.open(p, "r", encoding="utf-8", errors="ignore") as h:
                for line in h:
                    line = line.strip()
                    if line.startswith("OPS_TOKEN="):
                        v = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if v:
                            os.environ["OPS_TOKEN"] = v
                            return v
        except OSError:
            continue
    return ""


def _ops_guard(token):
    """口令不对就挡住。用 compare_digest 是为了不让响应时间泄露口令长度。"""
    want = _ops_token()
    if not want:
        raise HTTPException(503, "运营后台没开：服务器 .env 加一行 OPS_TOKEN=您定的口令")
    if not hmac.compare_digest((token or "").strip(), want):
        raise HTTPException(403, "口令不对")


@app.get("/api/v2/complaint")
def complaint_list(token: str = Header(default="", alias="X-Ops-Token")):
    """给运营看的，**要口令**。

    为什么不像反馈列表那样敞开：投诉里有人会留真实电话、会写家里的事，
    随手一个 GET 就能全捞走，那等于把老人的委屈存成公开数据。
    口令只从环境变量 OPS_TOKEN 读，没有默认值 —— 没配就是没开，
    绝不预置一个 admin/123456 在那儿等人猜。

    口令走请求头不走 URL：URL 会原样落进 nginx 的 access.log，
    日志一被人看到，口令就等于写在纸上贴门口了。
    """
    _ops_guard(token)
    return {"items": store.list_complaint() or []}


@app.post("/api/v2/complaint/{cid}/done")
def complaint_done(cid: int, token: str = Header(default="", alias="X-Ops-Token")):
    """运营点一下「回过访了」。只打标记，不删原话。"""
    _ops_guard(token)
    ok = store.mark_complaint(cid)
    return {"ok": bool(ok), "id": cid}


if __name__ == "__main__":
    import uvicorn
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8011
    # host 默认 127.0.0.1：只让本机 nginx 反代，不直接对外暴露这个端口
    uvicorn.run(app, host="127.0.0.1", port=port, workers=1)
