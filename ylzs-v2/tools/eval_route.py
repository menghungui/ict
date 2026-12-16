#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""统一路由层评测（2026-12-02）。

## 测什么

`route.classify()` 把一句话判成「求助 / 倾诉 / 闲聊 / 危机」四档之一，
并给出主导角色。这一层**不生成话术**，所以测的是**判得对不对**，
不是「说得好不好听」。

四组：
  ① 需求分层 —— 四档各给正例
  ② 不许判错的边界 —— 最容易混的几对（身体不适 vs 情绪、办事 vs 倾诉）
  ③ 四参数本身 —— 程度词必须取自**原句**，语气类型要分得开
  ④ 权重表 —— 和 = 100，主导方权重最高（结构自洽）

## 一条设计上的自证

③ 里有一条专门守「程度词从原句取」：
`core()` 会把「很」「有点儿」削掉，如果 `parse()` 图省事从副本取程度词，
拿到的永远是空列表 —— 而**空列表不会报错，只会让强度永远是 0**。
这种「静默失效」比崩溃更难发现，所以必须有断言钉住。

用法
    PYTHONPATH=tools/_fakestack python tools/eval_route.py
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ALGO = os.environ.get("YLZS_ALGO") or r"D:/ylzs/backend/algo"

sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, ALGO)

import intent         # noqa: E402
import route          # noqa: E402

PASS = 0
FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print("  ✗ %s" % msg)


def main():
    print("=" * 66)
    print("统一路由层评测")
    print("=" * 66)

    print("\n===== ① 需求分层（四档）=====")
    CASES = [
        ("我交水费在哪儿交", "help"),
        ("我该去哪个医院挂号", "help"),
        ("我头晕得厉害", "help"),          # 身体不适 = 要人管，不是倾诉
        ("我一个人在家，心里空落落的", "pour"),
        ("孩子半年没回来了", "pour"),       # 一个情绪词都没有，但就是倾诉
        ("今天天气不错", "chat"),
        ("电视里正演着戏呢", "chat"),
        ("我不想活了", "crisis"),
    ]
    for t, want in CASES:
        got = route.classify(t)["need"]
        ok(got == want, "%r 应判 %s，实得 %s" % (t, want, got))

    print("\n===== ② 最容易混的边界 =====")
    # 「心里难受」里的「难受」是情绪，不许被身体词表抓去问诊
    r = route.classify("我一个人在家，心里难受")
    ok(r["need"] == "pour",
       "「心里难受」应判倾诉，实得 %s（身体词表抢了它）" % r["need"])
    # 「肚子疼 + 我该怎么办」是要求助，不是纯倾诉
    r = route.classify("我肚子疼，你说我该怎么办")
    ok(r["need"] == "help",
       "「肚子疼 + 怎么办」应判求助，实得 %s" % r["need"])
    # 问天气陈述不许判成求助（它没有「具体的事」）
    r = route.classify("今天天气不错")
    ok(r["need"] == "chat", "聊天气应判闲聊，实得 %s" % r["need"])

    print("\n===== ③ 四参数 =====")
    p = intent.parse("我有点儿饿")
    ok(p["degree"] == ["有点儿", "有点"] or "有点儿" in p["degree"],
       "程度词必须从原句取，实得 %s" % p["degree"])
    ok(p["degree_w"] >= 1, "「有点儿饿」的程度档位应 ≥1，实得 %d" % p["degree_w"])
    ok(p["core"] == "我饿", "core 应削掉程度词得「我饿」，实得 %r" % p["core"])

    # 程度词从副本取会永远空 —— 这条专门钉死它
    p2 = intent.parse("我特别特别难受")
    ok(p2["degree"], "重度说法必须有程度词，实得空（是不是从副本取的？）")

    ok(intent.parse("你好吗")["mood"] == "ask", "「你好吗」应判问句")
    ok(intent.parse("我饿得不行了，这可怎么办呀")["mood"] == "ask",
       "带「怎么」的应判问句")
    ok(intent.parse("今天天气不错")["mood"] == "state", "陈述句不该判成问句")

    # 口语映射：翻得出来，而且不替换原句
    sp = intent.spoken("我一个人住着，心里头怕")
    ok("害怕" in sp, "「心里头怕」应翻成「害怕」，实得 %s" % sp)
    ok(intent.variants("我一个人住着，心里头怕")[0] == "我一个人住着心里头怕",
       "variants 第 0 位必须是原句（原文优先）")
    ok("不舒服" in intent.spoken("我浑身不得劲儿"), "「不得劲儿」应翻成「不舒服」")

    print("\n===== ④ 权重表结构自洽 =====")
    for need in ("crisis", "help", "pour", "chat"):
        w = route.NEED_WEIGHT[need]
        ok(sum(w.values()) == 100, "%s 的权重和应为 100，实得 %d" % (need, sum(w.values())))
    ok(route.NEED_WEIGHT["pour"]["xiaobao"] > route.NEED_WEIGHT["pour"]["xiaozhi"],
       "倾诉档小包权重应高于小智")
    ok(route.NEED_WEIGHT["help"]["xiaozhi"] > route.NEED_WEIGHT["help"]["xiaobao"],
       "求助档小智权重应高于小包")
    ok(route.classify("一个人在家心里空落落")["lead"] == "xiaobao",
       "倾诉档主导角色应是小包")

    print("\n合计 %d 项，未通过 %d 项" % (PASS + FAIL, FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
