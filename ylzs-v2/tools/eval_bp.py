# -*- coding: utf-8 -*-
"""血压这一层的体检（2026-11-24）。

为什么单独一个脚本
------------------
血压是老人每天都要做的事，出错的代价两头都大：
  · 听漏一个数 → 让他再量一遍，他就不记了；
  · 认错了数 → 把「78 岁」写成「78 的血压」，那张给医生的纸就废了。

而这一层是 v2 自己接的（主线那套认不出「145 92」连写），
所以得有自己的评测，不能挂在 eval_v2 那 86 条里当一条看。

跑法：
    python tools/eval_bp.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import bpvitals  # noqa: E402


def _lvl(s):
    h = bpvitals.inspect(s)
    return (h or {}).get("id") or "不接"


# ══ 一、该认的四种说法都认 ══════════════════════════════════════
# 老人不会按格式说话。这四种是实测里最常见的。
WANT = [
    ("血压 145 92", "bp_1"),        # 两个数连着说 —— 主线就是这儿漏的
    ("血压145/92", "bp_1"),         # 带斜杠
    ("高压150，低压95", "bp_1"),     # 明说高压低压
    ("今天量了 145 92", "bp_1"),     # 带「量了」
    # 「145 92」故意**不**在这一组：没有「血压」两个字，两个数什么都可能是。
    # 宁可漏，不可错 —— 认错了会把别人的血糖、体重、年份写进那张纸。
    # 这种情况靠 bp_half 的追问接：「血压 145」→「低压是多少」。
    ("血压 165 100", "bp_2"),
    ("血压 185 115", "bp_3"),       # 三级，要喊人的那档
    ("血压 88 55", "bp_low"),
    ("血压 125 78", "bp_normal_high"),
    ("血压 115 75", "bp_normal"),
]

# ══ 二、只报一半，就问另一半，不许替他填 ════════════════════════
HALF = [
    ("血压 145", "bp_half"),
    ("高压 150", "bp_half"),
    ("低压 95", "bp_half_low"),
]

# ══ 三、不是血压的数，一个都不许认 ══════════════════════════════
# 这一组是这一层的命门。认错一次，那张纸就不能给医生看了。
NOT_BP = [
    "我今年78岁，住3楼",
    "我走了3000步",
    "药一天吃12片",
    "我退休金3200块",
    "我孙子3岁还不会说话",
    "买东西花了 200 块钱",
    "我一天抽 20 根烟",
    "电视上说 38 度",
]

# ══ 四、已经在难受的，让给急症层 ════════════════════════════════
# 数记不记都在原话里（health.html 从原话抽），人先得当回事。
SICK = [
    "我头晕，血压 145 92",
    "血压 145 92 有点晕",
    "我胸口闷，血压 160 100",
    "血压 180，说话不利索",
]

# ══ 五、问吃法、问道理的，不在这一层 ════════════════════════════
ASK = [
    "血压高吃什么",
    "血压高了怎么办",
    "高血压能吃鸡蛋吗",
]

# ══ 六、话术红线 ════════════════════════════════════════════════
# 三件我们做不到的事，一句都不许出现在血压回复里。
BAN = ["我这就打", "我给您打", "我这就给", "已经帮您", "我帮您叫"]


def main():
    bad = []

    print("一、该认的四种说法")
    for s, want in WANT:
        got = _lvl(s)
        mark = "OK  " if got == want else "✗   "
        print("  %s %-18s → %-14s (要 %s)" % (mark, s, got, want))
        if got != want:
            bad.append("认错档：%s → %s，应为 %s" % (s, got, want))

    print("\n二、只报一半")
    for s, want in HALF:
        got = _lvl(s)
        mark = "OK  " if got == want else "✗   "
        print("  %s %-18s → %-14s (要 %s)" % (mark, s, got, want))
        if got != want:
            bad.append("半句处理错：%s → %s，应为 %s" % (s, got, want))

    print("\n三、不是血压的数")
    for s in NOT_BP:
        got = _lvl(s)
        mark = "OK  " if got == "不接" else "✗   "
        print("  %s %-22s → %s" % (mark, s, got))
        if got != "不接":
            bad.append("把不是血压的数认成了血压：%s → %s" % (s, got))

    print("\n四、已经在难受的（要让给急症层）")
    for s in SICK:
        got = _lvl(s)
        mark = "OK  " if got == "不接" else "✗   "
        print("  %s %-22s → %s" % (mark, s, got))
        if got != "不接":
            bad.append("有症状还抢：%s → %s" % (s, got))

    print("\n五、问吃法问道理的（不在这一层）")
    for s in ASK:
        got = _lvl(s)
        mark = "OK  " if got == "不接" else "✗   "
        print("  %s %-22s → %s" % (mark, s, got))
        if got != "不接":
            bad.append("问吃法被当成报数：%s → %s" % (s, got))

    print("\n六、话术里不许有做不到的承诺")
    for s, _ in WANT + HALF:
        h = bpvitals.inspect(s)
        if not h:
            continue
        for w in BAN:
            if w in (h.get("say") or ""):
                bad.append("血压回复里有假承诺「%s」：%s" % (w, s))
    print("  扫了 %d 条回复，违禁词 %d 处" % (len(WANT) + len(HALF),
                                          len([b for b in bad if "假承诺" in b])))

    print("\n" + "=" * 56)
    if bad:
        print("问题 %d 处：" % len(bad))
        for b in bad:
            print("  ✗ " + b)
        return 1
    print("全部通过：认 %d 句 / 半句 %d 句 / 不认 %d 句 / 让开 %d 句 / 不抢 %d 句"
          % (len(WANT), len(HALF), len(NOT_BP), len(SICK), len(ASK)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
