#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 回应：显示时间 + 点赞（2026-12-15）

用户原话：「评论需要显示评论时间，再加个点赞功能吧，请补上」。

这套守四件事：
  ① 发一条回应，后端回的那条带 id、created_at、up_count —— 没有 id/时刻，
     页面上那句就显示不出时间、也点不了赞（「写着不等于回给前端」）；
  ② 详情接口按 viewer 算 liked，别人点过不等于我点过；
  ③ 同一个人重复点不涨数；第二个人点才 +1；回应不属于这条帖 → 认不到；
  ④ 老回应（JSON 里没有 id / up_count）读出来补上 id，照样能点赞；
     回应的字数闸仍是 REPLY_MAX(200)，没跟着帖子放到 1000。

两条存储路径（store.py 的 JSON、db.py 的 MySQL）必须同轮改 ——
这里跑真的 store（临时目录，不碰真数据），并对 db.py / main.py 做源码断言。

用法：python tools/eval_reply.py
"""

import datetime
import io
import json
import os
import shutil
import sys
import tempfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import store          # noqa: E402

PASS = []
FAIL = []


def ok(cond, msg):
    (PASS if cond else FAIL).append(msg)


store._db_on = lambda: False
TMP = tempfile.mkdtemp(prefix="ylzs_rep_")
store.STORE = os.path.join(TMP, "v2store.json")
store.DATA_DIR = TMP

try:
    r, msg = store.add_post("楼下新开了一家菜店，菜挺新鲜的。", kind="chat", nickname="刘凤")
    ok(r is not None, "能发出一条真帖（%s）" % (msg or "ok"))
    pid = (r or {}).get("id")

    # ── 一、发回应：回的那条带 id / created_at / up_count ──────────
    rep, msg = store.reply(pid, "我昨天也去买了，菠菜挺便宜", "王秀英")
    ok(rep is not None, "能发出一条回应（%s）" % (msg or "ok"))
    one = (rep or {}).get("reply") or {}
    rid = one.get("id")
    ok(isinstance(rid, int) and rid > 0, "发回应回的那条带着 id（实：%r）" % (rid,))
    ok(bool(one.get("created_at")), "发回应回的那条带着 created_at（前端才显示得出时间）")
    ok(one.get("up_count") == 0, "新回应点赞数是 0")
    ok(one.get("nickname") == "王秀英", "回应带着昵称")
    ok((rep or {}).get("reply_count") == 1, "reply_count 是 1")
    try:
        datetime.datetime.fromisoformat(str(one.get("created_at")).replace(" ", "T"))
        ok(True, "created_at 是能解析的时刻（不是空串或乱码）")
    except Exception:
        ok(False, "created_at 是能解析的时刻（实：%r）" % (one.get("created_at"),))

    # ── 二、详情：每条回应带时间、点赞数、liked（按 viewer 算）────
    d1 = store.get_post(pid, "u1", "")
    ok(d1 and len(d1.get("replies") or []) == 1, "详情里拿得到这条回应")
    r1 = (d1.get("replies") or [{}])[0]
    ok(r1.get("id") == rid, "详情里的回应带同一个 id")
    ok(bool(r1.get("created_at")), "详情里的回应带 created_at（页面才显示得出时间）")
    ok(r1.get("up_count") == 0 and r1.get("liked") is False,
       "还没人点时：up_count=0、liked=false")

    # ── 三、点赞：第一次 +1，同一个人再点不涨，第二个人才 +1 ─────
    up1 = store.up_reply(pid, rid, "u1")
    ok(up1 == {"up_count": 1, "already": False},
       "u1 第一次点 → up_count=1、already=False（实：%r）" % (up1,))
    up2 = store.up_reply(pid, rid, "u1")
    ok(up2 == {"up_count": 1, "already": True},
       "u1 再点一次 → 还是 1、already=True（一人一次）")
    up3 = store.up_reply(pid, rid, "u2")
    ok(up3 == {"up_count": 2, "already": False},
       "u2 点 → 涨到 2（实：%r）" % (up3,))

    # ── 四、liked 认人：谁点的只对谁亮 ──────────────────────────
    a = (store.get_post(pid, "u1", "") or {}).get("replies", [{}])[0]
    b = (store.get_post(pid, "u2", "") or {}).get("replies", [{}])[0]
    c = (store.get_post(pid, "u3", "") or {}).get("replies", [{}])[0]
    ok(a.get("liked") is True and b.get("liked") is True,
       "点过的人（u1 / u2）看到的 liked 是 true")
    ok(c.get("liked") is False, "没点过的人（u3）看到的 liked 是 false（不跟着别人亮）")
    ok(c.get("up_count") == 2, "没点过的人也能看见总数 2")

    # ── 五、认不到的回应 / 不属于这条帖 → None ──────────────────
    ok(store.up_reply(pid, 99999, "u1") is None, "回应 id 不存在 → None（接口回 404）")
    r2, _ = store.add_post("谁家有旧报纸？想糊个抽屉。", kind="help", nickname="张国强")
    pid2 = (r2 or {}).get("id")
    ok(store.up_reply(pid2, rid, "u1") is None,
       "拿 A 帖的回应 id 去 B 帖点赞 → None（不认）")

    # ── 六、老回应：没 id、没 up_count，读出来补上 id 照样能点 ────
    data = store.load()
    data["posts"].append({
        "id": 9002, "nickname": "老邻居", "kind": "chat", "region": "community",
        "text": "这是一条老帖，回应是旧版存的。", "view_count": 0, "up_count": 0,
        "reply_count": 1, "created_at": "2026-11-21T15:53:51", "replies": [
            {"nickname": "老张", "text": "旧版回应没有 id 和点赞数",
             "created_at": "2026-11-21T16:00:00"}
        ],
        "taken_down": False, "review_status": "ok", "flags": [],
        "images": [], "thumb": "", "tags": "", "circle": "", "solved": False,
        "owner": "",
    })
    store.save(data)
    old = store.get_post(9002, "u1", "")
    orp = (old.get("replies") or [{}])[0]
    ok(isinstance(orp.get("id"), int) and orp["id"] > rid,
       "老回应读出来补了 id（且排在已有 id 之后，不会撞号）")
    ok(orp.get("up_count") == 0 and orp["id"] != rid, "老回应 up_count 补成 0")
    ok(orp.get("created_at") == "2026-11-21T16:00:00", "老回应的时刻原样保留")
    oup = store.up_reply(9002, orp["id"], "u1")
    ok(oup == {"up_count": 1, "already": False}, "老回应也能点赞（实：%r）" % (oup,))

    # 补 id 是稳定的：再读一次不会又换一个号
    again = (store.get_post(9002, "u1", "") or {}).get("replies", [{}])[0]
    ok(again.get("id") == orp["id"] and again.get("liked") is True,
       "再读一次 id 不变、liked 还在（补的号落了盘）")

    # ── 七、回应字数闸仍是 200（没被帖子 1000 的上限带跑）─────────
    bad, bmsg = store.reply(pid, "字" * 201, "王秀英")
    ok(bad is None and bool(bmsg), "回应 201 字被拦住（回应的上限还是 200，不是 1000）")
    good, _ = store.reply(pid, "字" * 200, "王秀英")
    ok(good is not None, "回应 200 字放行")

    # ── 八、两条存储路径同轮改（源码断言）───────────────────────
    db_src = open(os.path.join(ROOT, "v2api", "db.py"), encoding="utf-8").read()
    ok("def up_reply(" in db_src, "db.py 也实现了 up_reply（只改 store 等于线上走库时没这个功能）")
    ok("CREATE TABLE IF NOT EXISTS reply_ups" in db_src, "db.py 建了 reply_ups 表")
    ok("ALTER TABLE replies ADD COLUMN up_count" in db_src,
       "db.py 给已有的 replies 表补 up_count 列（只在 CREATE 里加，老表不会长出来）")
    ok('"liked": bool(r.get("liked"))' in db_src, "db.py 详情按 viewer 算 liked")
    ok('"reply": {"id": rid' in db_src, "db.py 发回应也回刚发那条（带 id/时刻）")

    main_src = open(os.path.join(ROOT, "v2api", "main.py"), encoding="utf-8").read()
    ok('/api/v2/posts/{pid}/replies/{rid}/up' in main_src, "main.py 有点赞回应的路由")
    ok("store.up_reply(pid, rid, inp.viewer)" in main_src, "路由真调到 store.up_reply")
    ok('"reply": {"id": rid' in db_src and "reply_count" in (rep or {}),
       "发回应响应同时带 reply_count 和 reply（旧前端不破）")

    web = open(os.path.join(ROOT, "web", "post.html"), encoding="utf-8").read()
    ok("r.created_at" in web and "YL.when(r.created_at)" in web,
       "详情页每条回应按 r.created_at 显示时间（走 YL.when 同一套四档）")
    ok('class "rlike"' in web or 'className = "rlike"' in web, "详情页有赞这颗键")
    ok("/replies/" in web and "/up" in web, "点个赞调的是 /replies/{rid}/up")
    ok('data-rid' in web, "回应节点带着自己的 id（点赞点的是哪一条）")
    ok("r.liked" in web, "点过的键收起来（liked 来自后端，不靠本机记忆）")

finally:
    shutil.rmtree(TMP, ignore_errors=True)


print()
for m in FAIL:
    print("  [FAIL] " + m)
for m in PASS:
    print("  [OK] " + m)
print()
print("合计 %d 项，失败 %d 项" % (len(PASS) + len(FAIL), len(FAIL)))
sys.exit(1 if FAIL else 0)
