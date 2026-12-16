#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""实体要对得上事：猫不许答成跑、它不许答成没听见（2026-12-09）

## 它回答什么问题

用户给了一份《实测高失误率根因分析》，第一条就是「猫咪识别成狗」——
实体对不上，后面接得再顺也是答错事。实测（2026-12-09）我们这边是两个形态：

    「好想多见见楼下的猫咪」
      → 「哎，猫这东西关不住，往外跑是常事。」
        域认对了（是猫，不是狗），但**答的不是这件事**：他想见，
        我们说他跑。猫域三句里两句在讲走失，抽到哪句全看游标。

    「楼下那只猫今天又来了」→「好想多见见它」
      → 「嗯，您慢慢说，我不催。」
        第二句只有「它」，没有「猫」字，判域落空，掉回通用池。
        这就是建议里说的「指代消解」：**它＝上一轮点过的那只猫**。

## 怎么改（与建议的差别）

建议写的是「生成后反向校验，类型不一致打回重生成」。我们**不生成**，
是从池子里取句，所以等价的严法只有一条：**取句前限定域**。

    ① 猫＋「想见/可爱/喜欢」→ 单开一域 `cat_like`，三句都能直接回答「想见」；
       不带这组情感词的「猫跑了」仍走原 `cat` 域。一池不许两种现场（第 28 条）。
    ② 句子里只有「它/这只/那只」、没有实体，而上一句我们的话里点过猫/狗
       → 沿用那个域。**只看上一句，不建全局实体槽**：建槽要改 `_chain` 与
       `main.py` 两处传参，漏一处就静默失效（已犯五次）。

## 反向判据（不许误伤）

    「想多见见孩子」→ 不许出现猫（情感词单独不成立，必须带猫词）
    「楼下那狗又叫了一早上」→ 不许出现猫（拆域之后 dog 独立）
    「它真好看」，上一句没提过任何动物 → 不许凭空说猫说狗（不许编）

## 用法

    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/eval_entity.py
"""

import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import _chain      # noqa: E402
import guard       # noqa: E402

RUNS = 3           # 话术池是进程级轮换：只跑一遍 = 只测一个出口

CAT = ("猫",)
DOG = ("狗",)
# 老人没说猫跑了，就不许替他认「跑」。这三句是原 cat 域里的走失话术。
LOST = ("关不住", "往外跑", "自己就回来", "跑了")


def one(text, ctx=None):
    r = _chain.run(text, ctx or {"turn_index": 0})
    return _chain.say(r), guard.is_fallback(r), r


def judge_miss():
    """想见猫 → 必须接着「想见」，不许答成走失。"""
    errs = []
    for _ in range(RUNS):
        say, fb, _r = one("好想多见见楼下的猫咪")
        e = []
        if not any(w in say for w in CAT):
            e.append("没提到猫（没认出实体）")
        for b in LOST:
            if b in say:
                e.append("答成走失「%s」（他没说猫跑了）" % b)
        if fb:
            e.append("落通用兜底（没认出这是猫这件事）")
        if e and not errs:
            errs = e
    return errs


def judge_pronoun():
    """上一轮点了猫，这一轮只说「它」→ 还得是猫。"""
    errs = []
    for _ in range(RUNS):
        _s1, _f1, r1 = one("楼下那只猫今天又来了")
        ctx = r1.get("next_context") or {}
        say, fb, _r2 = one("好想多见见它", ctx)
        e = []
        if not any(w in say for w in CAT):
            e.append("没接住「它」＝上一轮的猫：%s" % say.replace("\n", " / "))
        if any(w in say for w in DOG):
            e.append("指代认成了狗")
        if fb:
            e.append("落通用兜底")
        if e and not errs:
            errs = e
    return errs


def judge_child():
    """反证①：情感词不能单独成域 —— 「想多见见孩子」不许冒出猫。"""
    errs = []
    for _ in range(RUNS):
        say, _fb, _r = one("想多见见孩子")
        if any(w in say for w in CAT):
            errs = ["没提猫却答了猫：%s" % say.replace("\n", " / ")]
    return errs


def judge_dog():
    """反证②：拆域之后狗仍归狗。"""
    errs = []
    for _ in range(RUNS):
        say, _fb, _r = one("楼下那狗又叫了一早上")
        e = []
        # 「这点动静最磨人」不点狗字也算接住了（第 35 条判准是「能不能单独回答这件事」）：
        # 狗叫这件事的落点是「吵闹」，不是「狗」这个字。
        if not any(w in say for w in DOG + ("动静", "叫", "闹")):
            e.append("没接住狗叫这件事")
        if any(w in say for w in CAT):
            e.append("狗的句子答了猫")
        if e and not errs:
            errs = e
    return errs


def judge_no_entity():
    """反证③：上一句没点过动物，「它」不许被我们编成猫狗。"""
    errs = []
    for _ in range(RUNS):
        say, _fb, _r = one("它真好看", {"turn_index": 0, "last_ask": "今天吃了吗？"})
        if any(w in say for w in CAT + DOG):
            errs = ["凭空认了动物：%s" % say.replace("\n", " / ")]
    return errs


def judge_pool_direct():
    """直接测取句函数：同一个域跑 6 次，每一句都得能单独回答「想见猫」。"""
    errs = []
    seen = []
    for _ in range(6):
        s = guard._pick_fall("好想多见见楼下的猫咪", "")     # noqa: SLF001
        seen.append(s)
        if not any(w in s for w in CAT):
            errs.append("池内有一句没提猫：%s" % s.replace("\n", " / "))
        for b in LOST:
            if b in s:
                errs.append("池内有一句答成走失：%s" % s.replace("\n", " / "))
    return errs


def judge_cat_daily():
    """猫来了 ≠ 猫跑了：日常的猫不许答成走失。"""
    errs = []
    for _ in range(RUNS):
        say, _fb, _r = one("楼下那只猫今天又来了")
        e = []
        if not any(w in say for w in CAT):
            e.append("没提到猫")
        for b in LOST:
            if b in say:
                e.append("答成走失「%s」（它是又来了，不是跑了）" % b)
        if e and not errs:
            errs = e
    return errs


def _self_test():
    """判据必须能报红：把原来那句错的喂进去，必须判红。"""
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

    def r1():
        return any(b in "哎，猫这东西关不住，往外跑是常事。" for b in LOST)

    def r2():
        return not any(w in "嗯，您慢慢说，我不催。" for w in CAT)

    def r3():
        return any(w in "哎，猫这东西关不住" for w in CAT)

    one_case("旧回复「往外跑」被禁令抓住", True, r1)
    one_case("掉通用池时猫判据必须报红", True, r2)
    one_case("猫判据认得猫字", True, r3)
    lines.append("  反证 %d 项，%d 项判据失效" % (items, bad))
    return bad, items, lines


def main():
    checks = (("想多见见猫", judge_miss), ("它＝上一轮的猫", judge_pronoun),
              ("猫来了不许答成跑了", judge_cat_daily),
              ("反证·想见孩子", judge_child), ("反证·狗仍是狗", judge_dog),
              ("反证·不许凭空认动物", judge_no_entity),
              ("池内每句都能答「想见」", judge_pool_direct))
    worst = {}
    for name, fn in checks:
        e = fn()
        if e:
            worst[name] = e

    items = len(checks)
    print("=" * 70)
    print("实体对事（%d 项，每项跑 %d 遍取严）" % (items, RUNS))
    print("=" * 70)
    for name, _fn in checks:
        print("  %s %s" % ("✗" if name in worst else "OK", name))
        if name in worst:
            print("      %s" % "；".join(worst[name]))

    bad, okv, lines = _self_test()
    items += okv
    for ln in lines:
        print(ln)

    fails = len(worst) + bad
    print("-" * 70)
    print("合计 %d 项，失败 %d 项" % (items, fails))
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.exit(main())
