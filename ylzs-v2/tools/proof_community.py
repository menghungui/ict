#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""eval_community.py 的反证：把修复前的写法照原样重放一遍，必须都报红。

为什么非要有这一步
------------------
「合计 21 项 0 失败」只证明现在绿，不证明这套断言**抓得住**那个 bug。
这里的做法是把旧代码那两行原样写出来（不是改回去），
看它们是不是真能产出「坏结果」——产得出来，才说明断言不是空气。

三条反证，对应 2026-12-12 用户真机撞见的两处：
    A. 列表：to_card 拿空 images 重算 pic_count → 1 变 0
    B. 详情：to_card 打包后不带 images → 详情页永远空
    C. 详情：pic_count=1 但 images 空 —— 这种「数字说有、画面没有」
       是最难发现的形态，用户看到的就是这个

用法：python tools/proof_community.py
"""

import io
import json
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import store          # noqa: E402
import db             # noqa: E402

PNG = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAg="
THUMB = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAQ="

HIT = []
MISS = []


def red(name, cond):
    """cond 为真 = 旧写法确实产出了坏结果 = 这条反证成立。"""
    (HIT if cond else MISS).append(name)


# A. 旧写法：pic_count 一律拿 images 现数
row = {"id": 202, "nickname": "我", "kind": "chat", "region": "community",
       "text": "通过\n听音乐", "view_count": 0, "up_count": 0, "reply_count": 0,
       "review_status": "ok", "taken_down": 0, "thumb": THUMB,
       "tags": "", "circle": "", "created_at": "2026-12-12 17:59:27",
       "has_pic": 1}                       # 列表查询只给这个
p = db._post_dict(row)                     # 上游算出 pic_count=1
old_pic = len([x for x in (p.get("images") or []) if isinstance(x, str)])   # ← 旧的那一行
red("A 列表：旧写法把 1 覆盖成 0（现在得 %r）" % (old_pic,), old_pic == 0)
red("A 列表：新写法守住 1（对照）", store.to_card(p).get("pic_count") == 1)

# B. 旧写法：详情只用 to_card 打包，不补 images
detail_row = dict(row)
detail_row["images"] = json.dumps([PNG], ensure_ascii=False)
detail_row.pop("has_pic")
p2 = db._post_dict(detail_row)              # 这一步 image 解析好了
old_out = store.to_card(p2)                 # ← 旧写法到头为止
red("B 详情：旧写法返回体里根本没有 images 字段", "images" not in old_out)

# B/C 用真函数再确认一次（假游标，不连库）
class _Cur(object):
    def __init__(self, r):
        self.r, self.sql, self.rowcount = r, "", 0
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, args=None): self.sql = " ".join(str(sql).split())
    def fetchone(self):
        if self.sql.startswith("SELECT * FROM posts"): return self.r
        if self.sql.startswith("SELECT COUNT(*)"): return {"n": 0}
        return None
    def fetchall(self): return []


class _Conn(object):
    def __init__(self, r): self.r = r
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def cursor(self): return _Cur(self.r)


old = db._conn
db._conn = lambda: _Conn(detail_row)
try:
    truth = db.get_post(202)
finally:
    db._conn = old

# C. 「数字说有、画面没有」——旧写法就是这个形态
red("C 详情：旧写法 pic_count=1 但 images 空（数字说有、画面没有）",
    old_out.get("pic_count") == 1 and not old_out.get("images"))
red("C 详情：新写法 images 有 1 张（对照）", len((truth or {}).get("images") or []) == 1)

print()
for m in HIT:
    print("  [红] " + m)
for m in MISS:
    print("  [没红] " + m)
print()
print("反证 %d 条，全部按预期报红：%s" % (len(HIT) + len(MISS), "是" if not MISS else "否"))
sys.exit(1 if MISS else 0)
