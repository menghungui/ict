#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 社区帖子（图、列表小图、详情打包）逐项评测

为什么单独一套（2026-12-12）
--------------------------
用户真机发了一条带图的帖子，回到社区看不见图，点进详情也看不见，
于是怀疑「图根本没发上去」。实测：**图存住了**（详情接口回 pic_count=1），
两处出口各丢一样东西：

    ① v2api/db.py 的 get_post 用 store.to_card 重新打了个包，
       to_card 是给**列表**用的统一出口，它只认 images 算个数、不往外带数组，
       于是详情页（post.html 靠 d.images 画图）永远是空的；
    ② db.feed 的列表查询根本不 select images（故意的，省流量），
       只给 has_pic 算好的 pic_count；to_card 又拿空 images 重算一遍，
       把 1 覆盖成 0 —— 列表上「有图」的标永远不出现。

这两条都属于「返回体漏字段」：不报错、不 500、页面看着正常，
只有真机发一次带图的帖才看得见。所以在这一层钉死。

口径：纯函数 + 假游标（不连数据库），跑得动、可重复；
      真机那一遍另算，见 2026-12-12 线上复测记录。
用法：python tools/eval_community.py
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

PASS = []
FAIL = []


def ok(cond, msg):
    (PASS if cond else FAIL).append(msg)


# ── 假游标 / 假连接：只为跑真函数 get_post，不碰真库 ─────────────
class _Cur(object):
    def __init__(self, row):
        self.row = row
        self.sql = ""
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=None):
        self.sql = " ".join(str(sql).split())

    def fetchone(self):
        if self.sql.startswith("SELECT * FROM posts"):
            return self.row
        if self.sql.startswith("SELECT COUNT(*)"):
            return {"n": 0}
        return None

    def fetchall(self):
        return []


class _Conn(object):
    def __init__(self, row):
        self.row = row

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return _Cur(self.row)


def row_full(**kw):
    """一行 posts 记录（DictCursor 拿到的就是 dict，_post_dict 里 dict(row) 直接可用）。"""
    base = {
        "id": 202, "nickname": "我", "kind": "chat", "region": "community",
        "text": "通过\n听音乐", "view_count": 0, "up_count": 0, "reply_count": 0,
        "review_status": "ok", "taken_down": 0,
        "images": json.dumps([PNG], ensure_ascii=False), "thumb": THUMB,
        "tags": "", "circle": "", "created_at": "2026-12-12 17:59:27",
    }
    base.update(kw)
    return base


def get_post_with(row):
    old = db._conn
    db._conn = lambda: _Conn(row)
    try:
        return db.get_post(202)
    finally:
        db._conn = old


# ── 一、详情：图本体必须带出来 ────────────────────────────────
d = get_post_with(row_full())
ok(d is not None, "详情接口能拿到这条帖子")
ok(d and "images" in d, "详情返回体里有 images 这个字段（不是缺字段）")
ok(d and len(d.get("images") or []) == 1, "详情带回来 1 张图本体")
ok(d and (d.get("images") or [""])[0].startswith("data:image/"),
   "带回来的是 data:image/ 开头的真图，不是占位串")
ok(d and d.get("pic_count") == 1, "详情的 pic_count 与 images 张数一致（不是 1 配 0 张）")
ok(d and d.get("thumb") == THUMB, "详情也带小图（回列表时不用再请求）")

# 无图的帖子：images 必须是空列表，不能是 None / 缺字段
d0 = get_post_with(row_full(images=None, thumb=None))
ok(d0 is not None and d0.get("images") == [], "没图的帖子，详情里 images 是空列表（不是 null）")
ok(d0 is not None and d0.get("pic_count") == 0, "没图的帖子，pic_count 是 0")

# 脏数据：images 列存了坏 JSON，详情页不许整页 500
d1 = get_post_with(row_full(images="{不是 JSON", thumb=None))
ok(d1 is not None and d1.get("images") == [], "images 列是坏数据时当「没有图」，不抛错")

# ── 二、列表：只给张数 + 一张小图，不给图本体 ──────────────────
list_row = row_full()
list_row["has_pic"] = 1
list_row.pop("images", None)          # 列表查询就是不 select images
card = store.to_card(db._post_dict(list_row))
ok(card.get("pic_count") == 1,
   "列表卡片的 pic_count 用上游 has_pic 算的 1，不被空 images 覆盖成 0（现值 %r）"
   % (card.get("pic_count"),))
ok(card.get("thumb") == THUMB, "列表卡片带小图（社区里才看得见图）")
ok("images" not in card, "列表卡片不带图本体（一屏十条不能几十 MB）")

# 上游没算过 pic_count 时，才自己数（JSON 文件那一路就是这种）
raw = {"id": 7, "nickname": "刘凤", "text": "拿药", "kind": "chat", "region": "community",
       "view_count": 0, "up_count": 0, "reply_count": 0, "created_at": "2026-12-11 10:00:00",
       "images": [PNG, PNG]}
c2 = store.to_card(raw)
ok(c2.get("pic_count") == 2, "没有上游 pic_count 时，自己按 images 数（%r）" % (c2.get("pic_count"),))
ok(c2.get("thumb") == "", "没传小图时 thumb 是空串，不是 None（前端不用再判空）")

# ── 二·B 体积闸：一条大图不许拖死首页（2026-12-13 线上现抓）────────
# 用户报「社区显示连不上了，帖子全消失」。真因不是网：线上 feed 返回 461KB、
# 实测耗时 21–30 秒，卡在 nginx 的 proxy_read_timeout 30s 上，前端等到超时就
# 打出一句「这会儿连不上」。撑大它的是 id 202 一条：thumb 224KB，
# 而 hot 和 latest 里各出现一次 —— 一条历史数据把首页拖死。
# 根子是「老帖没小图 → 拿原图顶」。断言四件，缺一件都只修一半：
#   ① 大图不进列表（MySQL 路）；
#   ② 大图不进列表（JSON 文件路）—— 两条路各写一份，漏一边只生效一半；
#   ③ 一条大图帖的 JSON 不许超过 8KB（看结果，不只看有没有）；
#   ④ 小图照常带 —— 闸不能把预览一起砍掉，那是把上一个需求又撤了。
BIG = "data:image/jpeg;base64," + ("A" * 300000)      # 约 300KB，线上那条是 224KB
SMALL = "data:image/jpeg;base64," + ("B" * 7000)      # 约 7KB，真实小图的大小

big_row = row_full(thumb=BIG)
big_row["has_pic"] = 1
big_row.pop("images", None)          # 列表查询不 select images
big_card = store.to_card(db._post_dict(big_row))
ok(big_card.get("thumb") == "",
   "300KB 那种大图不当预览（MySQL 路回空串，前端画灰框）")
ok(len(json.dumps(big_card, ensure_ascii=False)) < 8000,
   "一条大图帖在列表里不超过 8KB（现值 %d B）"
   % len(json.dumps(big_card, ensure_ascii=False)))

big_raw = {"id": 900, "nickname": "我", "text": "发了一张图", "kind": "chat",
           "region": "community", "view_count": 1, "up_count": 0, "reply_count": 0,
           "created_at": "2026-12-13 10:00:00", "images": [], "thumb": BIG}
ok(store.to_card(big_raw).get("thumb") == "",
   "JSON 文件路也拦（两条存储路径各写一份，漏一边就只生效一半）")

small_row = row_full(thumb=SMALL)
small_row["has_pic"] = 1
small_row.pop("images", None)
ok(store.to_card(db._post_dict(small_row)).get("thumb") == SMALL,
   "7KB 的小图照常带（闸只砍大图，不砍预览）")

# 老帖从 images 前 24KB 里抠第一张：抠不全的不许当预览 ——
# 截断的 base64 画出来是半张破图，比灰框更像「手机坏了」。
cut_row = row_full(thumb=None)
cut_row["has_pic"] = 1
cut_row.pop("images", None)
cut_row["images_head"] = BIG[:24000]
ok(db._post_dict(cut_row).get("thumb") == "",
   "被 LEFT() 截断的老图不当预览（引号不闭合就当取不到）")

# ── 三、详情行的 _post_dict 与列表行分得开 ────────────────────
ok(db._post_dict(row_full()).get("images") != [], "SELECT * 那一行（详情）images 解析成数组")
list_row2 = row_full()
list_row2["has_pic"] = 1
list_row2.pop("images")
pd = db._post_dict(list_row2)
ok(pd.get("images") == [], "列表那一行 images 一律清空（省流量这条不能被绕过）")
ok("has_pic" not in pd, "has_pic 是中间量，不往返回体里漏")

# ── 四、前后端字段名要对得上 ──────────────────────────────────
web = os.path.join(ROOT, "web")
post_src = open(os.path.join(web, "post.html"), encoding="utf-8").read()
ok("d.images" in post_src, "详情页画的是 d.images（后端不改名字，前端就不用改）")
new_src = open(os.path.join(web, "post-new.html"), encoding="utf-8").read()
ok("thumb:" in new_src, "发帖页把 thumb 一起发出去（不发，列表永远没小图）")
com_src = open(os.path.join(web, "community.html"), encoding="utf-8").read()
ok("p.thumb" in com_src, "社区页读 p.thumb 画缩略图")
ok(".pthumb" in com_src, "社区页有 .pthumb 这一档样式")

# ── 五、社区24小时热榜（2026-12-13）──────────────────────────
# 用户原话：「热榜前十按浏览量的进行排榜，名称改成社区24小时热榜；
# 考虑到有些人爱发长贴，此榜单参考 [榜单模板] 排序，点击对应的标题行再进行帖子的展开」。
# 规则是纯函数，能离线跑全：
#   ① 窗口真是 24 小时（名字里写着 24 小时，实现放宽成三天就是两套话）
#   ② 按**浏览量**排，不是按赞（原来是顶数优先，那是「点赞榜」）
#   ③ 至少有人看过（0 浏览不算热）
#   ④ 最多 10 条；被举报的、别的小区的都不进
#   ⑤ store.py 与 db.py 两条存储路径必须给出同一个榜
import datetime   # noqa: E402


def ago(h):
    return (datetime.datetime.now() - datetime.timedelta(hours=h)).strftime("%Y-%m-%d %H:%M:%S")


def mk(pid, h, views, ups=0, region="community", kind="chat", st="ok"):
    return {"id": pid, "nickname": "邻居", "kind": kind, "region": region,
            "text": "帖子%d" % pid, "view_count": views, "up_count": ups,
            "reply_count": 0, "created_at": ago(h), "review_status": st,
            "taken_down": False, "images": [], "thumb": "", "tags": "", "circle": ""}


_old_load = store.load
_old_db_on = store._db_on


def store_feed(posts, level="community"):
    store._db_on = lambda: False
    store.load = lambda: {"posts": posts, "notice": "", "next_id": 1}
    try:
        return store.feed(level)
    finally:
        store.load = _old_load
        store._db_on = _old_db_on


class _RowsCur(object):
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, *a, **k):
        pass

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return None


class _RowsConn(object):
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return _RowsCur(self.rows)


def db_feed(rows, level="community"):
    old = db._conn
    db._conn = lambda: _RowsConn(rows)
    try:
        return db.feed(level)
    finally:
        db._conn = old


mix = [
    mk(1, 2, 120),          # 2 小时前，120 人看过
    mk(2, 20, 300),         # 20 小时前，300 人看过
    mk(3, 30, 500),         # 30 小时前 —— 出了 24 小时窗口
    mk(4, 1, 0),            # 刚发、没人看过
    mk(5, 5, 90, ups=50),   # 赞最多，但浏览只有 90
]
f = store_feed(mix)
ids = [p["id"] for p in f["hot"]]
ok(ids == [2, 1, 5], "榜按浏览量从多到少：300 > 120 > 90（实 %r）" % (ids,))
ok(3 not in ids, "30 小时前发的帖子不进「24 小时」榜（窗口不许偷偷放宽）")
ok(4 not in ids, "0 人看过的不进榜（没人看过的不叫热）")
ok(ids and ids[0] == 2, "第一名是浏览最多的，不是赞最多的（第 5 条 50 个赞也没抢到第一）")

many = [mk(100 + i, 1, 100 + i) for i in range(12)]
f2 = store_feed(many)
ok(len(f2["hot"]) == 10, "给 12 条只上榜 10 条（实 %d 条）" % len(f2["hot"]))
ok(f2["hot"] and f2["hot"][0]["id"] == 111, "第 1 名仍是浏览最多的那条（111）")

f3 = store_feed([mk(7, 1, 999, st="pending"), mk(8, 1, 10)])
ok([p["id"] for p in f3["hot"]] == [8], "被举报成 pending 的不进榜（浏览再高也不进）")

f4 = store_feed([mk(9, 1, 50, region="city"), mk(10, 1, 40)])
ok([p["id"] for p in f4["hot"]] == [10], "本小区视图只收 community 的帖子")
f5 = store_feed([mk(9, 1, 50, region="city"), mk(10, 1, 40)], level="city")
ok([p["id"] for p in f5["hot"]] == [9, 10], "放大到全城时 city 的帖子也进榜")

# 两条存储路径必须给出同一个榜 —— 只改一处的错最隐蔽：
# 线上走 db，测试走 store，改一处两边都「看起来对」。
r1 = store_feed(mix)["hot"]
r2 = db_feed([dict(p) for p in mix])["hot"]
ok([p["id"] for p in r1] == [p["id"] for p in r2],
   "store.feed 与 db.feed 排出同一个榜（%r vs %r）"
   % ([p["id"] for p in r1], [p["id"] for p in r2]))

# 前端：榜单是 .hotrow 排行，不再是 .pcard 卡片
ok("function hotRow" in com_src, "社区页有 hotRow（一行一条的排行）")
ok("hotlist" in com_src, "榜单容器 .hotlist 在")
ok("function bignum" in com_src, "上万写成「万」，不写 K")
ok("社区24小时热榜" in com_src, "tab 上写的就是「社区24小时热榜」")
# 「页面上不许再有」要剥掉注释再查 —— 注释里本来就写着用户的原文与「已删掉 .rank」的说明，
# 拿裸字符串查会永远红（2026-12-12 把注释当页面文字，同一个坑）。
import re as _re   # noqa: E402
com_bare = _re.sub(r"<!--.*?-->", "", com_src, flags=_re.S)
com_bare = _re.sub(r"/\*.*?\*/", "", com_bare, flags=_re.S)
ok("热榜前十" not in com_bare, "页面上不再有「热榜前十」（注释里留的原文不算）")
ok(".rank" not in com_bare, "旧的名次圆牌样式与调用都清掉了（不留死代码）")
ok("text-overflow: ellipsis" in com_src.split(".hott")[1][:300]
   if ".hott" in com_src else False,
   "长标题在榜上只占一行（省略号那一档挂在 .hott 上）")

# ── 六、求助：入口、可结束、区里只留没解决的（2026-12-13）─────────
# 用户原话：「我们有求助贴，但我们无法发进求助区域中，没有入口，请补上」
#          「求助贴需要可手动结束，不然已解决的帖子就占资源了」
#          「图片需给个预览，现在不够美观」
# 三件事各钉几条，重点是「名称与实现一致」：
#   段名叫「求助」，里面就不能只剩「零回应 + 满 12 小时」那一种；
#   能标「已解决」，标完就必须从这一段出去（不能只在卡片上换个字），
#   但仍留在「最新」里 —— 事办完了不等于这条该消失。

# ① 老帖预览：列表行没 thumb，SQL 多带了 images 的前 600KB
# 用一张「像真图」的长串（>2000 字符）：真实的一张 1200px 图压缩后
# 光 base64 就有几十万字符，拿 80 字符的假串测，测不出任何东西。
BIG = "data:image/jpeg;base64," + ("A" * 4000)
old_row = list_row2.copy()
old_row.pop("thumb", None)                       # 老帖：这一列是空的
old_row["images_head"] = json.dumps([BIG, THUMB], ensure_ascii=False)
old_pd = db._post_dict(dict(old_row))
ok(old_pd.get("thumb") == BIG,
   "老帖没存小图时，用第一张原图当预览（实 %r）" % (old_pd.get("thumb") or "")[:32])
ok("images_head" not in old_pd, "images_head 是中间量，不往返回体里漏（跟 has_pic 一样）")

# 被 LEFT() 切了一半的那张：没有闭合引号 → 不许当预览（半张破图比灰条更糟）
cut = old_row.copy()
cut["images_head"] = '["' + BIG[:2000]      # 故意少一个闭合引号
ok(db._post_dict(cut).get("thumb") == "",
   "被截断的半张图不拿来当预览（宁可没有预览，也不给破图）")

# 有 thumb 的行不许再被 images_head 盖掉
keep = list_row2.copy()
keep["images_head"] = json.dumps([PNG], ensure_ascii=False)
ok(db._post_dict(keep).get("thumb") == THUMB, "已经有小图的行，小图不被原图覆盖")


# ② 求助区的规则（两条存储路径都要一样）
def helpf(pid, h, kind="help", solved=False, replies=0, region="community"):
    p = mk(pid, h, 0, region=region, kind=kind)
    p["solved"] = solved
    p["reply_count"] = replies
    return p


mix_h = [
    helpf(21, 30),                 # 30 小时前，没人回应 —— 老规则也收
    helpf(22, 2),                  # 刚发 2 小时 —— 老规则要等满 12 小时，收不到
    helpf(23, 10, replies=3),      # 已经有人应了 —— 老规则按「零回应」把它踢出去
    helpf(24, 5, solved=True),     # 自己标了已解决 —— 必须出区
    helpf(25, 8, kind="chat"),     # 闲聊，不是求助
]
fh = store_feed(mix_h)
ids_h = [p["id"] for p in fh["pending"]]
ok(22 in ids_h, "刚发的求助立刻进「求助」区（不再等满 12 小时）")
ok(23 in ids_h, "已经有人应过的求助仍在区里（有人应一句 ≠ 事办完了）")
ok(24 not in ids_h, "标了「已解决」的退出求助区（不然它一直占着位置）")
ok(25 not in ids_h, "闲聊不进求助区（只看 kind=help）")
ok(ids_h and ids_h[0] == 21, "挂得最久的排最前（30 小时那条第一，实 %r）" % (ids_h,))

# 上限 10 条，别让这一段变成第二个「最新」
many_h = [helpf(200 + i, 1 + i) for i in range(15)]
ok(len(store_feed(many_h)["pending"]) == 10,
   "求助区最多 10 条（实 %d 条）" % len(store_feed(many_h)["pending"]))

# 已解决的求助仍在「最新」里，只是带 solved 标记
fh2 = store_feed(mix_h)
in_latest = [p for p in fh2["latest"] if p["id"] == 24]
ok(in_latest and in_latest[0].get("solved") is True,
   "已解决的求助仍在「最新」里，并带着 solved=true（不是整条消失）")

# store 与 db 必须给出同一段
h1 = store_feed(mix_h)["pending"]
h2 = db_feed([dict(p) for p in mix_h])["pending"]
ok([p["id"] for p in h1] == [p["id"] for p in h2],
   "store.feed 与 db.feed 排出同一个求助区（%r vs %r）"
   % ([p["id"] for p in h1], [p["id"] for p in h2]))

# ③ solved 字段要真的过一遍 to_card / _post_dict（漏一个就等于永远没解决）
ok(store.to_card(helpf(1, 1, solved=True)).get("solved") is True,
   "to_card 把 solved 带出去（带不出去，前端只能当没解决）")
ok(db._post_dict({"id": 1, "nickname": "a", "kind": "help", "region": "community",
                  "text": "x", "view_count": 0, "up_count": 0, "reply_count": 0,
                  "review_status": "ok", "taken_down": 0, "tags": "", "circle": "",
                  "created_at": "2026-12-13 10:00:00", "has_pic": 0}).get("solved") is False,
   "老行没有 solved 列时按 False，不是缺字段")

# ④ 三条链路真的接上了：接口、前端按钮、前端入口
main_src = open(os.path.join(ROOT, "v2api", "main.py"), encoding="utf-8").read()
ok('"/api/v2/posts/{pid}/solved"' in main_src, "后端有标「已解决」的接口")
ok("def solve(pid" in open(os.path.join(ROOT, "v2api", "db.py"), encoding="utf-8").read()
   and "def solve(pid" in open(os.path.join(ROOT, "v2api", "store.py"), encoding="utf-8").read(),
   "两条存储路径都实现了 solve（只写一处等于线上和测试两套行为）")

ok('data-seg="pending" aria-pressed="false">求助<' in com_src,
   "社区那一段的名字就是「求助」（不再是「还没人帮」）")
ok("已解决" in com_src and 'cls: "done"' in com_src,
   "卡片上「已解决」和「求助」是两个状态，不是同一句话")
ok('class="pmulti"' in com_src or "pmulti" in com_src,
   "多张图时带「共 N 张」角标（看不出有几张，点进去才发现，是种落差）")

ok('id="kHelp"' in new_src and 'data-kind="help"' in new_src,
   "发帖页有「请人帮个忙」这个入口")
ok("kind: KIND" in new_src and 'KIND = "chat"' in new_src,
   "发帖请求里的 kind 走用户选的那个，不再写死 chat（写死就是没有入口）")
ok("kind: KIND" in new_src and new_src.count("kind: \"chat\"") == 0,
   "全文没有第二处写死 kind=chat 的地方")

ok('"/solved"' in post_src and 'id="solve"' in post_src,
   "详情页有「这件事解决了」的按钮，并且真的调那个接口")
ok("body: { by: d.nickname" in post_src,
   "标解决时带的是这条帖子的昵称（写死「我」会让设置过称呼的人一律标不上）")

print()
for m in PASS:
    print("  [OK] " + m)
for m in FAIL:
    print("  [!!] " + m)
print()
print("合计 %d 项，失败 %d 项" % (len(PASS) + len(FAIL), len(FAIL)))
sys.exit(1 if FAIL else 0)
