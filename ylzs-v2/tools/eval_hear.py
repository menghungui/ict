# -*- coding: utf-8 -*-
"""「没听清 / 听不懂」这条链路的评测（2026-12-02）。

## 为什么单独一套

起因是养老院实地观察：6 位长者里 **3 位需要重复 2~3 遍**才能理解大部分意思。
回来一量，系统当时对这四句 ——「你说啥」「我没听懂」「我没听清」「你再说一遍」
—— **全部落兜底**，回的是「嗯，您慢慢说，我不催」。
他在说没听懂，我们在说「你慢慢讲」。

为什么不能塞进 `eval_social`：那条链路只跑 `orchestrator + guard`，
**没有症状层，也不写 `last_ask`** —— 而「重说上一句」全靠 `last_ask`。
放进去测，测到的永远是「二选一」那一版，看不出一段式和二段式的区别。

用 `tools/_chain.py`（完整链路，与 main.py 同序）。

跑法：
    PYTHONPATH="tools/_fakestack" YLZS_ALGO="D:/ylzs/backend/algo" \
        python tools/eval_hear.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, os.environ.get("YLZS_ALGO") or r"D:/ylzs/backend/algo")

import _chain      # noqa: E402
import guard       # noqa: E402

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


def one(text, ctx=None):
    res = _chain.run(text, ctx or {"turn_index": 0})
    return res, _chain.say(res), _chain.kind(res)


def kind_of(text):
    import social
    h = social.inspect(text, None, {}) or {}
    return str(h.get("kind") or "")


print("=== ① 元指令必须被认出来（原来四句全落兜底）===")
META = ["你说啥", "我没听懂", "我没听清", "你再说一遍", "啥意思啊",
        "听不明白", "再说一次", "没听明白"]
for t in META:
    k = kind_of(t)
    chk("「%s」→ %s" % (t, k or "（没命中）"), k == "cant_hear", "实际命中 %s" % (k or "-"))

print("\n=== ② 不许抢走「问某个东西是什么」===")
# 老人问物件一律用「是什么意思」，抱怨没听懂才用「啥意思」。
# 这是实测出来的区分：第一版把「什么意思」也收进来，
# 「按键是什么意思」被抢成「我没说明白」，eval_social 当场报红。
NOT_META = [
    ("按键是什么意思", "keys"),
    ("这个键是干什么的", "keys"),
    ("这药什么意思", None),
    ("菜单什么意思", None),
    ("大夫叫我少吃盐", None),
    ("孩子说啥了", None),
]
for t, want in NOT_META:
    k = kind_of(t)
    ok = (k != "cant_hear") if want is None else (k == want)
    chk("「%s」不该走重说（实际 %s）" % (t, k or "-"), ok)

print("\n=== ③ 说的是耳朵本身，不是没接到我们 ===")
for t in ["我耳朵听不清", "我耳背，听不见"]:
    k = kind_of(t)
    chk("「%s」不该走重说（实际 %s）" % (t, k or "-"), k != "cant_hear")

print("\n=== ④ 第一次：把上一句缩短重说，不是原样复读 ===")
r1 = _chain.run("我这两天老是头晕", {"turn_index": 0})
prev = _chain.say(r1)
c2 = dict(r1.get("next_context") or {})
c2["turn_index"] = 1
r2, said2, k2 = one("你说啥", c2)
# 上一句里最后那个问句（「是天旋地转那种转，还是头发昏、发沉？」）
chk("重说时带上了上一句的内容",
    any(w in said2 for w in ("转圈", "头昏", "发沉", "天旋地转")),
    "重说 = " + said2.replace("\n", " / "))
chk("明确承认是自己说得绕", "我慢点" in said2, said2.replace("\n", " / "))
chk("不是在接着问下一个症状（没被症状层抢走）", k2[0] != "health",
    "kind=%s" % (k2[0],))
chk("比上一句短", len(said2) <= len(prev) + 12,
    "上一句 %d 字 / 重说 %d 字" % (len(prev), len(said2)))

print("\n=== ⑤ 第二次：不再复述，降维成二选一 ===")
c3 = dict(r2.get("next_context") or {})
c3["turn_index"] = 2
r3, said3, _ = one("还是没听懂", c3)
chk("第二次不再念上一句", "天旋地转" not in said3, said3.replace("\n", " / "))
chk("降成二选一", ("还是" in said3 or "就说一样" in said3), said3.replace("\n", " / "))

print("\n=== ⑥ 选项必须点得动 ===")
import social as _S
_rule = None
for _r in _S.RULES:
    if _r.get("kind") == "cant_hear":
        _rule = _r
        break
_opts = list((_rule or {}).get("options") or [])
chk("这条规则有给选项", bool(_opts), "options=%s" % (_opts,))
for _o in _opts:
    # 老人点了选项，必须接得住 —— 原来写的「有事儿要办」点下去落兜底，
    # 等于给了按钮按了没反应。eval_social 有一组专门查这个。
    _res, _said, _ = one(_o)
    # 判据用 guard.is_fallback()（结构判：kind=chat + priority<=10），
    # **不比对文案、也不看自己编的字段** —— 我第一版这里写成
    # `reply.get("_fb")`，那个字段根本不存在，永远 False，
    # 于是这组断言永远是绿的。这和 D-30 是同一个毛病：失效时全绿。
    chk("选项「%s」点得动（→ %s）" % (_o, _chain.kind(_res)[0]),
        not guard.is_fallback((_res.get("replies") or [{}])[0]),
        _said.replace("\n", " / ")[:30])

print("\n=== ⑦ 上一轮是兜底句时，不许把兜底句再念一遍 ===")
# 没有上文（新会话）时 last_ask 是空的，这时只能走二选一。
r0, said0, _ = one("你说啥", {"turn_index": 0})
chk("没有上文时走二选一，不复述空气",
    "我慢点" not in said0 and len(said0) > 8, said0.replace("\n", " / "))

print("\n合计 %d 项，未通过 %d 项" % (PASS + FAIL, FAIL))
sys.exit(1 if FAIL else 0)
