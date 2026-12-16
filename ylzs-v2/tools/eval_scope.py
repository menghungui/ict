#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""记忆作用域的断言（2026-12-07，用户拍板「落成我们自己的版本」）

管的是：`ctx` 里每个键归哪一档，**只登记一次**，清退名单由它推导。

为什么要有这一套
----------------
原来 `daybreak._DROP` 是一个手写的 11 元素元组。漏一个就静默失效：
新增一个对话状态键、忘了往元组里加，它就跨天活着，症状是
「今天它又提起昨天那件事」，日志里一个字都没有。这与 D-69（四份归一化）、
D-43（变量名不存在）是同一个家族：**靠人眼维护的清单，迟早漏**。

四组：
  ① 表结构 —— 三档合法，长期事实与元信息该在的都在；
  ② 推导一致 —— `_DROP` 与 `session` 档一个不多一个不少，顺序也一致
     （顺序决定 `dropped` 列表的输出，断言钉住它）；
  ③ 行为 —— 跨天清 / 同天不清 / 三点内不清 / 首次只打戳 / 两类不该清的没被清；
     全部传**死入参**，不拿「现在」当输入（D-67 栽过：写死日期会过期）；
  ④ 漏登记可见 —— `unregistered()` 能报出，且 AST 扫全库的 ctx/nxt 键逐个比对。

用法：
    python tools/eval_scope.py
"""

import ast
import os
import pathlib
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
V2 = os.path.join(ROOT, "v2api")
sys.path.insert(0, V2)

import daybreak     # noqa: E402

N = [0]
BAD = []


def ok(cond, name, detail=""):
    N[0] += 1
    if cond:
        print("  OK  " + name)
    else:
        print("  FAIL " + name + ("   ← " + str(detail) if detail else ""))
        BAD.append(name)


def val(fn, *a, **kw):
    """调被测函数，异常不往上抛而变成一段字符串。

    为什么要这一层：行为断言若直接写 `ok(daybreak.roll(...)["new_day"], ...)`，
    一旦 roll 抛异常，整个脚本在第一句就崩、一条 FAIL 都不打，
    按「FAIL 数」判就会把「崩了」当「绿了」。**报全绿之前先证明脚本跑完了。**
    """
    try:
        return fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        return {"__err": "%s: %s" % (type(e).__name__, e)}


# ══════════════════════════════════════════════════════════════════
print("=== ① 表结构 ===")

scopes = val(lambda: daybreak.SCOPE)
ok(isinstance(scopes, dict) and len(scopes) > 10,
   "SCOPE 是一张表（%d 个键）" % (len(scopes) if isinstance(scopes, dict) else -1), scopes)

bad_val = sorted(k for k, v in daybreak.SCOPE.items() if v not in daybreak.VALID_SCOPES)
ok(not bad_val, "每一档都是 long／meta／session 之一", bad_val)

for k in ("hl", "kin", "social_name"):
    ok(daybreak.SCOPE.get(k) == "long", "长期事实 %s 登记为 long" % k, daybreak.SCOPE.get(k))

for k in ("day", "seen_at"):
    ok(daybreak.SCOPE.get(k) == "meta",
       "元信息 %s 登记为 meta（清了就每轮判一次换天）" % k, daybreak.SCOPE.get(k))

for k in ("session_id", "turn_n", "turn_index"):
    ok(daybreak.SCOPE.get(k) == "meta",
       "元信息 %s 登记为 meta（清了会话会断／句子轮换回绕）" % k, daybreak.SCOPE.get(k))

# ══════════════════════════════════════════════════════════════════
print("")
print("=== ② 推导一致（清退名单只有一份）===")

in_table = tuple(k for k, v in daybreak.SCOPE.items() if v == "session")


def table_matches_drop():
    """现算一遍表里的 session 档，与 `_DROP`（导入时算好的）比。"""
    now_t = tuple(k for k, v in daybreak.SCOPE.items() if v == "session")
    return tuple(daybreak.session_keys()) == now_t


ok(tuple(daybreak.session_keys()) == in_table,
   "session_keys() 与表里 session 档完全一致（含顺序）",
   (daybreak.session_keys(), in_table))

# 原来是 `== 11`（改前 _DROP 的键数）。这是**手抄的总数**，一加新键就红，
# 而且红得没道理 —— 新加的会话态键本来就该进 session 档。
# 改成下限：11 个一个不许掉（掉了就漏清，上下文越攒越多），上不封顶。
ok(len(in_table) >= 11,
   "session 档不少于 11 个键（原 _DROP 的 11 个一个不许掉）", len(in_table))

ok(daybreak.is_session("last_ask") and not daybreak.is_session("hl")
   and not daybreak.is_session("完全没登记的键"),
   "is_session：登记的 session 为真、long 为假、未登记的**不清**")

# ══════════════════════════════════════════════════════════════════
print("")
print("=== ③ 行为（全部传死入参，不拿「现在」当输入）===")

# 造三组时间：1 月 10 日 23:50 说过话，1 月 11 日 00:20 又说；另一种是隔了 8 小时。
D1 = "2026-01-10T23:50:00"
D2 = "2026-01-10T20:00:00"
D3 = "2026-01-10T12:00:00"
N1 = "2026-01-11T00:20:00"   # 跨自然日，间隔 0.5 小时
N2 = "2026-01-11T20:00:00"   # 跨自然日，间隔 24 小时

DIRTY = {
    "day": "2026-01-10",
    "seen_at": D1,
    # 11 个 session 键全部给上值 —— 只放一部分，就测不出「是不是每个都真被清了」
    "last_ask": "疼了几天了？",
    "pending_symptom": "肚子疼",
    "pending_question": "是一直疼还是一阵一阵？",
    "symp": {"part": "肚子"},
    "cc_rash": {"on": True},
    "cc_rash_step": 2,
    "cc_dev": {"step": 1},
    "elf_last": "早点睡",
    "elf_hist": ["早点睡"],
    "social_streak": 3,
    "belief_hold": "他说是胃寒",
    "hl": {"items": [{"k": "糖尿病"}]},
    "kin": {"items": [{"who": "闺女"}]},
    "social_name": "老张",
    "session_id": "s-1",
    "turn_n": 7,
    "turn_index": 7,
}


def fresh():
    import copy
    return copy.deepcopy(DIRTY)


c = fresh()
r = val(daybreak.roll, c, N1)
ok(isinstance(r, dict) and r.get("new_day") is False,
   "跨零点但只隔 0.5 小时 → 不当隔天", r)
ok(c.get("last_ask") == "疼了几天了？", "0.5 小时那次不清 last_ask", c.get("last_ask"))

c = fresh()
r = val(daybreak.roll, c, N2)
ok(isinstance(r, dict) and r.get("new_day") is True, "跨自然日且隔 24 小时 → 复位", r)
ok(len(r.get("dropped") or []) == 11, "清掉 11 个进行中的键", r.get("dropped"))
ok(daybreak.unregistered(c) == [], "复位之后仍然没有未登记的键", daybreak.unregistered(c))

for k in ("hl", "kin", "social_name"):
    ok(k in c, "长期事实 %s 跨天仍在" % k, k)
for k in ("session_id", "turn_n", "turn_index"):
    ok(k in c, "元信息 %s 跨天仍在（不许清）" % k, k)

ok(c.get("day_roll", {}).get("from") == "2026-01-10",
   "留了一张换天的条子（day_roll.from）", c.get("day_roll"))

c = {"day": "2026-01-10", "seen_at": D2, "last_ask": "问过了"}
r = val(daybreak.roll, c, "2026-01-10T21:00:00")
ok(r.get("new_day") is False and c.get("last_ask") == "问过了",
   "同一天内说话 → 什么都不清", r)

c = {}
r = val(daybreak.roll, c, N2)
ok(r.get("new_day") is False and c.get("day") == "2026-01-11" and c.get("seen_at") == N2,
   "第一次说话（没有日期）→ 只打戳，不清自己", (r, c))

ok(val(daybreak.roll, None, N2).get("new_day") is False, "ctx 不是 dict → 不抛、返回默认")
ok(val(daybreak.roll, fresh(), "不是时间").get("new_day") is False, "时间串解析不了 → 不抛")

# ══════════════════════════════════════════════════════════════════
print("")
print("=== ④ 漏登记可见（这条才是改这一轮的目的）===")

ok(daybreak.unregistered({"hl": 1, "last_ask": "x"}) == [],
   "都登记了 → 空列表")
ok(daybreak.unregistered({"hl": 1, "weird_key": 2}) == ["weird_key"],
   "出现没登记的键 → 当场报出来", daybreak.unregistered({"hl": 1, "weird_key": 2}))
ok(daybreak.unregistered(None) == [], "ctx 是 None → 空列表，不抛")

c = fresh()
c["新加的槽位"] = 1
r = val(daybreak.roll, c, N2)
ok(r.get("unregistered") == ["新加的槽位"],
   "roll 每轮体检：未登记键出现在返回值的 unregistered 里", r.get("unregistered"))
ok("新加的槽位" in c, "未登记的键**不清**（宁可多留，不许误清）", list(c))


# ══════════════════════════════════════════════════════════════════
print("")
print("=== ⑤ AST 扫全库：代码里出现的 ctx/nxt 键都在表里 ===")


def scan_keys():
    """扫 v2api 里 ctx["k"] / nxt.get("k") 这类写法，收集键名。

    只认名字里带 ctx 的宿主、以及 nxt。别的宿主（`c[...]` 签名配置、
    `old[...]` 检查结果）不是 ctx，扫进来全是噪声。

    为什么要「带 ctx」而不是只认 `ctx` 两个字：真实代码里有别名
    `nxt_ctx`（symp.py 摘挂起时用）、`ctx2`（main.py 重跑时用）。
    只认 `ctx` 会漏掉挂在别名上的键 —— 第一次跑就漏了
    `pending_symptom`／`pending_question` 两个，19 对 21。
    扫描器漏扫，等于这个检查本身有洞。
    """
    out = {}
    for p in sorted(pathlib.Path(V2).glob("*.py")):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            key = None
            host = None
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
                host = node.value.id
                sl = node.slice
                if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                    key = sl.value
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr in ("get", "pop", "setdefault")
                  and isinstance(node.func.value, ast.Name) and node.args):
                host = node.func.value.id
                a = node.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    key = a.value
            if key and host and (host == "nxt" or "ctx" in host):
                out.setdefault(key, set()).add(p.name)
    return out


def unknown_keys(scanned_map):
    """扫到的键里，有哪些没在表里登记。"""
    return sorted(k for k in scanned_map if k not in daybreak.SCOPE)


scanned = val(scan_keys)
# 判据不能只看 `isinstance(dict)`：val() 出错时返回的也是 dict（{"__err": ...}）。
# 第一次跑就是这样——扫描器抛了异常，却被当成「扫到 1 个键」，报的是假绿。
if isinstance(scanned, dict) and "__err" not in scanned:
    unknown = unknown_keys(scanned)
    print("  扫描到 %d 个不同的键：%s" % (len(scanned), "、".join(sorted(scanned))))
    ok(len(scanned) >= 15, "扫到的键数合理（≥15）", len(scanned))
    ok(not unknown,
       "全部已登记作用域",
       [(k, sorted(scanned[k])) for k in unknown])
else:
    ok(False, "扫描器本身能跑起来", scanned)


# ══════════════════════════════════════════════════════════════════
print("")
print("=== ⑥ 反证：把表改坏，上面的检查必须响 ===")
# 不做过反证的断言等于没写。这三条是就地改、改完复原，不碰文件。

_old_hl = daybreak.SCOPE.get("hl")
try:
    daybreak.SCOPE["hl"] = "session"     # 把长期事实误登记成「进行中」
    ok(table_matches_drop() is False,
       "反证① hl 被误登记成 session → 一致性检查立刻红")
finally:
    daybreak.SCOPE["hl"] = _old_hl
ok(table_matches_drop() is True, "反证①已复原，检查重新变绿")

_old_drop = daybreak._DROP
try:
    daybreak._DROP = tuple(k for k in _old_drop if k != "symp")   # 手写名单少一个
    ok(table_matches_drop() is False,
       "反证② 清退名单少一个键（symp）→ 一致性检查立刻红")
finally:
    daybreak._DROP = _old_drop

_old_ps = daybreak.SCOPE.pop("pending_symptom", None)
try:
    ok("pending_symptom" in unknown_keys(val(scan_keys)),
       "反证③ 键从表里拿掉 → 扫全库时被报成「未登记」")
finally:
    if _old_ps is not None:
        daybreak.SCOPE["pending_symptom"] = _old_ps
ok(not unknown_keys(val(scan_keys)), "反证③已复原，扫全库重新变绿")

print("")
print("记忆作用域：%d 项，失败 %d 项" % (N[0], len(BAD)))
sys.exit(0 if not BAD else 1)
