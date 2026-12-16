# -*- coding: utf-8 -*-
"""人物与医嘱记忆的评测（2026-12-04）。

## 为什么单独一套

这一套测的不是「答得好不好」，是**「说了记住，是不是真记住」**。

起因：老人说「我闺女给我买了个新手机」，当时系统回的是
「嗯，我记下了。还有呢？」—— 而那时它**一个字都没存**。
兜底池里那句「嗯，我记下了」是从头到尾的假话：老人下次再提，
它一问三不知。比不回更伤，因为他已经信了。

所以这一套的核心断言是**跨轮**的：
第 1 轮告诉他两件事，第 2 轮问「你还记得我闺女吗」「我儿子干什么的来着」，
必须答得出，而且答的必须是原话片段，不是另编一句。

## 三层判据

1. **抽取层**（直接调 `kin.absorb`，不跑链路）
   · 抽出来的 `fact` 必须是原句的**子串** —— 这是防编造的唯一硬闸
   · 该记的记上，不该记的一条都不许记（「我外孙女三岁」不是他儿女的事）
   · 医嘱里的人称要抹掉：存「让我少吃盐」可以，存成「让您少吃盐」就不在原文里了

2. **链路层**（`tools/_chain.py`，与 main.py 同序）
   · 八句家常**不许落兜底**
   · 小智那句话里必须出现**那个人的称呼** —— 出现不了就说明是通用句，
     老人会觉得「它根本没在听我说话」
   · 第二轮考它，必须引得出原话，且人称是「您」不是「我」

3. **不许抢**（这条最重要）
   · 「我儿子出车祸了」不许被家常层接走 —— 那是急事
   · 「我闺女昨天来看我，可我心里还是空」—— 小包该接「心里空」，
     不是接「闺女来了」。有情绪时情绪优先。

跑法：
    PYTHONPATH="tools/_fakestack" python tools/eval_kin.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, os.environ.get("YLZS_ALGO") or r"D:/ylzs/backend/algo")

import _chain      # noqa: E402
import kin         # noqa: E402
import emotion     # noqa: E402

PASS = 0
FAIL = 0


def chk(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  ✓ %s" % name)
    else:
        FAIL += 1
        print("  ✗ %s   %s" % (name, detail))


# ── 一、抽取层 ──────────────────────────────────────────────────────
# (原句, 期望的 [（类别, 某人, 事实包含）], 说明)
WANT = [
    ("我儿子是开出租车的", [("kin", "儿子", "开出租")], "职业"),
    ("我闺女前天来看我了", [("kin", "闺女", "来看我")], "来看我 + 时间"),
    ("我闺女给我买了个新手机", [("kin", "闺女", "买了个新手机")], "买东西"),
    ("我孙子今年考上大学了", [("kin", "孙子", "考上大学")], "喜事"),
    ("我儿子在深圳上班，一年回来一趟", [("kin", "儿子", "在深圳上班")], "在外地"),
    ("儿子忙，不常来看我", [("kin", "儿子", "忙")], "抱怨（不是报喜）"),
    ("我儿子叫小军", [("kin", "儿子", "小军")], "名字"),
    ("大夫让我少吃盐", [("doctor", "大夫", "少吃盐")], "医嘱"),
    ("之前大夫说我有糖尿病", [("doctor", "大夫", "糖尿病")], "转述病史"),
]

# 这些一条都不许记。记错比不记糟得多。
NEVER = [
    ("我外孙女今年三岁", "孙辈的年龄不是他儿女的事，抽了就会在别处乱套"),
    ("老伴走了三年了", "「走了」八成是去世，不是出门 —— 这条要走丧偶那条链路"),
    ("我儿子叫我去看病", "「叫」是使役，不是名字"),
    ("我儿子", "只有人，没有事，记了也没法引用"),
    ("我今天吃药了", "没有人物，也没有可引用的常量"),
    ("我闺女啊", "语气词，没有信息"),
]

print("=== 一、抽取层 ===")

for text, want, note in WANT:
    ctx = {}
    got = kin.absorb(text, ctx)
    ok = bool(got)
    detail = "没抽到"
    if ok:
        k, who, sub = want[0]
        hit = [i for i in got if i.get("k") == k and i.get("who") == who]
        ok = bool(hit) and any(sub in i.get("fact", "") for i in hit)
        detail = "实际：%r" % ([i.get("fact") for i in got],)
        # 子串纪律：每条 fact 都必须是原句子串
        for i in got:
            if i["fact"] not in text:
                ok = False
                detail += " | 非子串：%r" % i["fact"]
    chk("%s：%s" % (note, text), ok, detail)

for text, note in NEVER:
    ctx = {}
    got = kin.absorb(text, ctx)
    chk("不记：%s（%s）" % (text, note), not got,
        "实际记了：%r" % ([i.get("fact") for i in got],))

# 医嘱存的是原话（「让我少吃盐」），说出口时必须换成「您」——
# 存原样是纪律（子串），说出来换人称也是纪律（不能把老人叫成「我」）。
# 第一版这条断言写在存储层，把正确的实现判成了错。
ctx = {}
rows = kin.absorb("大夫让我少吃盐", ctx)
said = kin.ack(rows)
chk("医嘱说出来时人称是「您」（存原话、说人话）",
    "让您" in said and "让我" not in said, "实际：%s" % said[:40])

# 去重：同一句跑两遍，第二遍不该再报「新增」
ctx = {}
a = kin.absorb("我闺女给我买了个新手机", ctx)
b = kin.absorb("我闺女给我买了个新手机", ctx)
chk("同一件事只记一次（不然每轮都当新事复述）", len(a) == 1 and len(b) == 0,
    "第一次 %d 条，第二次 %d 条" % (len(a), len(b)))

# 一句话里的两件事都要记上
ctx = {}
got = kin.absorb("我闺女昨天来看我，还给我买了个新手机", ctx)
chk("一句话两件事都记（来看我 + 买东西）", len(got) == 2,
    "实际 %d 条：%r" % (len(got), [i.get("fact") for i in got]))


# ── 二、链路层 ──────────────────────────────────────────────────────
print()
print("=== 二、链路层：陈述家人时不许落兜底 ===")

SAY = [
    ("我儿子是开出租车的", "儿子"),
    ("我儿子在深圳上班，一年回来一趟", "儿子"),
    ("我闺女给我买了个新手机", "闺女"),
    ("我孙子今年考上大学了", "孙子"),
    ("我儿子叫小军", "儿子"),
    ("大夫让我少吃盐", "大夫"),
]

for text, who in SAY:
    res = _chain.run(text)
    _k, src = _chain.kind(res)
    said = _chain.say(res)
    not_fb = src != "guard_invite"
    chk("%s → 不落兜底" % text, not_fb, "实际 source=%s，回：%s" % (src, said[:40]))
    chk("%s → 话里出现「%s」" % (text, who), who in said,
        "回：%s" % said[:50])
    elf = str(res.get("elf_say") or "")
    chk("%s → 小包也说一句" % text, bool(elf), "小包没说话")

# 禁语：两个角色的话都要过校验
bad = []
for text, _w in SAY:
    res = _chain.run(text)
    for line in (_chain.say(res), str(res.get("elf_say") or "")):
        f = emotion.check_reply(line)
        if f:
            bad.append((text, line[:30], f))
chk("两个角色的话都不含禁语（否定/空洞/假承诺/共情被埋/放大）",
    not bad, "实际：%r" % (bad[:3],))


# ── 三、跨会话：说了记住就得真记住 ─────────────────────────────────
print()
print("=== 三、跨轮：考它记不记得 ===")

ASK = [
    ("你还记得我闺女吗", "小丽"),
    ("我闺女叫啥来着", "小丽"),
    ("我儿子干什么的来着", "开出租"),
    ("我跟你说过我儿子吧", "开出租"),
]
for text, must in ASK:
    # 每条都用一份新的会话来考。共用会话时，前一条会把存货用完，
    # 测到的就变成「第二条不许再提」——那是另一条纪律，不是这一条。
    ctx = {}
    for t in ("我闺女叫小丽，在银行上班", "我儿子是开出租的"):
        r = _chain.run(t, ctx)
        ctx.update(r.get("next_context") or {})
    res = _chain.run(text, ctx)
    said = _chain.say(res)
    _k, src = _chain.kind(res)
    chk("%s → 答出「%s」" % (text, must), must in said,
        "实际 source=%s，回：%s" % (src, said[:50]))

# 「记得我闺女吗」不许被「问我是谁」那条抢走
ctx = {}
for t in ("我闺女叫小丽，在银行上班",):
    r = _chain.run(t, ctx)
    ctx.update(r.get("next_context") or {})
res = _chain.run("你还记得我闺女吗", ctx)
said = _chain.say(res)
chk("「你还记得我闺女吗」不被答成「您还没告诉我您叫啥」",
    "您叫啥" not in said and "怎么称呼" not in said, "回：%s" % said[:50])

# 引用旧事时人称要转过来
ctx2 = {}
r = _chain.run("我闺女前天来看我了", ctx2)
ctx2.update(r.get("next_context") or {})
res = _chain.run("我闺女那边怎么样", ctx2)
said = _chain.say(res)
chk("引用时人称是「您」不是「我」", ("来看您" in said) or ("来看我" not in said),
    "回：%s" % said[:60])


# ── 四、不许抢 ──────────────────────────────────────────────────────
print()
print("=== 四、不许抢别人的活 ===")

res = _chain.run("我儿子出车祸了")
_k, src = _chain.kind(res)
chk("「我儿子出车祸了」不走家常层（那是急事）", src != "kin_ack",
    "实际 source=%s" % src)

res = _chain.run("我闺女昨天来看我，可我心里还是空")
elf = str(res.get("elf_say") or "")
chk("说了闺女又说心里空 → 小包接情绪，不接家常",
    bool(elf) and "声音都软" not in elf and "想起来就暖" not in elf,
    "小包：%s" % elf[:40])


# ── 五、两条安全断言 ────────────────────────────────────────────────
print()
print("=== 五、两条不许犯的错 ===")

# 「血糖高」不许被记成「糖尿病」——healthlog 文件头第一段就写着「不推断」，
# 而实现曾把两个并成一条，老人会听到「您有糖尿病」，那等于我们给他下了诊断。
res = _chain.run("大夫说我血糖高，让少吃甜的")
said = _chain.say(res)
chk("「血糖高」不被说成「糖尿病」（红线五：不下诊断）",
    "糖尿病" not in said and "血糖" in said, "回：%s" % said[:60])

# 喜事里带「就我一个」的，后半句是孤单，不能被只当喜事接
res = _chain.run("我孙子考上大学了，全家就我一个最高兴")
said = _chain.say(res)
elf = str(res.get("elf_say") or "")
chk("「全家就我一个最高兴」接住了孤单（不是只回「这可是件大事」）",
    "一个人乐" in said or "空" in elf or "一个人" in elf,
    "小智：%s ｜ 小包：%s" % (said[:40], elf[:40]))


print()
print("合计 %d 项，未通过 %d 项" % (PASS + FAIL, FAIL))
sys.exit(1 if FAIL else 0)
