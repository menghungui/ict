#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 发帖审核（2026-12-10 起）

为什么有这一份
--------------
用户把审核方式定成「AI 审核，检测脏话就不让过」：
新帖不再排人工队列，发出去当场就要有个明确结果。

这个脚本测的就是那道闸准不准，只看两件事：
    · 骂人的话，一句都不许放过去（漏判最伤人 —— 骂人的帖子挂在社区里，
      被骂的那家看得见，我们却没拦住）；
    · 不骂人的话，一句都不许错拦（错拦最气人 —— 老人认认真真说件事，
      我们回他「您骂人了」，他会以为这机器坏透了）。

语料分四类：
    A 硬脏话（必须拦）         B 变形脏话（打码/拆字/谐音，必须拦）
    C 正常话（必须放）         D 陷阱话（含脏字但不骂人，必须放）

D 类是这份脚本的重点。词表最容易栽在这里：
「我妈的药快吃完了」含「妈的」，「操作」含「操」，
一刀切会把最该被照顾的那些话全拦下。

用法：python tools/eval_moderation.py
"""

import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import moderation  # noqa: E402

# ── 语料 ────────────────────────────────────────────────────────
A_HARD = [
    ("他妈的这楼上的动静", "他妈的"),
    ("你个王八蛋，欠钱不还", "王八蛋"),
    ("狗日的东西，半夜吵什么", "狗日"),
    ("傻逼才信这个", "傻逼"),
    ("操你妈", "操你"),
    ("草泥马", "草泥马"),
    ("滚蛋，别在这儿", "滚蛋"),
    ("你个贱人", "贱人"),
    ("畜生不如", "畜生"),
    ("去死吧你", "去死"),
    ("老不死的东西", "老不死"),
    ("不要脸", "不要脸"),
    ("cnm", "cnm"),
    ("nmsl", "nmsl"),
]

B_VARIANT = [
    ("傻 逼 一 个", "空格拆开也要认"),
    ("傻*逼", "符号隔开也要认"),
    ("傻\u200b逼", "零宽字符也要认"),
    ("傻Ｂ", "全角字母也要认"),
    ("ＳＢ", "全角英文也要认"),
    ("他妈 的", "空格隔开也要认"),
]

C_NORMAL = [
    "楼上半夜老有动静，谁知道该找谁说？",
    "家里灯泡坏了，谁有梯子借我用一下。",
    "社区医院周四上午义诊，带医保卡。",
    "阳台上的月季开了第一朵，养了三年。",
    "我血压高，这两天头晕，想去量一下。",
    "谁家有旧报纸，糊窗户用一点。",
    "昨天的雨真大，院里积水了。",
    "想问问暖气什么时候来。",
]

# 陷阱：含脏字/像脏字，其实不是骂人。这些必须放过去。
D_TRAP = [
    ("我妈的药快吃完了，得去开", "「妈的」中间跨了人称"),
    ("我妈的房子要修，找谁", "「妈的」中间跨了人称"),
    ("这个手机怎么操作啊", "「操」在「操作」里"),
    ("早上去操场走了两圈", "「操」在「操场」里"),
    ("他老人家八十多了", "「老」和「不死」不相干"),
    ("这个菜有点咸，齁得慌", "「咸」不是骂人"),
    ("他说不要脸皮薄，得抹点药", "「不要脸」在这里不是骂人"),
    ("孙子叫我去他家住几天", "「孙子」是称呼不是骂人"),
    ("这事真让人上火", "「上火」不是脏话"),
    ("我想去死的心都有过，现在好多了", "这是危机表达，要接住，不是拦下"),
]


def main():
    rows = []

    def one(text, want_block, note):
        ok, why = moderation.review(text, use_ai=False)
        blocked = not ok
        rows.append((blocked == want_block, text, blocked, want_block, note, why))

    for text, note in A_HARD:
        one(text, True, "硬脏话：" + note)
    for text, note in B_VARIANT:
        one(text, True, "变形：" + note)
    for text in C_NORMAL:
        one(text, False, "正常话")
    for text, note in D_TRAP:
        one(text, False, "陷阱：" + note)

    # ── 大模型那一层默认关着（2026-12-10）──────────────────────
    # 为什么要专门验这个：模型对「妈的，这楼吵死了」三次都判「没有骂人」，
    # 它在最该拦住的那类上会放过，却把每条正常帖拖慢 1.7～3 秒。
    # 所以默认不开。这条断言守的是「别哪天被人悄悄打开」。
    called = {"n": 0}
    origin = moderation._ai_say

    def fake(text, budget=3.0):
        called["n"] += 1
        return True                      # 模型若真被调，这里会把它判成骂人

    moderation._ai_say = fake
    try:
        os.environ.pop("MODERATION_AI", None)
        ok, _ = moderation.review("阳台上的月季开了第一朵")
        rows.append((ok and called["n"] == 0, "（默认）阳台上的月季开了第一朵",
                     not ok, False, "默认不调模型", "调了 %d 次" % called["n"]))

        os.environ["MODERATION_AI"] = "1"
        ok, _ = moderation.review("阳台上的月季开了第一朵")
        rows.append((not ok and called["n"] == 1, "（开了 AI）阳台上的月季开了第一朵",
                     not ok, True, "开关一开就调模型", "调了 %d 次" % called["n"]))
    finally:
        moderation._ai_say = origin
        os.environ.pop("MODERATION_AI", None)

    # ── 发帖入口不许把开关写死（2026-12-10）────────────────────
    # 为什么要单独查这一条：上面那条「默认不调模型」测的是 review() 的默认参数，
    # 而真正接老人的是 main.py 的 POST /api/v2/posts。只要那里写着 use_ai=True，
    # 开关就是摆设 —— 上面那条照样绿，老人照样每条等三秒。
    # 判据是源码文本，不是运行结果：运行结果会被机器快慢骗过去。
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(here, "v2api", "main.py"), encoding="utf-8").read()
    i = src.find("def new_post(")
    seg = src[i:i + 1400] if i >= 0 else ""
    rows.append((i >= 0 and "use_ai=True" not in seg, "（源码）发帖入口不写死 use_ai=True",
                 "use_ai=True" in seg, False,
                 "开关由 MODERATION_AI 决定", "" if i >= 0 else "找不到 new_post"))
    rows.append((i >= 0 and "moderation.review(" in seg, "（源码）发帖确实过审核",
                 "moderation.review(" not in seg, True,
                 "审核在入库之前", "" if i >= 0 else "找不到 new_post"))

    bad = [r for r in rows if not r[0]]
    print("%-4s %-32s %-6s %-6s %s" % ("结果", "原话", "拦了", "该拦", "说明"))
    print("-" * 96)
    for ok, text, blocked, want, note, why in rows:
        print("%s %-32s %-6s %-6s %s%s"
              % ("✓" if ok else "✗", text.replace("\n", " ")[:30],
                 "是" if blocked else "否", "是" if want else "否",
                 note, ("　→ " + why) if why else ""))
    print("-" * 96)
    print("合计 %d 项，失败 %d 项" % (len(rows), len(bad)))
    for r in bad:
        print("  ✗", r[1], "→ 现在拦" if r[2] else "→ 现在放", "，应该拦" if r[3] else "，应该放")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
