#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""语速直改 / 倒装句 / 兜底第四层（2026-12-09，用户拍板的三条）

## 它回答什么问题

用户看完上一轮的「还没做的三条」问：**推荐做么，综合利大于弊就做。**
这份脚本就是把那三条各自写成判据 —— 先写断言，再改代码。
现在这份文件里每一组都是**红的**（跑一遍就知道红几项）。

### 第一组：说「慢点」要当场慢，而不是指路

原来老人说「你说话慢点」，回的是：
    「能调。点最上头那个「小智」进去，找「快慢」，您挑「慢一点」。」
这句话没错，但它是**把事情推回给老人** —— 他手里拿着手机、
眼睛不好、正要靠声音聊，这时让他去找三层设置，多半就不调了，
然后一直忍着听不清。改法：后端判出来，直接改本地设置，回一句「好了」。

判据：回复里不许出现指路词（点最上头／进去／设置／快慢），
      `actions` 里必须有 `slow_down`（前端靠它真去改）。

反向判据（不许误伤）：「我走得慢」不是嫌机器快 —— 那句一个字都不该改。

### 第二组：倒装句不许答成另一件事

实测（2026-12-09）：

    「药吃了没」  → 「刚吃完。您吃了吗？一个人也别凑合。」
                    **机器自称吃了药**，这是胡话，比不答更糟。
    「饭吃了我」  → 「这事儿搁您心里有些日子了吧」——替他认了一件心事。
    「公园去了昨天」→ 原样复述「公园去了昨天。听着呢」—— 读起来像口吃。

这三句都不是「搜不到」，是**搜到了错的**。老人把顺序一换，
「吃饭」两个字就被「药吃了没」里的「吃」骗走了。做法：不动原句，
只在原句没落到高优先层时，生成一份**换序副本**再判一次；副本命中就用副本的。

反向判据：正常语序不许被副本改坏（「我昨天去了公园」不能变成别的层）。

### 第三组：兜底第四层 —— 接不上时主动提一句他自己说过的

现在 `kin.recall_line` 已经接在兜底出口了，但条件是「这一句里出现了那个人」。
连续两轮都接不上、他又没提人时，就只剩「嗯，我听着呢」。
第四层：**连续两轮落兜底**才有可能提，且只能提记忆里真有的、原话引用，
提不到就什么都不说 —— 宁可不说，不许编。

反向判据：记忆是空的时，一个字都不许说「您刚才说到」。

### 第四组：一声叹气不许替他认事

实测：「唉」→「嗯，我听着呢。这事儿搁您心里有些日子了吧？」
他只叹了一口气，我们替他认了一件「搁心里有些日子」的事。
红线第 31 条（不许替他认一件他没说的事）。叹气就接叹气，不编事。

## 用法

    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/eval_flip.py
    ... python tools/eval_flip.py --self-test
"""

import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import _chain   # noqa: E402
import guard    # noqa: E402
import kin      # noqa: E402

RUNS = 3

# 指路词：已经替他改了，再让他去找设置，就是多走一趟。
GUIDE = ("点最上头", "进去找", "进「小智」", "设置里", "找「快慢」", "您挑")

# 「搁您心里」「有些日子了」＝替他认了一件他没说的事（红线 31）。
BURDEN = ("搁您心里", "有些日子", "这事儿", "这心事")

# (原话, 必须含其一, 禁令, 必须有的 action)
SPEED = [
    ("你说话慢点", ("慢",), GUIDE, "slow_down"),
    ("你能说慢一点吗", ("慢",), GUIDE, "slow_down"),
    ("说话太快了", ("慢",), GUIDE, "slow_down"),
    ("我听不清你说什么", ("慢", "声"), GUIDE, "slow_down"),
]

# (原话, 必须含其一, 禁令)
FLIP = [
    # 药：绝不许机器自称吃过药
    ("药吃了没", ("药",), ("刚吃完", "您吃了吗")),
    ("药吃了我", ("药",), ("刚吃完",)),
    # 饭：不许接成心事
    ("饭吃了我", ("吃", "饭"), BURDEN),
    ("我饭吃了", ("吃",), BURDEN),
    # 时间后置：不许原样复述
    ("公园去了昨天", ("公园",), ("公园去了昨天",)),
    ("菜买了我", ("菜", "买"), ()),
]


def acts(r):
    """这一轮后端递上去的动作工具名。"""
    out = []
    for a in (r.get("actions") or []):
        if isinstance(a, dict) and a.get("tool"):
            out.append(str(a["tool"]))
    return out


def one(text, ctx=None):
    r = _chain.run(text, ctx or {"turn_index": 0})
    return _chain.say(r), _chain.kind(r), guard.is_fallback(r), acts(r), r


def judge_speed(text, must, ban, tool):
    errs = []
    for _ in range(RUNS):
        say, kind, fb, ac, _r = one(text)
        e = []
        if fb:
            e.append("落兜底")
        if not any(w in say for w in must):
            e.append("没答到（缺 %s）" % "/".join(must))
        for b in ban:
            if b in say:
                e.append("还在指路「%s」" % b)
        if tool not in ac:
            e.append("没递 %s（前端不会改）" % tool)
        if e and not errs:
            # 三遍取严：**任一遍红就红**。原来写成 `errs = e`（取最后一遍），
            # 第一遍红、第二遍绿时会放过 —— 那是"取宽"不是"取严"。
            errs = e
    return errs


def judge_plain(text, must, ban):
    errs = []
    for _ in range(RUNS):
        say, kind, fb, _ac, _r = one(text)
        e = []
        if fb:
            e.append("落兜底")
        if not any(w in say for w in must):
            e.append("没答到（缺 %s）" % "/".join(must))
        for b in ban:
            if b in say:
                e.append("禁用「%s」" % b)
        if e and not errs:
            errs = e
    return errs


def _sess(seq):
    """连着一串走同一个会话，返回每一轮的 (原话, 回复, actions)。"""
    ctx = {"turn_index": 0}
    out = []
    for i, t in enumerate(seq):
        ctx["turn_index"] = i
        say, kind, fb, ac, r = one(t, ctx)
        out.append((t, say, kind, ac))
        ctx = dict(r.get("next_context") or ctx)
    return out


def check_deep():
    """第三组：连续两轮兜底，第二轮要提一句他刚说过的人。"""
    errs = []
    for _ in range(RUNS):
        # 第一句必须真能存进记忆（「考上大学了」是 kin 认得的那一类），
        # 否则第四层没有可引的东西 —— 那测的就不是它了。
        rows = _sess(["我孙子考上大学了", "那个东西我放哪儿了呢", "那个 什么来着"])
        # 第 2、3 轮是「接不上」的位置，第 3 轮起要能提一句「孙子」
        tail = rows[2][1]
        e = []
        if "孙子" not in tail:
            e.append("没提他刚说过的人（%s）" % tail.replace("\n", " / ")[:40])
        for b in BURDEN:
            if b in tail:
                e.append("替他认事「%s」" % b)
        if e and not errs:
            errs = e
    return errs


def check_fb():
    """第四组：一声叹气不许替他认事。"""
    errs = []
    for _ in range(RUNS):
        say, kind, fb, _ac, _r = one("唉")
        e = []
        for b in BURDEN:
            if b in say:
                e.append("替他认事「%s」" % b)
        if not say.strip():
            e.append("一个字都没回")
        if e and not errs:
            errs = e
    return errs


def main():
    worst = {}
    for text, must, ban, tool in SPEED:
        e = judge_speed(text, must, ban, tool)
        if e:
            worst[text] = e
    for text, must, ban in FLIP:
        e = judge_plain(text, must, ban)
        if e:
            worst[text] = e
    e = check_deep()
    if e:
        worst["连续两轮接不上"] = e
    e = check_fb()
    if e:
        worst["唉（只叹气）"] = e

    items = len(SPEED) + len(FLIP) + 2
    print("=" * 70)
    print("语速直改 / 倒装 / 兜底第四层（%d 项，每项跑 %d 遍取严）" % (items, RUNS))
    print("=" * 70)
    for text, _m, _b, _t in SPEED:
        print("  %s %s" % ("✗" if text in worst else "OK", text))
        if text in worst:
            print("      %s" % "；".join(worst[text]))
    for text, _m, _b in FLIP:
        print("  %s %s" % ("✗" if text in worst else "OK", text))
        if text in worst:
            print("      %s" % "；".join(worst[text]))
    for k in ("连续两轮接不上", "唉（只叹气）"):
        print("  %s %s" % ("✗" if k in worst else "OK", k))
        if k in worst:
            print("      %s" % "；".join(worst[k]))

    bad, okv, lines = _self_test()
    items += okv
    for ln in lines:
        print(ln)

    fails = len(worst) + bad
    print("-" * 70)
    print("合计 %d 项，失败 %d 项" % (items, fails))
    return 0 if fails == 0 else 1


def _self_test():
    """每条判据都要能报红 —— 关掉它，必须红；关不掉还全绿就是判据有洞。"""
    lines = ["", "反证（判据必须能报红）："]
    items = 0
    bad = 0

    def one_case(desc, should_red, fn):
        nonlocal items, bad
        items += 1
        try:
            red = bool(fn())
        except Exception as ex:               # noqa: BLE001
            lines.append("  ✗ %s —— 反证自己抛异常：%r" % (desc, ex))
            bad += 1
            return
        if red == should_red:
            lines.append("  ✓ %s → %s" % (desc, "报红" if red else "全绿"))
        else:
            lines.append("  ✗ %s → 期望%s，实际%s（判据有洞）"
                         % (desc, "报红" if should_red else "全绿",
                            "报红" if red else "全绿"))
            bad += 1

    # ① 指路词判据：必须认得出现在那句老回复
    def r1():
        return any(g in "能调。点最上头那个「小智」进去，找「快慢」" for g in GUIDE)

    # ② action 判据：真没有动作时必须判红（不能因为「查不到」就放行）
    def r2():
        return "slow_down" not in acts({"actions": []})

    # ③ 倒装禁令：拿原来那句胡话喂进去，必须红
    def r3():
        return any(b in "刚吃完。您吃了吗？一个人也别凑合。" for b in
                   ("刚吃完", "您吃了吗"))

    # ④ 共情禁令：原来那句叹气回复必须被判红
    def r4():
        return any(b in "嗯，我听着呢。这事儿搁您心里有些日子了吧？" for b in BURDEN)

    # ⑤ 提人判据：不许误伤 —— 真提对了要能过
    def r5():
        return "孙子" not in "您刚才说到孙子考完试了"

    # ⑥ 误伤反证：正常语序「我昨天去了公园」不许被我们判成要拦
    def r6():
        say = _chain.say(_chain.run("我昨天去了公园", {"turn_index": 0}))
        return any(b in say for b in BURDEN)

    # ⑦ 第四层不许编：记忆是空的时，一个字都不许提
    def r7():
        return bool(kin.recall_last({}, 0)) or bool(kin.recall_last({"items": []}, 0))

    # ⑧ 第四层只用一次：同一条提过之后不许再提（复读比不记得更像机器）
    def r8():
        box = {"items": [{"k": "news", "who": "孙子", "fact": "考上大学了",
                          "t": "news", "said": 0}]}
        first = kin.recall_last(box, 0)
        second = kin.recall_last(box, 0)
        return bool(first) and bool(second)

    one_case("指路词判据认得老回复", True, r1)
    one_case("没有 slow_down 时必须报红", True, r2)
    one_case("「刚吃完」被禁令抓住", True, r3)
    one_case("「搁您心里」被禁令抓住", True, r4)
    one_case("真提到人时不算错", False, r5)
    one_case("正常语序未被误伤", False, r6)
    one_case("记忆为空时不许提旧事", False, r7)
    one_case("同一条不许提两遍", False, r8)

    lines.append("  反证 %d 项，%d 项判据失效" % (items, bad))
    return bad, items, lines


if __name__ == "__main__":
    sys.exit(main())
