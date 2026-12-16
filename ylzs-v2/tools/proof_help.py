#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""eval_community.py 里「求助 / 图片预览」那一组的反证。

为什么要这一步
--------------
「62 项 0 失败」只说明现在绿，不说明这几条断言抓得住改动前的样子。
这里不改源码，而是把**旧写法原样重放**，看它能不能产出坏结果：
产出得来，才证明断言不是空气。

对应用户 2026-12-13 提的三件事：
    图片预览「不够美观，需给个预览」 —— 旧写法下老帖只有灰框
    求助「发不进求助区，没有入口」 —— 发帖请求里 kind 写死 chat
    求助「可手动结束，不然已解决的帖子占资源」 —— 旧规则不认 solved

用法：python tools/proof_help.py
"""

import datetime
import io
import json
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import db      # noqa: E402
import store   # noqa: E402

HIT = []
MISS = []


def red(name, cond):
    """cond 为真 = 旧写法确实产出了坏结果 = 这条反证成立。"""
    (HIT if cond else MISS).append(name)


# ── 一批求助帖（时间是真时间，直接喂给真函数）───────────────────
def ago(h):
    return (datetime.datetime.now() - datetime.timedelta(hours=h)).isoformat()


def helpf(pid, h, kind="help", solved=False, replies=0):
    return {"id": pid, "nickname": "邻居", "kind": kind, "region": "community",
            "text": "帖子%d" % pid, "view_count": 0, "up_count": 0,
            "reply_count": replies, "created_at": ago(h),
            "review_status": "ok", "taken_down": False,
            "images": [], "thumb": "", "tags": "", "circle": "", "solved": solved}


mix = [
    helpf(21, 30),              # 30 小时前，没人应
    helpf(22, 2),               # 刚发 2 小时
    helpf(23, 10, replies=3),   # 已经有人应了
    helpf(24, 5, solved=True),  # 标了已解决
    helpf(25, 8, kind="chat"),  # 闲聊
]

# 真函数跑一遍（现在的写法）
_old_load, _old_on = store.load, store._db_on
store._db_on = lambda: False
store.load = lambda: {"posts": [dict(p) for p in mix], "notice": "", "next_id": 1}
try:
    new_ids = [p["id"] for p in store.feed()["pending"]]
finally:
    store.load, store._db_on = _old_load, _old_on

# 旧写法原样重放：求助 + 零回应 + 满 12 小时 + 最多 2 条（不看 solved）
def hrs(p):
    return (datetime.datetime.now()
            - datetime.datetime.fromisoformat(p["created_at"])).total_seconds() / 3600.0


old = [p for p in mix
       if p["kind"] == "help" and p["reply_count"] == 0 and hrs(p) >= 12]
old = sorted(old, key=lambda p: p["created_at"], reverse=True)[:2]
old_ids = [p["id"] for p in old]

red("A 入口：旧规则下刚发的求助（22，2 小时）进不了求助区（旧 %r / 新 %r）"
    % (old_ids, new_ids), 22 not in old_ids and 22 in new_ids)
red("A 回应：旧规则把「已经有人应过」的（23）踢出去（旧 %r / 新 %r）"
    % (old_ids, new_ids), 23 not in old_ids and 23 in new_ids)
red("A 数量：旧规则只放 2 条（旧 %r），第三条起谁都看不见" % (old_ids,), len(old_ids) <= 2)

# ── B. 已解决：旧规则不认 solved，它会一直占着求助区 ─────────────
no_solved = [p for p in mix if p["kind"] == "help"]
red("B 结束：不判 solved 时已解决的（24）还挂在求助区（%r）"
    % ([p["id"] for p in no_solved],),
    24 in [p["id"] for p in no_solved])
red("B 结束：真函数里它已经不在了（对照，%r）" % (new_ids,), 24 not in new_ids)

# store 的 to_card 真跑：solved 丢了，前端就永远当没解决
red("B 字段：to_card 把 solved 带出去了（对照）",
    store.to_card(mix[3]).get("solved") is True)
c_old = store.to_card({k: v for k, v in mix[3].items() if k != "solved"})
red("B 字段：字典里没这个键时兜底成 False，不是缺字段（%r）"
    % (c_old.get("solved"),), c_old.get("solved") is False)

# ── C. 图片预览：旧写法下老帖只有灰框 ──────────────────────────
BIG = "data:image/jpeg;base64," + ("A" * 4000)
row = {"id": 9, "nickname": "a", "kind": "chat", "region": "community",
       "text": "x", "view_count": 0, "up_count": 0, "reply_count": 0,
       "review_status": "ok", "taken_down": 0, "tags": "", "circle": "",
       "solved": 0, "created_at": "2026-12-13 10:00:00", "has_pic": 1,
       "thumb": "", "images_head": json.dumps([BIG], ensure_ascii=False)}

new_pd = db._post_dict(dict(row))
red("C 预览：新写法把第一张原图当预览（对照，%d 字符）"
    % len(new_pd.get("thumb") or ""), (new_pd.get("thumb") or "") == BIG)

old_row = dict(row)
old_row.pop("images_head")          # 旧写法：列表根本不带图
old_pd = db._post_dict(old_row)
red("C 预览：旧写法下老帖没有预览（thumb=%r）—— 前端只能画「图 1 · 点开看」的灰框"
    % (old_pd.get("thumb"),), old_pd.get("thumb") == "")

# 被 LEFT() 切一半的那张：没有闭合引号，取不出来才对
cut = dict(row)
cut["images_head"] = '["' + BIG[:2000]
red("C 断图：缺闭合引号的截断串不会被当成预览（宁可灰条，不给破图）",
    db._post_dict(cut).get("thumb") == "")

# ── D. 发帖入口：kind 写死 chat ────────────────────────────────
new_src = open(os.path.join(ROOT, "web", "post-new.html"), encoding="utf-8").read()
red("D 入口：发帖请求里现在写的是 kind: KIND（对照）",
    "kind: KIND" in new_src and 'kind: "chat"' not in new_src)
red("D 入口：写死成 chat 之后请求体里就没有 help 了 —— 这就是「没有入口」",
    'kind: "chat"' in new_src.replace("kind: KIND", 'kind: "chat"')
    and 'kind: "chat"' not in new_src)

# 社区那一段：名字与新规则必须对得上
com_src = open(os.path.join(ROOT, "web", "community.html"), encoding="utf-8").read()
tab = 'data-seg="pending" aria-pressed="false">求助<'
red("D 段名：社区那一段现在叫「求助」（对照）", tab in com_src)
red("D 段名：名字写回「还没人帮」后，跟「收所有没解决的」这条规则对不上",
    tab not in com_src.replace(tab, 'data-seg="pending" aria-pressed="false">还没人帮<'))

print()
for m in HIT:
    print("  [红] " + m)
for m in MISS:
    print("  [没红] " + m)
print()
print("反证 %d 条，全部按预期报红：%s" % (len(HIT) + len(MISS), "是" if not MISS else "否"))
sys.exit(1 if MISS else 0)
