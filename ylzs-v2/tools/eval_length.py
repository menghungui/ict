#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 发帖字数上限：标题 16 字 / 单篇 1000 字（2026-12-14）

为什么单独一套
------------
用户原话：「标题及帖子内容都需加上字数上限，防止恶意刷屏，
标题上限字数16字，单篇帖子内容上限1000字」。

查的时候发现旧规则不是没有上限，是**那一条管着两件事**：
`check_publish` 里一句 `len(t) > 200` 既管帖子也管回应。
只把 200 改成 1000，回应也会跟着放到 1000 —— 回应是搭一句话，不是写文章。
所以拆成三个数：POST_MAX / REPLY_MAX / TITLE_MAX，帖子走前者、回应走后者。

还有一层必须钉住：帖子只有一个 text 字段，标题是「标题\\n正文」的第一行。
只按总长判，17 个字的标题 + 900 字正文照样能过 —— 标题那一栏会撑破社区列表。
所以标题要单独按行判。

口径：临时目录里跑真的 store（JSON 那一路），不连数据库、不碰真数据。
用法：python tools/eval_length.py
"""

import io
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
TMP = tempfile.mkdtemp(prefix="ylzs_len_")
store.STORE = os.path.join(TMP, "v2store.json")

TITLE = "一" * 16
TITLE_OVER = "一" * 17
BODY = "二" * 1000
BODY_OVER = "二" * 1001

try:
    # ── 一、三个数就是用户说的那三个 ─────────────────────────
    ok(store.TITLE_MAX == 16, "标题上限 16（现值 %r）" % store.TITLE_MAX)
    ok(store.POST_MAX == 1000, "帖子正文上限 1000（现值 %r）" % store.POST_MAX)
    ok(store.REPLY_MAX == 200,
       "回应的上限还是 200（帖子放宽不许捎带把回应也放宽，现值 %r）" % store.REPLY_MAX)

    # ── 二、标题：16 过、17 拒 ───────────────────────────────
    good, why = store.check_publish(TITLE + "\n" + "正文四个字", max_len=store.POST_MAX,
                                    title_max=store.TITLE_MAX)
    ok(good, "标题正好 16 字 → 能发（%s）" % (why or "ok"))

    bad, why = store.check_publish(TITLE_OVER + "\n" + "正文四个字",
                                   max_len=store.POST_MAX, title_max=store.TITLE_MAX)
    ok(not bad, "标题 17 字 → 拒")
    ok("标题最多 16 个字" in why, "拒的时候说清楚是标题超了（实：%s）" % why)
    ok("17" in why, "还说得出他写了几个字（实：%s）" % why)

    # 只按总长判会漏掉的那种：标题超、正文不长
    bad2, _ = store.check_publish(TITLE_OVER + "\n" + "二", max_len=store.POST_MAX,
                                  title_max=store.TITLE_MAX)
    ok(not bad2, "标题 17 字、正文只两个字 → 也拒（不是按总长放行）")

    # ── 三、正文：1000 过、1001 拒 ───────────────────────────
    good, why = store.check_publish(TITLE + "\n" + BODY, max_len=store.POST_MAX,
                                    title_max=store.TITLE_MAX)
    ok(good, "标题 16 + 正文 1000 → 能发（总长 1017，不受旧 200 字那条拦）%s" % (why or ""))

    bad, why = store.check_publish(TITLE + "\n" + BODY_OVER, max_len=store.POST_MAX,
                                   title_max=store.TITLE_MAX)
    ok(not bad, "正文 1001 字 → 拒")
    ok("最多 1000 个字" in why, "拒的时候说清楚是正文超了（实：%s）" % why)

    # 没有换行的老格式（整段当正文），也得按 1000 判
    good, why = store.check_publish("三" * 1000, max_len=store.POST_MAX,
                                    title_max=store.TITLE_MAX)
    ok(good, "没有标题的 1000 字整段 → 能发（%s）" % (why or "ok"))
    bad, _ = store.check_publish("三" * 1001, max_len=store.POST_MAX,
                                 title_max=store.TITLE_MAX)
    ok(not bad, "没有标题的 1001 字整段 → 拒")

    # ── 四、回应这条路没被放宽 ───────────────────────────────
    good, _ = store.check_publish("四" * 200)
    ok(good, "回应 200 字 → 能发")
    bad, why = store.check_publish("四" * 201)
    ok(not bad, "回应 201 字 → 拒（帖子放宽不许捎带）")
    ok("最多 200 个字" in why, "回应超了说的是 200（实：%s）" % why)

    # ── 五、端到端：真发一条 1000 字的帖 ─────────────────────
    r, msg = store.add_post(TITLE + "\n" + BODY, kind="chat", nickname="张秀兰")
    ok(r is not None, "1000 字的帖子真能落库（%s）" % (msg or "ok"))
    pid = (r or {}).get("id")
    if pid:
        d = store.get_post(pid, "", (r or {}).get("owner") or "")
        ok(bool(d), "落库之后取得到")
        ok(d and d.get("text", "").count("二") == 1000, "正文一个字不少")

    r2, msg2 = store.add_post(TITLE_OVER + "\n" + "五个字的正文", kind="chat", nickname="张秀兰")
    ok(r2 is None, "17 字标题的帖子进不了库")
    ok("标题最多 16 个字" in (msg2 or ""), "入库前拦下的提示也是给老人看的那句（实：%s）" % msg2)

    # ── 六、前端三层都要有（键盘 / 粘贴 / 绕过页面）──────────
    web_new = open(os.path.join(ROOT, "web", "post-new.html"), encoding="utf-8").read()
    ok('maxlength="16"' in web_new, "标题框上有 maxlength=16（键盘打不进第 17 个字）")
    ok('maxlength="1000"' in web_new, "正文框上有 maxlength=1000")
    ok("var TTL_MAX = 16;" in web_new, "前端常量与后端同数（改一处必须改另一处）")
    ok("var CTT_MAX = 1000;" in web_new, "正文常量也是 1000")
    ok("function overLimit()" in web_new, "发之前再量一次（maxlength 管不到粘贴/旧草稿）")
    ok(web_new.count("if (overLimit()) return;") >= 2,
       "预览和发出两道都拦（少一道就能绕过）")

    web_store = open(os.path.join(ROOT, "v2api", "store.py"), encoding="utf-8").read()
    ok("TITLE_MAX = 16" in web_store and "POST_MAX = 1000" in web_store,
       "后端常量是 16 / 1000")
    ok("max_len=POST_MAX, title_max=TITLE_MAX" in web_store,
       "store.add_post 走的是帖子那两个数")
    web_db = open(os.path.join(ROOT, "v2api", "db.py"), encoding="utf-8").read()
    ok("max_len=POST_MAX, title_max=TITLE_MAX" in web_db,
       "db.add_post 同一套参数（两条存储路径不许一边 200 一边 1000）")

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
