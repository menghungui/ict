# -*- coding: utf-8 -*-
"""离线跑一轮完整对话链路（工具共用，2026-12-02）。

## 为什么要有这个文件

同一个错我犯了两次：

1. `probe_paraphrase.py` 第一版只跑「主线 + guard」，把「我腰不太舒服」
   「我会不会是大病」误判成兜底 —— 其实下半条链路（医院指路、症状追问）
   本来就接住了。30 条里有一多半是假阳性。
2. `collect_fallback.py` 第一版同样漏了症状层，跑出 6 条「落兜底」，
   其中 3 条 `symp.apply` 单独一跑就接得住。

根因不是手滑，是**两处各写一份链路，改一处忘另一处**。
所以把它抽到这里，工具统一调用。

## 同步要求（改这里必须同时改 main.py）

本文件的顺序必须与 `v2api/main.py` 里 chat 端点的 160–246 行一致：

    healthlog.absorb → kin.absorb → orchestrator.handle_turn → guard.apply
    → hospital.apply → symp.apply → easter.apply → chatplay.apply
    → guard.soft_fallback → elfsay.attach → 写 next_context.last_ask

最后那句 `last_ask` 不能漏：它是「老人说没听清时重说上一句」的唯一数据来源。
漏了不会报错，只会让那条逻辑永远走不到 —— 静默失效。

**emotion / route 不在这里跑** —— 它们是旁路，只产出标签，
不影响任何一句回复。工具测的是「说了什么」，不是「打了什么标签」。

## 不做什么

不碰 kv（会话存储）、不碰 HTTP、不写任何文件。只跑链路、返回 dict。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ALGO = os.environ.get("YLZS_ALGO") or r"D:/ylzs/backend/algo"

for p in (os.path.join(ROOT, "v2api"), ALGO):
    if p not in sys.path:
        sys.path.insert(0, p)

import guard          # noqa: E402
import service        # noqa: E402  陪您办：多轮办事会话（2026-12-11）
import orchestrator   # noqa: E402
import hospital       # noqa: E402
import symp           # noqa: E402
import easter         # noqa: E402
import chatplay       # noqa: E402
import netinfo        # noqa: E402  联网查：今日要闻 / 民生政策
import elfsay         # noqa: E402
import emotion        # noqa: E402
import healthlog      # noqa: E402
import kin            # noqa: E402


def run(text, ctx=None):
    """跑一轮完整链路，返回 res。ctx 不传就造一个新的空会话。"""
    ctx = dict(ctx or {})
    ctx.setdefault("turn_index", 0)

    new_facts = []
    try:
        new_facts = healthlog.absorb(text, ctx)
    except Exception:                          # noqa: BLE001
        new_facts = []

    new_kin = []
    try:
        new_kin = kin.absorb(text, ctx)
    except Exception:                          # noqa: BLE001
        new_kin = []

    res = orchestrator.handle_turn(text, ctx)

    # 陪您办会话：位置、让路原则与 main.py 完全一致（MEMORY 第 21 条 ——
    # 离线评测跑的就是这份，漏一段这边就永远判不出「办事进行中」）。
    _svc_r, _svc_st = service.turn(text, ctx)
    if _svc_r:
        res = service.to_res(res, _svc_r, _svc_st)
        hit = "service"
    else:
        res, hit = guard.apply(text, res, str(ctx.get("last_ask") or ""))

    _hosp = None
    if not hit:
        res, _hosp = hospital.apply(text, res, ctx)

    _symp = None
    if not _hosp and (not hit or str(hit) in ("sleep", "body_ache")):
        res, _symp = symp.apply(text, res, ctx)

    # 联网查（2026-12-11）。位置与 main.py 必须一致：guard/hosp/symp 之后、
    # easter/chatplay 之前。_chain 已经漏过五段（见 MEMORY 第 21 条），
    # 漏了不报错，只让「联网那一路」在评测里永远走不到。
    _net = None
    if not hit and not _symp and not _hosp:
        try:
            _net = netinfo.answer(text)
        except Exception:                      # noqa: BLE001
            _net = None
        if _net and _net.get("say"):
            _say_n = _net["say"]
            res["replies"] = [{
                "speaker": "main", "text": _say_n,
                "speak_text": _say_n.replace("\n", " "),
                "kind": "net", "priority": 60, "options": [],
                "need_confirm": False, "final_text": _say_n,
                "source": "netinfo_" + str(_net.get("kind") or ""),
            }]
            res["net"] = {
                "kind": _net.get("kind"),
                "ok": bool(_net.get("ok")),
                "items": _net.get("items") or [],
                "src": _net.get("src") or {},
                "why": _net.get("why") or "",
            }

    _ep = None
    if not hit and not _symp and not _hosp and not _net:
        res, _ep = easter.apply(text, res, ctx)

    if not hit and not _symp and not _hosp and not _ep and not _net:
        res, _cp = chatplay.apply(text, res, ctx)

    try:
        guard.soft_fallback(res, text, str(ctx.get("last_ask") or ""))
    except Exception:                          # noqa: BLE001
        pass

    # 老人只是在告知病史（「我有糖尿病」）时，把兜底换成「记下了」。
    # 这一段 main.py 里在 soft_fallback 之后、elfsay 之前，位置不能挪：
    # 挪到 soft_fallback 之前，兜底那句还没换掉，判据永远不成立。
    if new_facts and not hit and not _symp and not _hosp:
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

    # 「人」的事（2026-12-04）：与 main.py 同一位置、同一判据。
    # 注意 `_chain` 里这个变量叫 `hit` 不叫 `_hit` —— 上一版照抄 main.py 的
    # 写法改了这里，结果 `hit == "happy"` 这句根本没进来（替换没命中，不报错）。
    if (not hit or str(hit) == "happy") and not _symp and not _hosp:
        r0 = (res.get("replies") or [{}])[0]
        _is_fb = (str(r0.get("kind") or "") == "chat"
                  and int(r0.get("priority") or 0) <= 10)
        # 有新的「人」的事实、而 guard 一条都没命中时也接管：
        # 「我孙子考上大学了，全家就我一个最高兴」这类会落进 soft 回复
        # 「那太好了。您多说说，我听着呢」—— 又是句尾关门，而且没接住他说的那个人。
        _happy = bool(new_kin) and (hit is None or str(hit) == "happy")
        if (_is_fb or _happy) and str(r0.get("source") or "") != "healthlog_ack":
            _tn = int(ctx.get("turn_n") or 0)
            _say = kin.ack(new_kin, _tn, text) if new_kin else ""
            if not _say:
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

    # 第四层（2026-12-09，与 main.py 同一段）：连着两轮弱承接，
    # 主动提一句他刚说过的事。判据看这一轮有没有真内容，不看 `hit` ——
    # 因为这一轮往往正是被 `guard_follow` 的「嗯，还有呢」接走的。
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

    res = elfsay.attach(text, res, ctx, new_facts, new_kin)

    # 办事会话里小包说什么由 service 定（同 main.py，一句都不能少）。
    if _svc_r:
        _keep = (_svc_r.get("elf_say") or "")
        if _keep:
            res["elf_say"] = _keep
        else:
            res.pop("elf_say", None)

    # 情绪这一段（2026-12-09 补上，main.py 第 344 行同一份）。
    #
    # 为什么原来没有、现在必须有：`emotion.analyze` 除了打标签，还负责
    # **写 `neg_streak`（连续负向轮数）**。这一段不在，工具里这个键永远是 None，
    # 「连着两轮低落就不再抛新话题」在评测里一次都不会生效 ——
    # 断言怎么写都是绿的，线上却会问个不停。这正是 `_chain` 漏段的老毛病
    # （第三次了）：漏了不报错，只让逻辑走不到。
    #
    # 只做两件事：算一次、把历史写回。禁语校验这里不做（它只打印，不影响断言）。
    emo = None
    try:
        emo = emotion.analyze(text, ctx)
        res["emotion"] = emo
    except Exception as e:                     # noqa: BLE001
        print("[chain] emotion 跳过：", e)

    # 记下本轮我们说的话 —— 下一轮老人说「没听清」时要重说这一句。
    # `main.py` 第 286 行有这句，`_chain` 原来漏了，后果很具体：
    # 工具里跑「你说啥」永远取不到上一句，只能走「二选一」那一版，
    # 看起来像「缩短重说」根本没实现。**又是同一类毛病**（前两次是漏症状层）。
    _nxt = res.get("next_context")
    if isinstance(_nxt, dict):
        _nxt = dict(_nxt)
        _nxt["last_ask"] = say(res)
        # 情绪历史与连续低落计数（与 main.py 第 378 行同一句）。
        if emo:
            _nxt.update(emotion.hist_patch(emo, ctx, text))
        if isinstance(ctx.get("kin"), dict) and ctx["kin"].get("items"):
            _nxt["kin"] = ctx["kin"]
        # 连续兜底计数（与 main.py 第 400 行同一句）：第四层靠它。
        _r0f = (res.get("replies") or [{}])[0]
        _src0 = str(_r0f.get("source") or "")
        _fb_now = ((str(_r0f.get("kind") or "") == "chat"
                    and int(_r0f.get("priority") or 0) <= 10)
                   or _src0 in ("guard_follow", "guard_invite"))
        _nxt["fb_streak"] = (int(ctx.get("fb_streak") or 0) + 1) if _fb_now else 0
        res["next_context"] = _nxt

    return res


def say(res):
    """这一轮的最终回复文本（不含小包那句）。"""
    r0 = (res.get("replies") or [{}])[0]
    return str(r0.get("final_text") or r0.get("text") or "")


def kind(res):
    r0 = (res.get("replies") or [{}])[0]
    return str(r0.get("kind") or "-"), str(r0.get("source") or "-")
