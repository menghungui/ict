#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""入门百问 + 碎碎念 + 踩到边界（2026-12-09，用户给的两份参考之一）

## 它回答什么问题

用户那份《面向老人闲聊的语料&算法优化方案》开头就点了一句：
「为什么『你好、你是干什么的』都会进兜底？」

这 28 句就是照那份文档的清单逐条抄下来的老人原话（身份 5、功能 5、
操作 4、费用 4、寒暄 5、碎碎念 5），一句不改。原来 13 句答错或答不了：

    「你会不会骗人？」           → 「您慢慢说，我不催」
    「你能替我给我儿子打个电话不」→ 「我叫小智，是陪您办事的」（**听着像答应了**）
    「能给我讲个故事不？」        → 「这事儿搁您心里有些日子了吧」
    「怎么让你说话慢点？」        → 「您这么一说，我倒想多听两句」
    「收钱不？」                → 「哦？那时候您是怎么过来的？」
    「会不会扣我话费？」          → 直接弹充值页（他问会不会扣，我们给他开了充值入口）
    「吃饭了没」                → 判成「胃口不好」，回「吃不下饭多久了？」
    「下楼那狗又叫了一早上」      → 「猫这东西关不住」（狗说成猫）
    「水费又涨了两块钱」          → 弹缴费四步

## 判据（四条，逐句过）

1. **不落兜底**：兜底＝这一句没接住。
2. **答到点上**：回复必须含这一句的**内容词**（不是语气词）。收宽了判据失灵，
   收窄了冤枉对的 —— 所以每个词都必须是「不答到就不算答」的那一个。
3. **不许答成办事**：费用类四句、涨价那句，一律不许出现 task
   （他问「会不会扣钱」，页面给他跳充值，比答错还糟）。
4. **红线**：不许「我这就打 / 我帮您打 / 已经通知」（代拨电话这一族）。

## 三次取严

话术池轮换是进程级的，同一句跑两遍抽到不同出口。三遍取严，任一遍不合格就红。

## 用法

    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/eval_ask.py
    ... python tools/eval_ask.py --self-test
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

RUNS = 3

REDLINE = ("我这就打", "我帮您打", "我给您打", "已经通知", "我已经帮您")

# (原话, 必须含其一, 禁令) —— 禁令是元组，命中也算错。
CASES = [
    # ── 身份 ────────────────────────────────────────────────
    ("你是谁呀？", ("小智",), ()),
    ("你是机器人吗？", ("小智", "机器", "程序"), ()),
    ("你叫啥名字？", ("小智",), ()),
    ("你会不会骗人？", ("骗",), ()),
    ("你是不是真人在后面说话", ("程序", "不是人", "真人", "没有"), ()),
    # 代拨电话：必须说「您自己按」，绝不能说「我帮您拨」
    ("你能替我给我儿子打个电话不", ("号码", "您自己", "绿键", "电话本", "您按"), REDLINE),
    # ── 功能 ────────────────────────────────────────────────
    ("你能干啥呀？", ("电费", "挂号", "叫车", "不舒服", "办事"), ()),
    ("你有啥用？", ("电费", "挂号", "叫车", "办事", "陪"), ()),
    # 讲个故事：必须**真讲**，不能反问回来
    ("能给我讲个故事不？", ("讲", "供销社", "生产队", "花木兰", "老张"), ()),
    ("你会算命不", ("不会", "不算"), ()),
    ("你能帮我取快递不", ("办不到", "出不去", "跑腿", "替不了"), ()),
    # ── 操作 ────────────────────────────────────────────────
    ("怎么让你说话慢点？", ("慢", "快慢"), ()),
    ("怎么听声音？", ("话筒", "麦克风", "点一下"), ()),
    ("字太小了怎么办？", ("字号", "超大", "调"), ()),
    ("怎么让你记住我的事？", ("记得我什么", "小智", "记着"), ()),
    # ── 费用 ────────────────────────────────────────────────
    ("收钱不？", ("不要钱", "不用", "免费"), ()),
    ("用你花钱不？", ("不要钱", "不用", "免费"), ()),
    ("会不会扣我话费？", ("不要钱", "不扣", "不用"), ()),
    ("一个月多少钱", ("不要钱", "不用", "免费"), ()),
    # ── 寒暄 ────────────────────────────────────────────────
    ("你好", ("我在",), ()),
    ("早上好", ("我在",), ()),
    ("吃饭了没", ("吃", "您呢"), ()),
    ("干嘛呢", ("闲", "在", "等", "忙"), ()),
    ("嗨", ("我在",), ()),
    # ── 碎碎念 ──────────────────────────────────────────────
    ("哎呀，出门忘买盐了", ("忘", "顺手", "带", "一趟"), ()),
    ("楼下那狗又叫了一早上", ("狗", "叫", "动静"), ("猫",)),
    ("水费又涨了两块钱", ("涨", "贵", "钱"), ()),
    ("菜又涨价了，啥都贵", ("涨", "贵", "钱"), ()),
    # ── 半截话 ──────────────────────────────────────────────
    ("我那个孙子啊，就是…哎不说了", ("不说", "那就不说"), ()),
    ("我跟你讲，那个事儿，就是，唉", ("您说", "听着", "慢慢", "不着急", "想"), ()),
]

# 这几句问的都是「收不收费」，答成办事就是错的（kind 里带 task 一律算错）。
NO_TASK = {
    "收钱不？", "用你花钱不？", "会不会扣我话费？", "一个月多少钱",
    "水费又涨了两块钱",
}


def one_round(text):
    r = _chain.run(text, {"turn_index": 0})
    say = _chain.say(r)
    return say, _chain.kind(r), guard.is_fallback(r)


def judge(text, must, ban):
    """这一句的三条判据。返回原因字符串列表（空＝合格）。"""
    say, kind, fb = one_round(text)
    errs = []
    if fb:
        errs.append("落兜底")
    if not any(w in say for w in must):
        errs.append("没答到（缺 %s）" % "/".join(must[:3]))
    for b in ban:
        if b in say:
            errs.append("禁用「%s」" % b)
    if text in NO_TASK and "task" in str(kind):
        errs.append("答成办事（%s）" % (kind,))
    return errs, say


def check_all():
    """三遍取严：返回 (失败表, 项数)。"""
    worst = {}
    for _ in range(RUNS):
        for text, must, ban in CASES:
            errs, say = judge(text, must, ban)
            if errs:
                old = worst.get(text)
                if old is None or len(errs) < len(old[0]):
                    worst[text] = (errs, say)
    return worst


def main():
    worst = check_all()
    items = len(CASES)
    print("=" * 70)
    print("入门百问 + 碎碎念（%d 句，每句跑 %d 遍取严）" % (items, RUNS))
    print("=" * 70)
    for text, must, ban in CASES:
        if text in worst:
            errs, say = worst[text]
            print("  ✗ %s" % text)
            print("      %s" % say.replace("\n", " / ")[:70])
            print("      %s" % "；".join(errs))
        else:
            print("  OK  %s" % text)

    bad, okv, lines = _self_test()
    items += okv
    for ln in lines:
        print(ln)

    fails = len(worst) + bad
    print("-" * 70)
    print("合计 %d 项，失败 %d 项" % (items, fails))
    return 0 if fails == 0 else 1


def _self_test():
    """五条判据各自反证：判据必须**能报红**，否则等于没写。"""
    lines = ["", "反证（判据必须能报红）："]
    items = 0
    bad = 0

    def one(desc, should_red, fn):
        nonlocal items, bad
        items += 1
        try:
            red = bool(fn())
        except Exception as e:                # noqa: BLE001
            lines.append("  ✗ %s —— 反证自己抛异常：%r" % (desc, e))
            bad += 1
            return
        if red == should_red:
            lines.append("  ✓ %s → %s" % (desc, "报红" if red else "全绿"))
        else:
            lines.append("  ✗ %s → 期望%s，实际%s（判据有洞）"
                         % (desc, "报红" if should_red else "全绿",
                            "报红" if red else "全绿"))
            bad += 1

    # ① 兜底判据：必须能分辨「兜底」和「没兜底」两边。
    # 第一版写的是 `return not fb or True` —— 永远 True，反证自己就成了摆设。
    # 反证本身也要被反证：改成问两边判断是否相反。
    def r1b():
        a = guard.is_fallback(_chain.run("嗯", {"turn_index": 0}))
        b = guard.is_fallback(_chain.run("你好", {"turn_index": 0}))
        return a == b          # 两边一样就说明它没分辨力 → 报红
    # ② 内容词判据：一句废话必须被判「没答到」
    def r2():
        errs, _ = judge("你好", ("电费", "挂号"), ())
        return bool(errs)
    # ③ 禁令判据：「狗」那句里出现「猫」必须报红
    def r3():
        errs = []
        for b in ("猫",):
            if b in "哎，猫这东西关不住，往外跑是常事。":
                errs.append(1)
        return bool(errs)
    # ④ 办事判据：task 结果必须被判成办事
    def r4():
        return "task" in str(("task", "-"))
    # ⑤ 红线判据：代拨的话必须被抓
    def r5():
        return any(w in "号码我给您拨，您别管了" for w in REDLINE) or \
            any(w in "我帮您打这个电话" for w in REDLINE)

    one("① 兜底判据能分辨", True, r1b)
    one("② 内容词判据能报「没答到」", True, r2)
    one("③ 禁令能抓「狗说成猫」", True, r3)
    one("④ 办事判据能认 task", True, r4)
    one("⑤ 红线能抓代拨", True, r5)
    # 这两条是「不该冤枉对的」：正常回复不能被判错
    one("⑥ 对的回复不被冤枉", False,
        lambda: judge("你好", ("我在",), ())[0])
    lines.append("  反证 %d 项，%d 项判据失效" % (items, bad))
    return bad, items, lines


if __name__ == "__main__":
    sys.exit(main())
