#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 删帖 / 标解决 / 我的帖子：凭据认人（2026-12-13）

为什么单独一套
------------
用户报「这个帖子可以乱删啊，谁的帖子都能删，必须修复」，
截图里刘凤的帖子底下挂着「删掉这条」。查出来不是一处漏，是两道都漏：

  ① 前端「是不是我发的」有一半靠本机记的 id 列表（ylzs_my_posts）——
     那串一旦混进一个别人的 id，别人的帖子就长出删除按钮；
  ② 后端只比对 `by` 与帖子昵称，而前端传的 `by` 就是**这条帖子的昵称**
     （d.nickname）—— 拿对方的名字证明自己是对方，永远通过。

现在的口径：发帖时后端生成 16 位凭据（posts.owner），只回给发帖人；
删帖、标解决、「我的帖子」都拿它认人，昵称不再算数。
老帖没有凭据（owner 为空），一律删不掉 —— 那是别人的历史数据，
本来也不该让这台手机删。

口径：临时目录里跑真的 store（JSON 那一路），不连数据库、不碰真数据。
用法：python tools/eval_owner.py
"""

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
import db             # noqa: E402

PASS = []
FAIL = []


def ok(cond, msg):
    (PASS if cond else FAIL).append(msg)


# 全部走 JSON 文件那一路：不连库，也不让任何一条断言因为「库里恰好有」而变味
store._db_on = lambda: False
TMP = tempfile.mkdtemp(prefix="ylzs_own_")
store.STORE = os.path.join(TMP, "v2store.json")

try:
    # ── 一、发帖就发一张凭据 ────────────────────────────────
    r, msg = store.add_post("家里灯泡坏了，谁家有梯子借我用一下？",
                            kind="help", nickname="张秀兰")
    ok(r is not None, "能发出一条真帖（%s）" % (msg or "ok"))
    pid = (r or {}).get("id")
    own = (r or {}).get("owner") or ""
    ok(len(own) == 16, "发帖响应里带 16 位凭据（现值 %r）" % (own,))
    ok(all(c in "0123456789abcdef" for c in own), "凭据是十六进制随机串")

    # ── 二、凭据只回这一次，不许从任何列表漏出去 ──────────────
    card = [p for p in store.feed("community").get("latest", [])
            if p.get("id") == pid]
    ok(bool(card), "刚发的帖子出现在「最新」里")
    ok(card and "owner" not in card[0],
       "列表卡片不带凭据（带出去等于把删除权发给所有人）")

    # ── 三、详情：mine 由后端按凭据算 ────────────────────────
    d_ok = store.get_post(pid, "", own)
    ok(d_ok and d_ok.get("mine") is True, "带对凭据 → mine 是 true")
    ok(d_ok and "owner" not in d_ok, "详情返回体里没有凭据这个键")

    d_no = store.get_post(pid, "", "")
    ok(d_no and d_no.get("mine") is False, "不带凭据 → mine 是 false")
    d_bad = store.get_post(pid, "", "ffffffffffffffff")
    ok(d_bad and d_bad.get("mine") is False, "带错凭据 → mine 是 false")

    # ── 四、删帖：不认昵称，只认凭据 ─────────────────────────
    ok(store.del_post(pid, "张秀兰", "") is None,
       "昵称对、但不带凭据 → 删不掉（这正是原来的洞）")
    ok(store.del_post(pid, "张秀兰", "ffffffffffffffff") is None,
       "昵称对、凭据错 → 删不掉")
    ok(store.del_post(pid, "", own) is not None,
       "凭据对 → 删得掉（昵称传空也能删）")
    ok(store.get_post(pid, "", own) is None, "删掉之后就取不到了")

    # ── 五、老帖：没有凭据，谁都删不掉 ───────────────────────
    data = store.load()
    data["posts"].append({
        "id": 9001, "nickname": "刘凤", "kind": "chat", "region": "community",
        "text": "昨天去社区医院拿药，人不多。", "view_count": 0, "up_count": 0,
        "reply_count": 0, "created_at": "2026-11-21 15:53:51", "replies": [],
        "taken_down": False, "review_status": "ok", "flags": [],
        "images": [], "thumb": "", "tags": "", "circle": "", "solved": False,
        "owner": "",
    })
    store.save(data)
    ok(store.del_post(9001, "刘凤", "ffffffffffffffff") is None,
       "老帖没有凭据 → 拿谁都删不掉（连它自己的昵称也不行）")
    ok(store.del_post(9001, "刘凤", "") is None, "老帖没有凭据 → 空凭据也删不掉")
    ok(store.get_post(9001, "", "ffffffffffffffff").get("mine") is False,
       "老帖的 mine 永远是 false（不显示「删掉这条」）")

    # ── 六、标「解决了」同一套凭据 ───────────────────────────
    r2, _ = store.add_post("谁会弄手机上的健康码？", kind="help", nickname="张国强")
    pid2, own2 = (r2 or {}).get("id"), (r2 or {}).get("owner") or ""
    ok(store.solve(pid2, "张国强", "") is None,
       "标解决：不带凭据 → 标不了（原来传对方昵称就能标）")
    ok(store.solve(pid2, "张国强", "ffffffffffffffff") is None, "标解决：凭据错 → 标不了")
    ok(store.solve(pid2, "张国强", own2) is not None, "标解决：凭据对 → 标得上")

    # ── 七、「我的帖子」也要按凭据过滤 ───────────────────────
    mine = store.posts_by_ids([pid2, 9001], {"%d" % pid2: own2})
    ok([p["id"] for p in mine] == [pid2],
       "我的帖子：凭据对得上的才留下（拿到 %r）" % ([p["id"] for p in mine],))
    raw = store.posts_by_ids([pid2, 9001], None)
    ok(len(raw) == 2, "不传凭据映射时保持旧行为（老页面不至于空屏）")

    # ── 八、源码那一层：接口真的收了凭据 ─────────────────────
    main_src = open(os.path.join(ROOT, "v2api", "main.py"), encoding="utf-8").read()
    ok("def post(pid: int, viewer: str = \"\", t: str = \"\")" in main_src,
       "详情接口收 t（凭据）参数")
    ok("def post_delete(pid: int, by: str = \"\", owner: str = \"\")" in main_src,
       "删帖接口收 owner（凭据）参数，且 by 不再是默认「我」")
    ok("owner: str = \"\"" in main_src, "标解决接口的入参里有 owner")

    web_post = open(os.path.join(ROOT, "web", "post.html"), encoding="utf-8").read()
    ok("d.mine === true" in web_post, "详情页只认后端算的 mine")
    ok("YL.myPostIds().indexOf" not in web_post,
       "详情页不再拿本机 id 列表判断「是不是我发的」（反证）")
    ok("&owner=" in web_post, "删除请求里带上凭据")

    web_new = open(os.path.join(ROOT, "web", "post-new.html"), encoding="utf-8").read()
    ok("YL.myPostAdd(r.id, r.owner)" in web_new,
       "发帖成功后把凭据一起记在本机（漏了这条帖子就再也删不掉）")

    web_app = open(os.path.join(ROOT, "web", "assets", "app.js"), encoding="utf-8").read()
    ok("ylzs_my_owner" in web_app, "本机另存一张 id → 凭据的表")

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
