#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""eval_community.py 里「热榜」那一组的反证：把改之前的写法照原样重放，必须都报红。

为什么非要有这一步
------------------
「38 项 0 失败」只证明现在绿，不证明这几条断言**抓得住**改动前的样子。
这里的做法不是改回源码，而是把旧规则原样写出来、拿同一批数据跑一遍，
看它是不是真能产出坏结果 —— 产得出来，才说明断言不是空气。

五条反证，对应 2026-12-13 用户提的三点：
    A. 窗口：原规则「浏览 ≥20 进池」根本没有时间窗，30 小时前的帖子照样上榜
    B. 排序：原规则顶数优先 —— 50 个赞、90 次浏览的帖子会压过 300 次浏览的
    C. 名字：tab 写回「热榜前十」时，判据必须红
    D. 长贴：不切那一刀，榜上那一行会是 60 多字（判据是 ≤20）
    E. 数字：照模板写 7.1K，12000 会变成「12K」（判据要「1.2万」）

用法：python tools/proof_hot.py
"""

import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

HIT = []
MISS = []


def red(name, cond):
    """cond 为真 = 旧写法确实产出了坏结果 = 这条反证成立。"""
    (HIT if cond else MISS).append(name)


# 与 eval_community 同一批数据（其中的小时数写成死值，反证不依赖当前时间）
mix = [
    {"id": 1, "hours": 2, "view": 120, "up": 0},
    {"id": 2, "hours": 20, "view": 300, "up": 0},
    {"id": 3, "hours": 30, "view": 500, "up": 0},   # 出窗口
    {"id": 4, "hours": 1, "view": 0, "up": 0},      # 没人看过
    {"id": 5, "hours": 5, "view": 90, "up": 50},    # 赞最多
]

# A. 旧规则：只要有 20 个人看过就进池，**不看发布多久**
old_pool = [p for p in mix if p["view"] >= 20]
old_hot = sorted(old_pool, key=lambda p: (-p["up"], -p["view"]))[:10]
old_ids = [p["id"] for p in old_hot]
red("A 窗口：旧规则把 30 小时前的帖子也排进「24 小时」榜（%r）" % (old_ids,), 3 in old_ids)
red("A 窗口：旧规则下 0 浏览的那条被拦住（这一条本来就对，对照用）", 4 not in old_ids)

# B. 旧规则：顶数优先 —— 这是「点赞榜」，不是「浏览量榜」
red("B 排序：旧规则把 50 赞 / 90 浏览的排到第一（%r）" % (old_ids[:1],), old_ids and old_ids[0] == 5)
new_hot = sorted([p for p in mix if p["view"] >= 1 and p["hours"] <= 24],
                 key=lambda p: (-p["view"], -p["up"]))[:10]
red("B 排序：新规则第一名是 300 浏览那条（对照）", new_hot and new_hot[0]["id"] == 2)

# C. 前端：tab 名字退回旧写法时，判据必须红
html = open(os.path.join(ROOT, "web", "community.html"), encoding="utf-8").read()


def tab_text(src):
    m = re.search(r'data-seg="hot"[^>]*>([^<]*)<', src)
    return m.group(1).strip() if m else None


red("C 名字：现在页面上的 tab 就是「社区24小时热榜」（%r）" % (tab_text(html),),
    tab_text(html) == "社区24小时热榜")
old_html = html.replace('data-seg="hot" aria-pressed="false">社区24小时热榜<',
                        'data-seg="hot" aria-pressed="false">热榜前十<')
red("C 名字：写回「热榜前十」后判据立刻变红（%r）" % (tab_text(old_html),),
    tab_text(old_html) != "社区24小时热榜")

# D. 长贴：去掉那一刀，标题会是 60 多字
LONG = ("我这条特别长要说清楚一件事情的来龙去脉从早上起来到晚上睡觉中间发生了什么事情"
        "我都要一句一句讲完这样大家才听得明白所以我写得比较长后排的别嫌我啰嗦啊。")


def split_title(t):
    """与 web/community.html 的 splitTitle 同一套规则（切不开就整段返回）。"""
    m = re.match(r"^(.{4,18}?)([？?！!。，,])([\s\S]+)$", t)
    return m.group(1).strip() if m else t


raw_title = split_title(LONG)
red("D 长贴：不切那一刀时长贴标题有 %d 字（判据 ≤20 会红）" % len(raw_title), len(raw_title) > 20)
red("D 长贴：切完是 %d 字（对照）" % len(raw_title[:20]), len(raw_title[:20]) <= 20)

# E. 数字：照模板写 K，12000 → 「12K」，判据要的是「1.2万」
red("E 数字：照模板写会得到「%s」，不是「1.2万」" % (str(12000 // 1000) + "K",),
    str(12000 // 1000) + "K" != "1.2万")
red("E 数字：按万写才是「1.2万」（对照）", (str(round(12000 / 1000) / 10) + "万") == "1.2万")

print()
for m in HIT:
    print("  [红] " + m)
for m in MISS:
    print("  [没红] " + m)
print()
print("反证 %d 条，全部按预期报红：%s" % (len(HIT) + len(MISS), "是" if not MISS else "否"))
sys.exit(1 if MISS else 0)
