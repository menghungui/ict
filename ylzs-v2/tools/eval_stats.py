#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""分层命中计数的断言（2026-12-05）

测什么
------
`v2api/stats.py` 里的两件事，都是纯函数，不用起 fastapi：

1. `layer_of()` —— 这一轮最后是谁接住的。喂八种假结果进去，
   证明「层名没判错、多命中时按链路顺序取第一个」。
2. `record()` / `get()` —— 计数与百分比算得对不对、reset 能不能清零。

为什么单开一个脚本
------------------
放进 `eval_v2.py` 会把它的「基线 vs v2」两臂对照搅乱 ——
那两臂跑的是真人句子，这里跑的是构造出来的结果字典，两回事。

用法：
    python tools/eval_stats.py
"""

import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import stats  # noqa: E402

ROWS = []


def ok(cond, what, detail=""):
    ROWS.append({"ok": bool(cond), "what": what, "detail": detail})


def reply(kind="chat", priority=60, source=""):
    return {"replies": [{"kind": kind, "priority": priority,
                         "source": source, "text": "x"}]}


def fb(r):
    """和 guard.is_fallback 同一条判据：kind=chat 且 priority<=10。
    这里不 import guard，是为了让这个脚本不依赖算法包 ——
    它要证明的是 statdr 的判据，不该连坐 guard 的改动。"""
    return str(r.get("kind") or "") == "chat" and int(r.get("priority") or 0) <= 10


def main():
    L = stats.layer_of

    # ── 一、层名判得对吗 ───────────────────────────────────────────
    for name in ("guard", "hospital", "symp", "easter", "chatplay"):
        got = L(reply(), {name: "某条规则"}, fb)
        ok(got == name, "%s 命中时归 %s" % (name, name), "实际 %s" % got)

    # 多命中：按链路顺序取第一个。这是「谁更靠前谁优先」的落地，
    # 取错了会让统计把急症算成闲聊。
    got = L(reply(), {"guard": "x", "symp": "y"}, fb)
    ok(got == "guard", "guard 与 symp 同时命中 → 记 guard", "实际 %s" % got)
    got = L(reply(), {"hospital": "x", "chatplay": "y"}, fb)
    ok(got == "hospital", "hospital 与 chatplay 同时命中 → 记 hospital", "实际 %s" % got)

    # ── 二、记忆确认单算一层 ─────────────────────────────────────
    ok(L(reply(source="healthlog_ack"), {}, fb) == "memory",
       "healthlog_ack 归 memory")
    ok(L(reply(source="kin_ack"), {}, fb) == "memory",
       "kin_ack 归 memory")

    # ── 三、兜底与正题 ───────────────────────────────────────────
    ok(L(reply(priority=10), {}, fb) == "fallback",
       "kind=chat 且 priority=10 → 兜底")
    ok(L(reply(priority=60), {}, fb) == "model",
       "kind=chat 且 priority=60 → 主线")
    ok(L({"replies": []}, {}, fb) == "model",
       "空 replies 不许抛异常（按主线算）")

    # ── 四、计数与百分比 ─────────────────────────────────────────
    stats.reset()
    stats.record("guard")
    stats.record("guard")
    stats.record("fallback")
    g = stats.get()
    ok(g["total"] == 3, "记三次总数是 3", "实际 %s" % g["total"])
    by = {r["layer"]: r["n"] for r in g["by_layer"]}
    ok(by.get("guard") == 2 and by.get("fallback") == 1,
       "guard 2 次、fallback 1 次", str(by))
    ok(abs(g["fallback_rate"] - 33.3) < 0.05,
       "兜底率 1/3 = 33.3%", "实际 %s" % g["fallback_rate"])
    # 排序：多的排前面，人一眼先看见最多的那层
    ok(g["by_layer"][0]["layer"] == "guard", "按次数从多到少排")
    # 中文名必须有，否则接口返回一串英文键，材料里还得翻译一次
    ok(all(r["name"] for r in g["by_layer"]), "每一层都带中文名")

    stats.reset()
    ok(stats.get()["total"] == 0, "reset 之后归零")

    # ── 输出 ────────────────────────────────────────────────────
    bad = [r for r in ROWS if not r["ok"]]
    for r in ROWS:
        print(("  OK  " if r["ok"] else "  FAIL") + "  " + r["what"]
              + (("  ← " + r["detail"]) if (r["detail"] and not r["ok"]) else ""))
    print("\n共 %d 项，没通过 %d 项" % (len(ROWS), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
