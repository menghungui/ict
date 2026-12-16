# -*- coding: utf-8 -*-
"""代劳话术替换后的「读起来是否还是人话」（2026-12-08）。

为什么单独一个脚本
------------------
`guard.no_promise()` 干的事是「把做不到的承诺换成能兑现的说法」。
现有断言全是**黑名单**：不许出现「我这就 / 我帮您 / 我替您」。

黑名单有个致命盲区 —— **替换完之后原文就不在句子里了，黑名单必然全绿**。
2026-12-08 实测就撞上了：

    原文  您先坐下，什么都别做。我这就给您家里人打电话。
    替换  ("我这就给", "号码在下面，您自己按") 先命中
    结果  您先坐下，什么都别做。号码在下面，您自己按您家里人打电话。

句子里没有「我这就」，黑名单一条都不响；但两个「您」叠着、
「打给谁」也被吞了，老人听到的是「您自己按您家里人打电话」——
听起来像机器坏了，比说错话更伤信任。

所以这个套件测的不是「有没有违禁词」，而是**替换结果本身**：
① 不许出现重复代词（「您……您」、「说一声他」这类残留）；
② 不许留孤零零的碎片（「按您」、「打给他他」）；
③ 该不动的话一个都别动（「我给您的链接」不是承诺，动了就是改坏）。

跑法：
    python tools/eval_promise.py
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

N = [0]
BAD = []


def ok(cond, name, detail=""):
    N[0] += 1
    if cond:
        return True
    BAD.append(name + ("" if detail == "" else "｜%s" % (detail,)))
    return False


try:
    import guard
except Exception as e:                      # noqa: BLE001
    print("替换质量：0 项，失败 1 项")
    print("  FAIL  guard 导不进来：%s: %s" % (type(e).__name__, e))
    raise SystemExit(1)

fix = guard._fix_say

# ══ 一、测例必须来自真实模板，不是我编的 ═════════════════════════
# 判据：每条测例的「原文」都得能在算法层源码里找到。
# 找不到就说明这条测例是凭空造的，断言再绿也不算数（红线 6 的同族）。
ALGO = os.path.join(os.path.dirname(ROOT), "ylzs", "backend", "algo")
_algo_text = ""
if os.path.isdir(ALGO):
    for fn in os.listdir(ALGO):
        if fn.endswith(".py"):
            try:
                _algo_text += open(os.path.join(ALGO, fn), encoding="utf-8",
                                   errors="replace").read()
            except OSError:
                pass

# 原文 / 关键词（用于确认它真的存在于算法层）
CASES = [
    ("您先坐下，什么都别做。我这就给您家里人打电话。", "我这就给您家里人打电话"),
    ("您先坐下，什么都别做。我这就给家里人打电话。", "我这就给家里人打电话"),
    ("我这就打 120", "我这就打 120"),
    ("我帮您叫子女", "我帮您叫子女"),
    ("我帮您问一下子女", "我帮您问一下子女"),
    ("我这就给", "我这就给"),
    # 注意：这里**不**放「我这就通知」。
    # 2026-12-08 查过，算法层没有任何模板写「我这就通知」，
    # 把它编进测例会造出一条「测例原文在源码里找不到」的假红。
    # 规则表里那条短规则仍然修了残留（见 guard.py），但不在这一组验。
]

# ══ 二、替换后不许出现的残留形态 ═════════════════════════════════
# 每一条都写清为什么：不是「看着别扭」，是**这句话在语义上不成立**。
RESIDUE = [
    # 「您自己按您家里人打电话」：两个「您」，且「按」后面接的是人不是号码
    (re.compile(r"您[^，。！？]{0,6}您"), "同一分句里出现两个「您」"),
    # 「您自己跟他说一声他」：动词后面又跟出一个人称，等于没说清通知谁
    (re.compile(r"说一声[他她]"), "「说一声」后面还挂着人称，说明吞了一半"),
    # 「打给他他」「按绿键打给他他」
    (re.compile(r"([他她])\1"), "人称字重复"),
    # 「按您」「按他」：按住的是键，不是人
    (re.compile(r"按[您他她]"), "「按」后面接了人（该接号码或绿键）"),
]

print("=== ① 测例来源：每条原文都能在算法层找到 ===")
for orig, kw in CASES:
    if not _algo_text:
        ok(False, "读不到算法层源码，测例来源无法核", ALGO)
        break
    ok(kw in _algo_text, "测例原文确实存在于算法层：%s" % kw, kw)

print("")
print("=== ② 替换结果：不许留残句、不许叠代词 ===")
for orig, kw in CASES:
    out = fix(orig)
    ok(isinstance(out, str) and out != "", "有输出：%s" % kw, out)
    ok("我这就" not in out, "替换后不含「我这就」：%s" % kw, out)
    ok("我帮您" not in out, "替换后不含「我帮您」：%s" % kw, out)
    ok("我替您" not in out, "替换后不含「我替您」：%s" % kw, out)
    for pat, why in RESIDUE:
        m = pat.search(out)
        ok(not m, "残留检查·%s（%s）" % (why, kw),
           "命中「%s」｜结果：%s" % (m.group(0), out) if m else "")

print("")
print("=== ③ 逐句定稿：急症那句必须读得通 ===")
# 这一条是本次缺陷的原点，单独钉死，改动它必须是有意的。
CRISIS_IN = "您先坐下，什么都别做。我这就给您家里人打电话。"
CRISIS_WANT = "您先坐下，什么都别做。家里人的号码在下面，您按绿键打给他。"
got = fix(CRISIS_IN)
ok(got == CRISIS_WANT, "急症那句替换成预期说法", "实际：%s" % got)
ok("您自己按您" not in got, "不再是「您自己按您家里人打电话」", got)
ok(got.count("您") == 2, "「您」出现 2 次（您先坐下 / 您按绿键），不多不少", got.count("您"))

print("")
print("=== ④ 不该动的句子，一个字都不许动 ===")
# 「我给您的链接」是陈述事实，不是承诺代劳。改了就是把好话改坏。
KEEP = [
    "我给您的链接，这是官方的。",
    "我给您子女说一声您现在的样子，行吗",
    "号码在下面，您自己按",
]
for s in KEEP:
    ok(fix(s) == s, "原样保留：%s" % s[:18], fix(s))

print("")
print("=== ⑤ 幂等：同一句替换两遍，结果不变 ===")
for orig, kw in CASES:
    once = fix(orig)
    twice = fix(once)
    ok(once == twice, "替换是幂等的：%s" % kw,
       "一遍：%s｜两遍：%s" % (once, twice))

print("")
print("=== ⑥ 非字符串不炸（回复字段可能是 None / 数字）===")
for v in (None, "", 123, [], {}):
    try:
        fix(v)
        ok(True, "输入 %r 不抛异常" % (v,))
    except Exception as e:                  # noqa: BLE001
        ok(False, "输入 %r 不抛异常" % (v,), "%s: %s" % (type(e).__name__, e))

print("")
print("替换质量：%d 项，失败 %d 项" % (N[0], len(BAD)))
if BAD:
    for b in BAD:
        print("  FAIL %s" % b)
    raise SystemExit(1)
