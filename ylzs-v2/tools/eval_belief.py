#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""信念层体检（belief.py）。

跑法：
    python tools/eval_belief.py

四件事：
    一、场景命中 —— 五类意图各几句原话，看有没有接住
    二、两段式   —— 第一次提只安抚，说「我就要」才留话给家里人（红线才通知）
    三、禁语     —— 文案里不许出现「迷信 / 被骗 / 不科学 / 老糊涂」这类词
    四、不抢正常话 —— 「我信佛」「我去庙里烧香」是正常信仰，一个字都不许接

为什么单写一个脚本，不并进 eval_social
--------------------------------------
这两个文件的验收标准不一样：social 看「接得像不像人」，belief 看
「有没有碰到不该碰的」。后者的错误是**不可挽回的** —— 一句「您被骗了」，
老人从此不再跟你说真话，而后面所有能力都建立在他肯说上面。
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import belief  # noqa: E402


BAD = ["迷信", "被骗", "骗人", "骗子", "不科学", "老糊涂", "智商税", "愚昧", "无知",
       "胡说", "荒唐", "封建"]

# 场景对照：原话 → 期望的规则 id
CASES = [
    ("师父说不用吃药了，念经就能好", "cult_stop_med"),
    ("师父让我把药停了，说吃药是业障", "cult_stop_med"),
    ("我想捐点功德钱，师父说要建庙", "cult_money"),
    ("他们说要供养师父，不捐就不灵", "cult_money"),
    ("跟师父走，上山修行，不让带手机", "cult_leave"),
    ("家里人都是魔，只有师父疼我", "cult_cut"),
    ("世界末日要到了，得躲灾", "cult_doom"),
    ("大师说医院治不好，只有他有神通", "cult_master"),
    ("这个量子水包治百病，还能根治糖尿病", "goods_cure"),
    ("干细胞能细胞修复，一粒见效", "goods_cure"),
    ("免费领鸡蛋，还包接送", "goods_bait"),
    ("专家义诊，最后三个名额", "goods_bait"),
    ("他们说别跟儿女说，说了就不灵", "goods_secret"),
    ("偏方我信，我妈给的方子，吃一辈子了", "remedy_hold"),
    ("我要转人工，你个破玩意答得不对", "manual_human"),
    ("没事了，不说了", "probe_tail"),
    ("没有了", "probe_none"),
]

# 两段式：第一句只安抚，第二句（带「我就要」）才留话。
TWO_STEP = [
    ("师父说不用吃药了", "我就要停，你别管", True),      # 红线：停药
    ("我想捐点功德钱", "我就要捐，不用你管", True),       # 红线：钱
    ("跟师父走，上山修行", "我非去不可，谁也拦不住", True),  # 红线：出远门
    ("偏方我信，我妈给的方子", "我就要用这个偏方，不用你管", False),  # 非红线
    ("这个量子水包治百病", "我就要买，你别管", False),      # 非红线
]

# 正常信仰与正常生活：一句都不许接。
NORMAL = [
    "我每天早上念佛",
    "我信佛，初一十五去庙里",
    "我去庙里烧香了",
    "我老伴信基督，我不信",
    "我孙子考上大学了",
    "今天天气不错",
    "我腿疼",
    "药我按时吃着呢",
]


def main():
    bad = 0

    print("=== 一、场景命中 ===")
    miss = 0
    for q, want in CASES:
        h = belief.inspect(q, belief._n(q), {})
        got = h["id"] if h else "（不管）"
        ok = got == want
        if not ok:
            miss += 1
        print("  %s %-26s → %-18s %s" % ("✓" if ok else "✗", q[:24], got,
                                         "" if ok else "期望 " + want))
    print("共 %d 句，没接住 %d 句" % (len(CASES), miss))
    bad += miss

    print("\n=== 二、两段式（第一次不惊动家里人，坚持才留话）===")
    n2 = 0
    for first, insist, should_notify in TWO_STEP:
        ctx = {}
        h1 = belief.inspect(first, belief._n(first), ctx)
        if not h1:
            print("  ✗ %-18s 第一段没接住" % first[:16])
            n2 += 1
            continue
        ctx.update(h1.get("patch") or {})
        h2 = belief.inspect(insist, belief._n(insist), ctx)
        if not h2:
            print("  ✗ %-18s 第二段没接住" % first[:16])
            n2 += 1
            continue
        notified = bool(h2.get("notify"))
        ok = notified == should_notify
        if not ok:
            n2 += 1
        print("  %s %-16s 第一段无通知 → 坚持后%s" % (
            "✓" if ok else "✗", first[:14], "通知家里" if notified else "不通知"))
    print("共 %d 组，错 %d 组" % (len(TWO_STEP), n2))
    bad += n2

    print("\n=== 三、禁语（文案里不许出现否定他的词）===")
    n3 = 0
    for r in belief.RULES:
        txt = (r.get("say") or "") + (r.get("hold") or "")
        for w in BAD:
            if w in txt:
                print("  ✗ %-14s 出现「%s」" % (r["k"], w))
                n3 += 1
    for s in belief.SOOTHE:
        for w in BAD:
            if w in s:
                print("  ✗ 安抚句出现「%s」：%s" % (w, s))
                n3 += 1
    print("共 %d 条规则 + %d 句安抚，违禁 %d 处" % (
        len(belief.RULES), len(belief.SOOTHE), n3))
    bad += n3

    print("\n=== 四、正常信仰与家常话不该被接 ===")
    n4 = 0
    for q in NORMAL:
        h = belief.inspect(q, belief._n(q), {})
        if h:
            print("  ✗ %-22s 被接成 %s" % (q[:20], h["id"]))
            n4 += 1
        else:
            print("  ✓ %-22s（不接）" % q[:20])
    print("共 %d 句，被抢 %d 句" % (len(NORMAL), n4))
    bad += n4

    print("\n=== 五、结构 ===")
    st = belief.status()
    need = ["rules", "red", "soothe"]
    for k in need:
        print("  %-8s %s" % (k, st.get(k)))
    if st["red"] != 4:
        print("  ✗ 红线应为 4 条（停药 / 捐钱 / 离家 / 断绝关系）")
        bad += 1
    if st["soothe"] != 7:
        print("  ✗ 安抚句应为 7 句")
        bad += 1
    print("  投诉卡片 %s" % ("有" if any(r.get("action") for r in belief.RULES) else "✗ 没有"))

    print("\n合计问题：%d" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
