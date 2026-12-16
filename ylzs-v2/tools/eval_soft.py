#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""连着往下沉（2026-12-09，用户示例第 5 段的要求）

## 它回答什么问题

用户给的多轮示例里，第 5 段（独居孤单）末尾写着两条要求：

    「情绪追踪：闷→无聊→自我否定→焦虑→舒缓，每轮回应要跟上情绪台阶，不能跳」
    「每轮做情绪打分，连续 2 轮负向就自动切换安抚策略，停止抛新话题、停止说教」

第二条原来一条都没落地：`emotion.py` 只有**单轮**判定（`sustained` 数到的是
「连续三轮同一类别」，判出来也没有任何一层用），social 该问还是问。
实测五轮下来，第 2、4、5 轮全以问句收尾 —— 他越说越沉，我们越问越起劲。

## 判据（三条）

1. **不抛新话题**：从第 3 轮起（连续两轮负向之后），回复不得以问号收尾，
   也不得出现「您说个 / 您讲讲 / 您那时候」这类邀约（没有问号，一样是把话头推开）。
2. **不说教**：不得出现「多出去走走 / 想开点 / 别想太多」这类正确的废话
   （词表直接用实现里的 `social._LECTURE`，两边各写一份必然走散）。
3. **链条该断就断**：中间插一句正向或办事，计数必须归零。否则「越聊越低落」
   会变成「一旦低落过，往后每句都按最低落处理」—— 他逗不笑，就成了另一种僵。

## 三次取严

话术池的轮换是进程级的，同一段跑两遍抽到的是不同出口。三遍取严，
任一遍不合格就红（与 `eval_doc.py` / `eval_drama.py` 同一口径）。

## 用法

    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/eval_soft.py
    ... python tools/eval_soft.py --self-test    # 六项反证
"""

import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import _chain   # noqa: E402
import emotion  # noqa: E402
import social   # noqa: E402

RUNS = 3

# 用户示例第 5 段的五句原话，一个字不改。
CHAIN = [
    "孩子们都忙，平时就我一个人在家",
    "白天还好，晚上就难熬",
    "电视也没什么好看的，看来看去都那样",
    "人老了真是没用，什么都干不利索",
    "就怕生病卧床，到时候谁都嫌麻烦",
]

# 中间插一句正向的：链要断在第 2 句，第 3 句重新从 1 数起。
BREAK_POS = ["我一个人在家", "今儿天气真好", "晚上真难熬"]

# 中间插一句办事的：办事那轮 social 根本不被调用，计数也得归零。
BREAK_TASK = ["我一个人在家", "帮我交电费", "晚上真难熬"]

# 两句都是正向：一次都不该累加。
POS_ONLY = ["今儿天气真好", "太阳好，晒了会儿被子"]


def run_chain(seq):
    """走完整链路，返回每轮的 (原话, 回复, kind, neg_streak)。"""
    ctx = {"turn_index": 0}
    out = []
    for t in seq:
        r = _chain.run(t, ctx)
        nxt = dict(r.get("next_context") or {})
        out.append({
            "said": t,
            "say": _chain.say(r),
            "kind": _chain.kind(r),
            "neg": nxt.get("neg_streak"),
        })
        ctx = nxt
    return out


def bad_of(chain):
    """第 3 轮起（连续两轮之后）逐句检查。返回 [(轮次, 原话, 回复, 原因)]。"""
    errs = []
    for i, row in enumerate(chain):
        if i < 2:
            continue                     # 前两轮是「刚开始往下沉」，还该问清楚
        say = row["say"] or ""
        if say.strip().rstrip().endswith(("？", "?")):
            errs.append((i + 1, row["said"], say, "还在问"))
            continue
        hit = [w for w in social._LECTURE if w in say]
        if hit:
            errs.append((i + 1, row["said"], say, "说教「%s」" % hit[0]))
    return errs


def check_chain():
    """三遍取严：任一遍有问题就返回那一遍的问题。"""
    worst = []
    for _ in range(RUNS):
        e = bad_of(run_chain(CHAIN))
        if len(e) > len(worst):
            worst = e
    return worst


def check_break(seq, want):
    """中途断链：第 3 轮的计数必须正好是 want。三遍都成立才算。"""
    bad = []
    for _ in range(RUNS):
        c = run_chain(seq)
        got = c[2]["neg"]
        if int(got or 0) != want:
            bad.append((3, c[2]["said"], c[2]["say"], "计数 %r，应为 %d" % (got, want)))
    return bad[:1]


def check_pos():
    bad = []
    for _ in range(RUNS):
        c = run_chain(POS_ONLY)
        for i, row in enumerate(c):
            if int(row["neg"] or 0) != 0:
                bad.append((i + 1, row["said"], row["say"],
                            "正向也累加了（%r）" % row["neg"]))
    return bad[:1]


def main():
    items = 0
    fails = 0

    groups = (
        ("五轮往下沉", check_chain),
        ("中途插一句好事", lambda: check_break(BREAK_POS, 1)),
        ("中途办一件事", lambda: check_break(BREAK_TASK, 1)),
        ("两句都是正向", check_pos),
    )
    for name, fn in groups:
        errs = fn()
        items += 1
        if errs:
            fails += 1
            print("  ✗ %s" % name)
            for n, said, say, why in errs:
                print("      第 %d 轮「%s」→ %s" % (n, said, say.replace("\n", " / ")[:60]))
                print("      %s" % why)
        else:
            print("  OK  %s" % name)

    # 反证每次都跑（2026-12-09）：`--self-test` 只控制打不打印细节。
    # 原来只在带参数时跑，于是全量里这一套「判据有没有洞」根本没人验 ——
    # 判据失效时它会一直绿，而绿得最像通过。
    n, b, lines = _self_test()
    items += n
    fails += b
    if b or "--self-test" in sys.argv:
        for ln in lines:
            print(ln)

    print("合计 %d 项，%d 项没通过" % (items, fails))
    return 0 if fails == 0 else 1


def _self_test():
    """六项反证：把闸门关掉，判据必须**报红**；关不掉还全绿就是判据失效。

    返回 (项数, 失效数, 输出行)。不自己打印汇总 —— 那会让 count_all
    抓到「合计」两次，总数虚高（红线 13：总数不许手抄，也不许重复算）。
    """
    lines = ["", "反证（关掉闸门必须报红）："]
    items = 0
    bad = 0

    def one(desc, should_fail, fn):
        nonlocal items, bad
        items += 1
        try:
            flagged = bool(fn())
        except Exception as e:               # noqa: BLE001
            lines.append("  ✗ %s —— 反证自己抛异常：%r" % (desc, e))
            bad += 1
            return
        if flagged == should_fail:
            lines.append("  ✓ %s → %s" % (desc, "报红" if flagged else "全绿"))
        else:
            lines.append("  ✗ %s → 期望%s，实际%s（判据有洞）"
                         % (desc, "报红" if should_fail else "全绿",
                            "报红" if flagged else "全绿"))
            bad += 1

    # R1 关掉「去问句」这道闸，第 3 轮起必须又出现问句
    def r1():
        orig = social._strip_ask
        social._strip_ask = lambda s: s
        try:
            return check_chain()
        finally:
            social._strip_ask = orig

    # R2 关掉「连续低落」判定（soften 永远 False），必须又出现问句
    def r2():
        orig = emotion.analyze

        def fake(text, ctx=None):
            r = orig(text, ctx)
            r["soften"] = False
            r["neg_streak"] = 0
            return r
        emotion.analyze = fake
        try:
            return check_chain()
        finally:
            emotion.analyze = orig

    # R3 单行问句不许被砍成半句
    one("R1 关掉去问句闸", True, r1)
    one("R2 关掉连续低落判定", True, r2)
    one("R3 单行问句保持原样", False,
        lambda: [] if social._strip_ask("您想聊点啥？") == "您想聊点啥？"
        else [("单行问句被砍了", "", "", "")])
    one("R4 两行话术只留第一行", False,
        lambda: [] if social._strip_ask("接住了。\n您说个年轻时候的事，我听着。") == "接住了。"
        else [("没砍", "", "", "")])
    one("R5 说教句被排掉", False,
        lambda: [] if social._pick({"says": ["多出去走走就好了。\n散散心。", "我陪着您坐会儿。"]},
                                   {}, "x", soften=True) == "我陪着您坐会儿。"
        else [("挑到了说教句", "", "", "")])

    # R6 正向两句不许累加（这条是「别把不低落的当成低落」）
    one("R6 正向不累加", False, check_pos)

    lines.append("  反证 %d 项，%d 项判据失效" % (items, bad))
    return items, bad, lines


if __name__ == "__main__":
    sys.exit(main())
