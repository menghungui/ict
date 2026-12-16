#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""跨天上下文断言（2026-12-05 晚，拍板③）

管的是「隔了一天再来，它还记得什么、又该忘掉什么」。
这一块以前一条断言都没有 —— 会话 TTL 24 小时，过期就整份没了，
而这件事在界面上**看不出来**：老人第二天来，它答得照样通顺，
只是他昨天交代的糖尿病、昨天说的闺女，一句都不剩了。

三组：
  ① 判据 —— daybreak.roll 的纯函数行为：跨天清什么、不跨天不清、半夜不清；
  ② 接线 —— main.chat 真的调了它（看 day_roll 条子，不看注释）；
  ③ 长记忆 —— 会话到期后，病与人还能被补回来；会话在时不许被老档盖掉。

用法：
    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/eval_day.py
"""

import os
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import daybreak   # noqa: E402
import kv         # noqa: E402
import main       # noqa: E402

# ── 为什么日期要算出来、不能写死（2026-12-07 栽的一次）──────────────
# 原来这里写的是 "2026-12-05"。12-05 当天跑全绿，12-07 再跑就红两条 ——
# 因为 daybreak 判的是「跨自然日」，而 chat() 用的是**真实的现在**。
# 写死的日期让断言变成了「今天必须是 12-05」，第二天就作废。
# 凡是拿「现在」当输入的断言，期望值都必须跟着现在算出来。
_TODAY = datetime.now()
D_TODAY = _TODAY.date().isoformat()
D_YESTERDAY = (_TODAY - timedelta(days=1)).date().isoformat()
# 同一天那条要「间隔 < 3 小时」，所以 seen_at 取十分钟前，不能取今天早上九点
# （下午跑的时候 09:00 到此刻已经超过 3 小时，会被判成换天）。
TS_AGO = (_TODAY - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S")
TS_YDAY = D_YESTERDAY + "T09:00:00"

N = [0]
BAD = []


def ok(cond, name, detail=""):
    N[0] += 1
    if cond:
        print("  OK   %s" % name)
    else:
        print("  FAIL %s%s" % (name, ("：" + str(detail)) if detail else ""))
        BAD.append(name)


def chat(sid, text):
    q = main.ChatIn()
    q.session_id = sid
    q.text = text
    return main.chat(q)


def said(r):
    rep = (r.get("replies") or [{}])[0]
    return (rep.get("final_text") or rep.get("text") or "").strip()


# 长记忆走内存这一路：本机没有 Redis，也不该为了跑断言去连线上。
# **这是有意的**，测的是判定逻辑，不是 Redis 通路（通路由 /api/v2/health
# 的 session_store 现场报，那不是断言能替的）。
kv._client = lambda: None  # noqa: E731


def fresh(sid, extra=None):
    """造一个干净的会话。"""
    kv.clear(sid)
    kv._MEM.pop(sid, None)
    kv._MEMKEEP.pop(sid, None)
    if extra:
        kv.set(sid, dict(extra))
    return sid


# ══════════════════════════════════════════════════════════════
# ① 判据：什么时候算换天
# ══════════════════════════════════════════════════════════════
print("=" * 78)
print("① 判据：跨自然日 且 间断 ≥ 3 小时才算换天")

# 头一次进来：没有日期 → 什么都不清（第一次就清自己的槽位是自残）
c = {"last_ask": "疼了几天了？", "symp": {"part": "肚子"}}
r = daybreak.roll(c, "2026-12-05T20:00:00")
ok(r["new_day"] is False and not r["dropped"],
   "头一次（ctx 里没有日期）什么都不清", r)
ok(c.get("last_ask") == "疼了几天了？" and c.get("day") == "2026-12-05",
   "头一次只打戳，不动原有内容", c)
ok(c.get("seen_at") == "2026-12-05T20:00:00", "头一次写上 seen_at", c.get("seen_at"))

# 同一天两次说话 → 不复位
c = {"day": "2026-12-05", "seen_at": "2026-12-05T09:00:00", "last_ask": "遛了多久？"}
r = daybreak.roll(c, "2026-12-05T20:00:00")
ok(r["new_day"] is False and c.get("last_ask") == "遛了多久？",
   "同一天的第二次说话不复位", r)

# 跨天 + 间隔 21 小时 → 复位
c = {"day": "2026-12-04", "seen_at": "2026-12-04T23:00:00",
     "last_ask": "疼了几天了？", "symp": {"part": "肚子"},
     "cc_rash_step": 2, "elf_last": "我记着呢",
     "hl": {"items": [{"k": "糖尿病"}]}, "kin": {"items": [{"who": "闺女"}]},
     "turn_index": 7, "turn_n": 12, "social_name": "小智"}
r = daybreak.roll(c, "2026-12-05T20:00:00")
ok(r["new_day"] is True, "跨天 + 21 小时间断 → 复位", r)
ok("last_ask" not in c, "清掉昨天的问句（它会把今天的问话压没）")
ok("symp" not in c, "清掉问到一半的症状槽位")
ok("cc_rash_step" not in c, "清掉隔代育儿的分步流程")
ok("elf_last" not in c, "清掉小包昨天最后那句")
ok(c.get("hl") and c.get("kin"), "病与人一个都没清", (c.get("hl"), c.get("kin")))
ok(int(c.get("turn_index") or 0) == 7,
   "轮次不清零（清成 0 会让句子轮换回绕到第一句）", c.get("turn_index"))
ok(c.get("day") == "2026-12-05", "日期更新到今天", c.get("day"))
ok(bool(c.get("day_roll")) and c["day_roll"].get("from") == "2026-12-04",
   "留一张换天条子（否则复位有没有跑根本看不出来）", c.get("day_roll"))
ok(c["day_roll"].get("gap_h") and c["day_roll"]["gap_h"] > 20,
   "条子上记着间断多少小时", c.get("day_roll"))

# 半夜连着说：跨了零点但只隔 30 分钟 → 不复位
c = {"day": "2026-12-04", "seen_at": "2026-12-04T23:50:00",
     "last_ask": "是不是心里堵得慌？"}
r = daybreak.roll(c, "2026-12-05T00:20:00")
ok(r["new_day"] is False, "23:50 说、00:20 又说 → 不算换天（间隔 0.5 小时）", r)
ok(c.get("last_ask") == "是不是心里堵得慌？",
   "半夜连着说，问诊槽位原样留着", c.get("last_ask"))

# 老 ctx 没有 seen_at：解析不出时间也照样复位
c = {"day": "2026-12-04", "last_ask": "疼了几天了？"}
r = daybreak.roll(c, "2026-12-05T20:00:00")
ok(r["new_day"] is True and "last_ask" not in c,
   "老数据没有 seen_at，也按换天处理（不能拿一句「可能的昨天」压今天）", r)

# 脏输入不许抛
for bad in (None, {}, "x", 0):
    try:
        daybreak.roll(bad, "2026-12-05T20:00:00")
        ok(True, "脏输入 %r 不抛异常" % (bad,))
    except Exception as e:  # noqa: BLE001
        ok(False, "脏输入 %r 不抛异常" % (bad,), e)

# stamp
n = {}
daybreak.stamp(n, "2026-12-05T20:00:00")
ok(n.get("day") == "2026-12-05" and n.get("seen_at"),
   "stamp 写下日期与时间戳（下一轮复位靠它）", n)
n2 = {}
daybreak.stamp(n2, "")
ok(n2 == {}, "stamp 遇到空时间不写假日期", n2)


# ══════════════════════════════════════════════════════════════
# ② 接线：main.chat 真的调了它
# ══════════════════════════════════════════════════════════════
print("=" * 78)
print("② 接线：走完整一轮，看 ctx 里有没有那张条子")

sid = fresh("ed-1", {
    "day": D_YESTERDAY, "seen_at": TS_YDAY,
    "last_ask": "疼了几天了？",
    "hl": {"items": [{"k": "糖尿病", "at": "2026-12-01"}]},
})
r = chat(sid, "我来看看")
nxt = r.get("next_context") or {}
ok(bool(nxt.get("day_roll")),
   "隔天第一句走完一轮，ctx 上留了换天条子（说明 main 调了 roll）",
   nxt.get("day_roll"))
ok(nxt.get("day") == D_TODAY, "下一轮的 ctx 日期是今天", nxt.get("day"))
ok(bool(nxt.get("seen_at")),
   "下一轮的 ctx 带着 seen_at（不写它，隔天的间隔就判不出来）", nxt.get("seen_at"))
ok(bool(nxt.get("hl")), "隔天第一句之后，糖尿病档案还在", nxt.get("hl"))
ok(said(r), "这一轮照样说得出话（复位不许把回答弄空）", said(r))

# 同一天连着说：不该产生条子
sid = fresh("ed-2", {"day": D_TODAY, "seen_at": TS_AGO})
r = chat(sid, "今天天气不错")
nxt = r.get("next_context") or {}
ok(not nxt.get("day_roll"), "同一天第二句，不产生换天条子", nxt.get("day_roll"))

# 复位后 last_ask 不许还是昨天那一句
sid = fresh("ed-3", {"day": D_YESTERDAY, "seen_at": TS_YDAY,
                     "last_ask": "疼了几天了？"})
r = chat(sid, "我闺女今天来看我了")
nxt = r.get("next_context") or {}
ok(nxt.get("last_ask") != "疼了几天了？",
   "换天之后，last_ask 不再挂着昨天那句", nxt.get("last_ask"))


# ══════════════════════════════════════════════════════════════
# ③ 长记忆：会话到期了，病与人还在
# ══════════════════════════════════════════════════════════════
print("=" * 78)
print("③ 长记忆：比会话活得久（30 天），但只存病与人")

sid = fresh("ed-lm")
kv.keep_long(sid, {
    "hl": {"items": [{"k": "糖尿病"}]},
    "kin": {"items": [{"who": "闺女", "rel": "女儿"}]},
    "social_name": "小智",
    "last_ask": "疼了几天了？",
    "symp": {"part": "肚子"},
})
d = kv.long_of(sid)
ok(d.get("hl") and d.get("kin"), "病与人存进去了", sorted(d))
ok("last_ask" not in d, "进行中的问话不进长记忆（它会压住下一次的第一句）")
ok("symp" not in d, "症状槽位不进长记忆")
ok("social_name" in kv._MEM_LONG or "social_name" in d,
   "他给它起的称呼算长期（叫惯了改不了口）", sorted(d))

# 空档不写：省得读回来是 {"hl": {}}，下游还得再判一次
sid2 = fresh("ed-lm2")
kv.keep_long(sid2, {"hl": {}, "kin": {}})
ok(kv.long_of(sid2) == {}, "空档案不写（写了就是假记忆）", kv.long_of(sid2))

# 会话整份没了（模拟 24 小时到期）→ 长记忆补回来
sid = fresh("ed-lm3")
kv.keep_long(sid, {"hl": {"items": [{"k": "高血压"}]}})
kv._MEM.pop(sid, None)          # 会话到期
ok(not kv.get(sid), "会话确实空了（模拟 TTL 到期）", kv.get(sid))
r = chat(sid, "我今天头有点晕")
nxt = r.get("next_context") or {}
ok(bool(nxt.get("hl")),
   "会话到期后再说一句，高血压档案被补回来了", nxt.get("hl"))

# 会话在时，老档不许盖新档
sid = fresh("ed-lm4")
kv.keep_long(sid, {"hl": {"items": [{"k": "高血压"}]}})
kv.set(sid, {"hl": {"items": [{"k": "糖尿病"}]}})
r = chat(sid, "我今天头有点晕")
nxt = r.get("next_context") or {}
_ks = [str(x.get("k")) for x in ((nxt.get("hl") or {}).get("items") or [])]
ok("糖尿病" in _ks, "会话里现成的档案优先，不被 30 天前的老档盖掉", _ks)


# ══════════════════════════════════════════════════════════════
print("=" * 78)
print("跨天上下文：%d 项，失败 %d 项" % (N[0], len(BAD)))
if BAD:
    for x in BAD:
        print("  ✗", x)
    sys.exit(1)
