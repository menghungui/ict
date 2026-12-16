#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 社区数据（华为云 RDS / MySQL）

这个文件和 store.py 是**同一套接口的两个实现**，函数名、参数、返回值逐条对齐：
    feed / get_post / add_post / up / reply / flag / add_feedback / list_feedback

为什么两份而不是直接把 store.py 改成 MySQL
----------------------------------------
演示现场最怕的是「数据库没连上，整个社区白屏」。所以规则是：
    · 配了 RDS_HOST 且连得上 → 走这里
    · 没配、驱动没装、连不上、断线 → 自动退回 store.py 的 JSON 文件
每个函数失败时返回 None（单一哨兵），store.py 看到 None 就当没这个后端。
这样子「RDS 挂了」的后果只是数据写回本地文件，不是产品打不开。

对应赛题原文那句「关联 RDS、REDIS 等华为云服务快速开通创建」：
    · REDIS（DCS）：会话上下文，key 前缀 ylzs:ctx:
    · RDS（MySQL） ：社区帖子、回应、举报、意见反馈

表结构在 init() 里建，四张业务表 + 两张去重表：
    posts / replies / flags / feedback / ups / views
新建时若 posts 为空，会把 store.py 的种子数据灌进去，保证首页不空。
"""

import datetime
import io
import json
import os
import re
import secrets
import time

HERE = os.path.dirname(os.path.abspath(__file__))

try:
    import pymysql
    from pymysql.cursors import DictCursor
except Exception:                                    # 驱动没装就永远走 JSON
    pymysql = None
    DictCursor = None

from store import NOTICE_DEFAULT, check_publish, to_card, POST_MAX, TITLE_MAX

# systemd 单元没配 EnvironmentFile，而 kv.py 自己读 .env —— 这里照搬一份，
# 否则 RDS_* 写进了 .env，进程还是读不到（表现：host 空、backend 恒 json）。
_ENV_CANDIDATES = (
    os.path.join(HERE, ".env"),
    os.path.join(HERE, os.pardir, "backend", ".env"),
)
_ENV_KEYS = ("RDS_HOST", "RDS_PORT", "RDS_USER", "RDS_PASS", "RDS_DB")


def _ensure_env():
    if (os.environ.get("RDS_HOST") or "").strip():
        return
    for path in _ENV_CANDIDATES:
        if not os.path.isfile(path):
            continue
        try:
            with io.open(path, "r", encoding="utf-8", errors="ignore") as handle:
                for line in handle:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    if key in _ENV_KEYS:
                        os.environ[key] = value.strip().strip('"').strip("'")
        except OSError:
            continue


# 探测结果缓存：None=还没探过 True=可用 False=不可用
_OK = None
# 挂了之后隔多久再试（秒）。
# 原来 30 秒（2026-11-28 实测）：RDS 没开的时候，老人每半分钟就有一次
# 点开圈子要等 3 秒 —— 现场正演示时碰上一次就很难看。
# 一个连不上的库，5 分钟后再说也没坏处；真开好了，最多晚 5 分钟接上。
_RETRY_AFTER = 300.0
_DOWN_UNTIL = 0.0


# ── 连接 ────────────────────────────────────────────────────────
def _cfg():
    return dict(
        host=os.environ.get("RDS_HOST", ""),
        port=int(os.environ.get("RDS_PORT", "3306") or 3306),
        user=os.environ.get("RDS_USER", ""),
        password=os.environ.get("RDS_PASS", ""),
        database=os.environ.get("RDS_DB", "ylzs"),
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=True,
        # 内网连不上就是连不上，1 秒足够判断（原来 3 秒，实测能到 3.1s）
        connect_timeout=1,
        read_timeout=6,
        write_timeout=6,
    )


def _conn():
    return pymysql.connect(**_cfg())


def _mark_down():
    global _OK, _DOWN_UNTIL
    _OK = False
    _DOWN_UNTIL = _now_ts() + _RETRY_AFTER


def _now_ts():
    return time.time()


def available():
    """配置齐、驱动在、连得上，三条都满足才返回 True。"""
    global _OK
    if pymysql is None:
        return False
    _ensure_env()
    if not os.environ.get("RDS_HOST"):
        return False
    if _OK is True:
        return True
    if _OK is False and _now_ts() < _DOWN_UNTIL:
        return False
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute("SELECT 1")
        _OK = True
        init()
        return True
    except Exception:
        _mark_down()
        return False


def _now():
    return datetime.datetime.now().replace(microsecond=0)


def _iso(v):
    if isinstance(v, datetime.datetime):
        return v.replace(microsecond=0).isoformat()
    return v or ""


# ── 建表 + 种子 ─────────────────────────────────────────────────
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS posts (
        id INT AUTO_INCREMENT PRIMARY KEY,
        nickname VARCHAR(32) NOT NULL DEFAULT '我',
        kind VARCHAR(16) NOT NULL DEFAULT 'chat',
        region VARCHAR(16) NOT NULL DEFAULT 'community',
        text VARCHAR(600) NOT NULL,
        view_count INT NOT NULL DEFAULT 0,
        up_count INT NOT NULL DEFAULT 0,
        reply_count INT NOT NULL DEFAULT 0,
        review_status VARCHAR(16) NOT NULL DEFAULT 'ok',
        taken_down TINYINT NOT NULL DEFAULT 0,
        images LONGTEXT NULL,
        thumb LONGTEXT NULL,
        tags VARCHAR(128) NOT NULL DEFAULT '',
        circle VARCHAR(32) NOT NULL DEFAULT '',
        solved TINYINT NOT NULL DEFAULT 0,
        owner VARCHAR(32) NOT NULL DEFAULT '',
        created_at DATETIME NOT NULL,
        INDEX idx_region_time (region, created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS replies (
        id INT AUTO_INCREMENT PRIMARY KEY,
        post_id INT NOT NULL,
        nickname VARCHAR(32) NOT NULL DEFAULT '我',
        text VARCHAR(600) NOT NULL,
        up_count INT NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL,
        INDEX idx_post (post_id, id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # 回应点赞（2026-12-15）：每人每条回应只算一次，和帖子的 ups 同一个做法。
    # 单独一张表而不是在 replies 里塞数组：一个人点没点过，查一行就知道。
    """CREATE TABLE IF NOT EXISTS reply_ups (
        reply_id INT NOT NULL,
        viewer VARCHAR(64) NOT NULL,
        created_at DATETIME NOT NULL,
        PRIMARY KEY (reply_id, viewer)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS flags (
        id INT AUTO_INCREMENT PRIMARY KEY,
        post_id INT NOT NULL,
        reason VARCHAR(32) NOT NULL DEFAULT '',
        note VARCHAR(200) NOT NULL DEFAULT '',
        created_at DATETIME NOT NULL,
        INDEX idx_post (post_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS feedback (
        id INT AUTO_INCREMENT PRIMARY KEY,
        text VARCHAR(1000) NOT NULL,
        contact VARCHAR(64) NOT NULL DEFAULT '',
        created_at DATETIME NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # 2026-11-24：给家属留的话 + 老人的投诉。
    # notify_log 只存不推 —— 我们不打电话、不发短信，家属自己打开页面看。
    """CREATE TABLE IF NOT EXISTS notify_log (
        id INT AUTO_INCREMENT PRIMARY KEY,
        kind VARCHAR(32) NOT NULL DEFAULT '',
        reason VARCHAR(120) NOT NULL DEFAULT '',
        snippet VARCHAR(300) NOT NULL DEFAULT '',
        code VARCHAR(12) NOT NULL DEFAULT '',
        seen TINYINT NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL,
        INDEX idx_code (code, id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS complaint (
        id INT AUTO_INCREMENT PRIMARY KEY,
        kind VARCHAR(40) NOT NULL DEFAULT '',
        text VARCHAR(500) NOT NULL DEFAULT '',
        contact VARCHAR(64) NOT NULL DEFAULT '',
        code VARCHAR(12) NOT NULL DEFAULT '',
        handled TINYINT NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS ups (
        post_id INT NOT NULL,
        viewer VARCHAR(32) NOT NULL,
        created_at DATETIME NOT NULL,
        PRIMARY KEY (post_id, viewer)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS views (
        post_id INT NOT NULL,
        viewer VARCHAR(32) NOT NULL,
        day CHAR(10) NOT NULL,
        PRIMARY KEY (post_id, viewer, day)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
]


def init():
    """建表。第一次且表空时灌种子数据 —— 首页不能是空的。"""
    try:
        with _conn() as c:
            with c.cursor() as cur:
                for sql in SCHEMA:
                    cur.execute(sql)
                # 2026-11-24：complaint 补 handled 列。
                # CREATE TABLE IF NOT EXISTS 对已有的表不会补列 —— 线上那张表是
                # 今天早些时候建的，没有这一列，所以单独 ALTER 一次。
                # MySQL 8 没有 ADD COLUMN IF NOT EXISTS，重复执行会报 1060，
                # 这个错正好说明列已经有了，吞掉即可。
                try:
                    cur.execute("ALTER TABLE complaint"
                                " ADD COLUMN handled TINYINT NOT NULL DEFAULT 0")
                except Exception:
                    pass
                # 2026-12-10：发帖支持图片、标签、圈子。
                # CREATE TABLE IF NOT EXISTS 对线上已有的 posts 不补列，所以逐列 ALTER。
                # 重复执行报 1060（Duplicate column），吞掉就是「已经有了」。
                for _sql in (
                    "ALTER TABLE posts ADD COLUMN images LONGTEXT NULL",
                    "ALTER TABLE posts ADD COLUMN thumb LONGTEXT NULL",
                    "ALTER TABLE posts ADD COLUMN tags VARCHAR(128) NOT NULL DEFAULT ''",
                    "ALTER TABLE posts ADD COLUMN circle VARCHAR(32) NOT NULL DEFAULT ''",
                    # 2026-12-13：求助帖可以手动结束（用户要求：已解决的帖子不该一直占着求助区）。
                    # 老帖一律 0（还没解决），所以上线第一秒求助区会全是历史求助 —— 这是对的，
                    # 它们确实还没人标过「解决了」。
                    "ALTER TABLE posts ADD COLUMN solved TINYINT NOT NULL DEFAULT 0",
                    # 2026-12-13：删帖/标解决的凭据。原因见 add_post 里那段 ——
                    # 老帖这一列是空串，一律按「没有凭据」，谁都不许删（见 del_post）。
                    "ALTER TABLE posts ADD COLUMN owner VARCHAR(32) NOT NULL DEFAULT ''",
                    # 2026-12-15：回应点赞数。老回应默认 0；重复执行报 1060 吞掉。
                    "ALTER TABLE replies ADD COLUMN up_count INT NOT NULL DEFAULT 0",
                ):
                    try:
                        cur.execute(_sql)
                    except Exception:
                        pass
                cur.execute("SELECT COUNT(*) AS n FROM posts")
                if int(cur.fetchone()["n"]) == 0:
                    _seed_into(cur)
    except Exception:
        _mark_down()


def _seed_into(cur):
    """从 store._seed() 取初始数据灌进 MySQL。

    2026-12-10 之后那份数据是空的（演示帖全部删除，见 store._seed 的注释），
    所以这个函数现在只会在第一次建表时跑一个空循环。
    留着它是因为：以后真要预置运营内容（比如街道发的通知），改 store._seed 一处，
    JSON 库和 MySQL 两边同时生效，不用改两个地方。
    """
    try:
        import store as _s
        data = _s._seed()
    except Exception:
        return
    base = _now()
    for p in data.get("posts", []):
        try:
            t = datetime.datetime.fromisoformat(p["created_at"])
        except Exception:
            t = base
        cur.execute(
            "INSERT INTO posts (id,nickname,kind,region,text,view_count,up_count,"
            "reply_count,review_status,taken_down,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (p["id"], p["nickname"], p["kind"], p["region"], p["text"],
             p.get("view_count", 0), p.get("up_count", 0), len(p.get("replies", [])),
             "ok", 0, t))
        for r in p.get("replies", []):
            try:
                rt = datetime.datetime.fromisoformat(r["created_at"])
            except Exception:
                rt = base
            cur.execute(
                "INSERT INTO replies (post_id,nickname,text,created_at) VALUES (%s,%s,%s,%s)",
                (p["id"], r["nickname"], r["text"], rt))


# ── 查询 ────────────────────────────────────────────────────────
def _imgs(v):
    """images 列存的是 JSON 字符串。空值、坏数据一律当「没有图」——
       详情页不能因为一条脏记录整页 500。上限 20 张，和前端一致。"""
    if not v:
        return []
    try:
        a = json.loads(v) if isinstance(v, (str, bytes)) else v
        return [x for x in (a or []) if isinstance(x, str)][:20]
    except Exception:
        return []


def _post_dict(row):
    d = dict(row)
    d["created_at"] = _iso(d.get("created_at"))
    d["taken_down"] = bool(d.get("taken_down"))
    # 求助帖「这件事解决了」（2026-12-13）。老行没有这一列时也得是 False，
    # 不能是缺字段 —— 前端 `p.solved` 为 undefined 时真假判据会各写一套。
    d["solved"] = bool(d.get("solved", 0))
    if "images" in d:
        # 详情那一行：带图本体，一次给全
        d["images"] = _imgs(d.get("images"))
        d["pic_count"] = len(d["images"])
        d.pop("images_head", None)
    else:
        # 列表那一行：只带「有没有图」，不带图本体（2026-12-10）。
        # 一张压过的图 80–200KB，20 张一条、一屏十条就是二三十 MB；
        # 列表只要滚得动，不是用来看图的。
        d["pic_count"] = 1 if d.pop("has_pic", 0) else 0
        d["images"] = []
        # 2026-12-13：老帖子没存过小图（thumb 是 12-12 才有的列），
        # 列表上就只剩一条「图 N · 点开看」的灰框 —— 用户原话「图片需给个预览，
        # 现在不够美观」。列表查询为这些行多带了 images 的前 600KB（有 thumb 的不带），
        # 这里把第一张完整取出来当预览。
        #
        # 为什么用正则而不是 json.loads：LEFT() 可能把图切一半，
        # 被切开的那段没有闭合引号，正则匹配不上 → 自动当作「取不到」，
        # 前端画灰条。宁可没有预览，也不能把半张破图糊到老人眼前。
        head = d.pop("images_head", "") or ""
        if not d.get("thumb") and head:
            m = _IMG_HEAD_RE.search(head)
            if m and 2000 < len(m.group(1)) <= _THUMB_MAX:
                d["thumb"] = m.group(1)
        # 列表这条路上 thumb 必须是字符串（空也写 ""）。
        # 老库没有这一列时这里是 None，前端 `p.thumb ? …` 能过，
        # 但断言和"有没有小图"的判断会各写一套 —— 统一成 ""。
        d["thumb"] = d.get("thumb") or ""
        # 体积闸（2026-12-13 现抓）。用户报「社区显示连不上了，帖子全消失」，
        # 真因不是网，是这一条：线上 feed 返回 461KB、耗时 21–30 秒，
        # 其中 id 202 一条的 thumb 就占 224KB（在 hot 和 latest 里各出现一次）。
        # 根子是「老帖没有小图 → 拿原图顶」，而原图是几百 KB。
        # 规则改成谁都不许超过 24KB：宁可画灰框「图 N 张 · 点开看」，
        # 也不许一条历史数据把首页拖到 30 秒（前端等到超时就报「连不上」）。
        # 新帖不受影响 —— 发帖时前端压的 240px 小图约 8KB。
        if len(d["thumb"]) > _THUMB_MAX:
            d["thumb"] = ""
    return d


# 列表行的图预览：只认「引号完整包住、以 data:image/ 开头」的第一张。
# 被 LEFT() 切断的那张没有闭合引号，永远匹配不上 —— 这是刻意的。
_IMG_HEAD_RE = re.compile(r'"(data:image/[^"]{2000,})"')

# 列表上一个预览图的上限（2026-12-13）。24KB ≈ 240px 小图的三倍余量。
# 超过就不给预览 —— 宁可画灰框，也不许一条记录拖死首页（见 _post_dict 里那段）。
_THUMB_MAX = 24000


# 2026-12-12：多选一列 thumb。
# 列表原来只给「有几张」，用户真机反馈「社区里根本看不见我发的图」——
# 老人发完图回社区，看到的是和纯文字一模一样的卡，会以为图没发上去。
# 缩略图是发帖时前端顺手用同一张画布压的 240px 小图，一条一个，约 8KB，
# 一屏十条 80KB，滚得动，也看得见。
_LIST_COLS = ("id,nickname,kind,region,text,view_count,up_count,reply_count,"
              "review_status,taken_down,tags,circle,solved,created_at,thumb,"
              "(images IS NOT NULL AND images<>'') AS has_pic,"
              # 老帖的第一张原图（只给没有 thumb 的行带，有 thumb 的传空串）。
              # CASE 挪进 SQL 是为了省流量：正常新帖一条都不多带。
              # 600000 → 24000（2026-12-13 现抓）：取 60 万字符时，十条帖子就是 6MB
              # 字符串搬进 Python 再做正则，线上实测整个 feed 要 21–30 秒。
              # 24KB 只够「第一张图本来就小」的那种帖子，正好和 _THUMB_MAX 对齐：
              # 取不全的（被 LEFT 切断、引号不闭合）正则匹配不上，前端画灰框。
              "CASE WHEN (thumb IS NULL OR thumb='') AND images IS NOT NULL"
              " THEN LEFT(images, 24000) ELSE '' END AS images_head")


def _rows(cur):
    """列表那一批行。

    2026-12-13 加了兜底：`solved` 是新列，万一线上 ALTER 没跑成
    （没权限、或 Deploy 跑完才起服务），带这一列的查询会整条报错，
    feed 拿不到数据 → 退回空 JSON → **社区看着就是空的**。
    那种失败一个错都不弹给用户，只表现为「帖子都没了」。
    所以第一遍失败就拿旧列集再查一次：宁可少「已解决」和预览两样，
    也不能让整个社区白屏。两份列清单只有这一处，不会再分裂成两套。
    """
    try:
        cur.execute("SELECT " + _LIST_COLS + " FROM posts"
                    " WHERE taken_down=0 ORDER BY created_at DESC")
        return [_post_dict(r) for r in cur.fetchall()]
    except Exception:
        cur.execute("SELECT " + _LIST_COLS_OLD + " FROM posts"
                    " WHERE taken_down=0 ORDER BY created_at DESC")
        return [_post_dict(r) for r in cur.fetchall()]


# 老列集：没有 solved、没有 images_head。只在上面那条兜底路径上用。
_LIST_COLS_OLD = ("id,nickname,kind,region,text,view_count,up_count,reply_count,"
                  "review_status,taken_down,tags,circle,created_at,thumb,"
                  "(images IS NOT NULL AND images<>'') AS has_pic")


def _hours(created_at):
    try:
        t = datetime.datetime.fromisoformat(created_at)
    except Exception:
        return 0.0
    return round((datetime.datetime.now() - t).total_seconds() / 3600.0, 1)


def feed(level="community"):
    """分区规则与 store.feed 逐条一致，改一处必须改另一处。"""
    try:
        with _conn() as c:
            with c.cursor() as cur:
                posts = _rows(cur)
    except Exception:
        _mark_down()
        return None

    fine = [p for p in posts if p.get("review_status") != "pending"]
    allow = {"community": {"community"},
             "city": {"community", "city"},
             "nation": {"community", "city", "nation"}}.get(level, {"community"})

    # 热榜：与 store.feed 逐字一致（同一条规则两处实现，改一处必须改另一处）。
    # 24 小时内发的 + 至少有人看过 + 按浏览量从多到少取前 10。
    pool = [p for p in fine
            if p["region"] in allow and p.get("view_count", 0) >= 1
            and 0 <= _hours(p.get("created_at") or "") <= 24]
    hot = sorted(pool, key=lambda p: (-p.get("view_count", 0), -p.get("up_count", 0)))[:10]

    # 求助区（2026-12-13 改）。原来叫「还没人帮」：求助 + 零回应 + 挂满 12 小时，最多 2 条。
    # 改成「求助」之后，规则也跟着变，因为名字和实现必须是同一件事：
    #   ① 收**所有还没标解决的求助**，不再要求「零回应」——
    #      有人应了一句不代表事办完了，把有回应的踢出去，他反而找不到自己那条；
    #   ② 不再等 12 小时 —— 老人发求助是要马上有人看见，
    #      等半天才上墙，等于这个入口是摆设（用户原话：没有入口发进求助区）；
    #   ③ 挂得最久的排最前（升序）：越久没人管越该露头；
    #   ④ 标了「已解决」的立刻退出这一段，但仍在「最新」里，带一个「已解决」标。
    pending = [p for p in posts
               if p["kind"] == "help" and not p.get("solved")]
    # 挂得最久的排最前（`_hours` 大 = 发得早）。不用字符串比时间：
    # 库里存在两种写法（2026-12-13T… 和 2026-12-13 …），混着比会排乱。
    pending = sorted(pending, key=lambda p: -_hours(p.get("created_at") or ""))[:10]

    latest = [p for p in posts if p["region"] in allow]
    latest = sorted(latest, key=lambda p: p["created_at"], reverse=True)

    return {
        "level": level,
        "notice": NOTICE_DEFAULT,
        "hot": [to_card(p) for p in hot],
        "pending": [to_card(p) for p in pending],
        "latest": [to_card(p) for p in latest],
    }


def get_post(pid, viewer="", owner=""):
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute("SELECT * FROM posts WHERE id=%s AND taken_down=0", (int(pid),))
                row = cur.fetchone()
                if not row:
                    return None
                p = _post_dict(row)
                # 这条是不是本机发的（2026-12-13）。前端不再自己猜（原来靠本机记的
                # id 列表 + 昵称，两样都能对上别人的帖子）。凭据算完就扔掉，
                # 绝不进返回体 —— 漏出去等于把别人帖子的删除权发给了所有访客。
                mine = bool(owner) and (p.get("owner") or "") == owner
                p.pop("owner", None)
                # 同一人同一天只算一次浏览（和 store 的 views 去重同义）
                if viewer:
                    day = datetime.date.today().isoformat()
                    cur.execute(
                        "INSERT IGNORE INTO views (post_id,viewer,day) VALUES (%s,%s,%s)",
                        (p["id"], viewer, day))
                    if cur.rowcount > 0:
                        cur.execute("UPDATE posts SET view_count=view_count+1 WHERE id=%s",
                                    (p["id"],))
                        p["view_count"] += 1
                cur.execute(
                    "SELECT r.id,r.nickname,r.text,r.created_at,r.up_count,"
                    " (SELECT COUNT(*) FROM reply_ups u"
                    "   WHERE u.reply_id=r.id AND u.viewer=%s) AS liked"
                    " FROM replies r WHERE r.post_id=%s ORDER BY r.id",
                    (viewer or "", p["id"]))
                reps = []
                for r in cur.fetchall():
                    reps.append({"id": int(r["id"]),
                                 "nickname": r["nickname"], "text": r["text"],
                                 "created_at": _iso(r["created_at"]),
                                 "up_count": int(r.get("up_count") or 0),
                                 "liked": bool(r.get("liked"))})
                cur.execute("SELECT COUNT(*) AS n FROM flags WHERE post_id=%s", (p["id"],))
                nflag = int(cur.fetchone()["n"])
                out = to_card(p)
                # 自己的帖子才给「删掉这条 / 这件事解决了」（2026-12-13）。
                # 这个布尔由后端算，前端只认它 —— 前端自己拼判据就会拼错，
                # 拼错的后果是把别人的帖子摆到删除按钮上面。
                out["mine"] = mine
                # 2026-12-12：图本体必须在这儿补回去。
                # to_card 是给**列表**用的统一出口，它只认 images 这个键、
                # 算完 pic_count 就走，不会把 images 数组带出去；
                # 详情页（post.html 第 218 行）靠的就是 d.images ——
                # 少了这一句，图存得再好，详情页也永远是空的。
                out["images"] = list(p.get("images") or [])
                out["thumb"] = p.get("thumb") or ""
                out["replies"] = reps
                out["flags"] = nflag
                out["reply_count"] = out["reply"] = len(reps)
                return out
    except Exception:
        _mark_down()
        return None


# ── 写入 ────────────────────────────────────────────────────────
def add_post(text, kind="chat", nickname="我", region="community",
             images=None, thumb="", tags="", circle=""):
    # 字数闸（2026-12-14）：帖子 1000 字、标题 16 字。与 store.add_post 同一套参数 ——
    # 两条存储路径各写一遍阈值，迟早一边 200 一边 1000，用户看到的就是「有时能发有时不能」。
    ok, msg = check_publish(text, max_len=POST_MAX, title_max=TITLE_MAX)
    if not ok:
        return None, msg
    if kind not in ("help", "chat", "notice"):
        kind = "chat"
    pics = [x for x in (images or []) if isinstance(x, str)][:20]
    # 缩略图只留一张，超长（>300KB）当没传 —— 它不是正文，丢了不影响帖子本身
    th = thumb if isinstance(thumb, str) and thumb.startswith("data:image/") \
        and len(thumb) <= 300_000 else None
    # 删帖凭据（2026-12-13）。
    #
    # 用户报「这个帖子可以乱删啊，谁的帖子都能删，必须修复」——截图里刘凤的帖子
    # 底下挂着「删掉这条」。查出来的洞是两道：
    #
    #   ① 前端判断「是不是我发的」有一半靠本机记的 id 列表（ylzs_my_posts），
    #      那串东西只要混进一个别人的 id，别人的帖子就长出删除按钮；
    #   ② 后端只比对 by 和帖子昵称 —— 而前端传的 by 就是**这条帖子的昵称**
    #      （d.nickname），等于拿对方的名字证明自己是对方，永远通过。
    #
    # 所以加一张凭据：发帖时后端生成 16 位随机串存进 posts.owner，只回给发帖人，
    # 前端存本机；删帖、标解决都带它。昵称不再算数（重名的人太多）。
    # 老帖 owner 是空串 —— 一律当「没有凭据」，谁都删不掉（那是别人的历史数据，
    # 本来也不该让这台手机删）。
    owner = secrets.token_hex(8)
    cols = ("nickname,kind,region,text,images,thumb,tags,circle,"
            "review_status,owner,created_at")
    vals = (nickname, kind, region, (text or "").strip(),
            json.dumps(pics, ensure_ascii=False) if pics else None,
            th, (tags or "")[:128], (circle or "")[:32], "ok", owner, _now())
    try:
        with _conn() as c:
            with c.cursor() as cur:
                try:
                    cur.execute(
                        "INSERT INTO posts (" + cols + ")"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", vals)
                except Exception as e:
                    # owner 列没建上（上线时那条 ALTER 被静默吞了）→ 不能因此让老人发不出帖。
                    # 退回旧列集照发，只是这条没有凭据：他自己也删不掉，界面不会长出「删掉这条」。
                    # 报错留在日志里，不要变成「按钮点了没反应」那种无声的坏。
                    if "owner" not in str(e).lower():
                        raise
                    print("[db] posts.owner 缺列，本次发帖退回旧列集：", e, flush=True)
                    cur.execute(
                        "INSERT INTO posts (nickname,kind,region,text,images,thumb,tags,"
                        "circle,review_status,created_at)"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", vals[:-2] + vals[-1:])
                    owner = ""
                pid = cur.lastrowid
                # owner 只在这一次响应里出去 —— 列表和详情都不带（带了就等于公开凭据）。
                return {"id": pid, "kind": kind, "text": (text or "").strip(),
                        "images": pics, "thumb": th or "",
                        "tags": tags or "", "circle": circle or "",
                        "owner": owner}, ""
    except Exception:
        _mark_down()
        return None


def pending_posts():
    """待审队列。

    2026-12-10 起新帖不再进这条队列（审核改成发帖当场做，见 moderation.py），
    这里只用来清历史遗留的 queued 记录。接口留着，是为了不破坏已有的断言与运营脚本。

    顺带记一笔历史原因：当初另起 queued 而不是复用 pending，
    是因为 pending 的语义是「被举报，从热门撤下、列表里看不见」。
    新帖用同一个状态，老人发完就找不到自己的帖子，会以为没发出去、再发一遍
    —— 这是最伤信任的一种失败。
    """
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "SELECT " + _LIST_COLS + " FROM posts"
                    " WHERE review_status='queued' AND taken_down=0"
                    " ORDER BY created_at DESC LIMIT 50")
                return [_post_dict(r) for r in cur.fetchall()]
    except Exception:
        _mark_down()
        return []


def approve(pid):
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute("UPDATE posts SET review_status='ok' WHERE id=%s", (int(pid),))
                return cur.rowcount > 0
    except Exception:
        _mark_down()
        return False


def posts_by_ids(ids, owners=None):
    """「我的帖子」：按本机记下的一串 id 反查（2026-12-10）。

    为什么不按昵称查：老人端没有登录，昵称是他随口说的称呼，重名的太多，
    按昵称查会把别人的帖子端到他面前 —— 那不是小毛病，是给错人的东西。

    2026-12-13 加 owners：光凭 id 也不够。本机那串 id 一旦混进别人的 id，
    「我的帖子」里就会出现别人的帖子（社区那边同一件事长了「删掉这条」）。
    传了 owners 映射就逐条比凭据，对不上的直接跳过；没传则照旧（老调用方不破）。
    查不到的 id 直接跳过（帖子可能被删了），不让整个列表因为一条坏 id 变空。
    """
    want = []
    for x in ids or []:
        try:
            n = int(x)
        except Exception:
            continue
        if n > 0 and n not in want:
            want.append(n)
    if not want:
        return []
    try:
        with _conn() as c:
            with c.cursor() as cur:
                ph = ",".join(["%s"] * len(want))
                cur.execute(
                    "SELECT " + _LIST_COLS + ",owner AS own FROM posts"
                    " WHERE id IN (" + ph + ")", tuple(want))
                rows = []
                for r in cur.fetchall():
                    d = _post_dict(r)
                    own = d.pop("own", "") or d.pop("owner", "")
                    if owners is not None:
                        # 凭据对不上 = 不是这台手机发的，别放进「我的」，更别给删除权。
                        # 注意「本机没这条凭据」不能拿空串去比：老帖 owner 也是空串，
                        # 一比就相等，等于又把老帖放回「我的」里（2026-12-13 踩到）。
                        have = owners.get(str(d["id"])) or ""
                        if not have or have != (own or ""):
                            continue
                    rows.append(d)
    except Exception:
        _mark_down()
        return []
    # 保持「新的在前」，前端不用再排一次
    rows.sort(key=lambda p: p.get("created_at") or "", reverse=True)
    return rows



def up(pid, viewer="我"):
    key = viewer or "我"
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "INSERT IGNORE INTO ups (post_id,viewer,created_at) VALUES (%s,%s,%s)",
                    (int(pid), key, _now()))
                already = cur.rowcount == 0
                if not already:
                    cur.execute("UPDATE posts SET up_count=up_count+1 WHERE id=%s", (int(pid),))
                cur.execute("SELECT up_count FROM posts WHERE id=%s", (int(pid),))
                row = cur.fetchone()
                if not row:
                    return None
                return {"up_count": int(row["up_count"]), "already": already}
    except Exception:
        _mark_down()
        return None


def reply(pid, text, nickname="我"):
    ok, msg = check_publish(text)
    if not ok:
        return None, msg
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute("SELECT id FROM posts WHERE id=%s", (int(pid),))
                if not cur.fetchone():
                    return None, "这条帖子不在了。"
                created = _now()
                cur.execute(
                    "INSERT INTO replies (post_id,nickname,text,created_at)"
                    " VALUES (%s,%s,%s,%s)",
                    (int(pid), nickname, (text or "").strip(), created))
                rid = int(cur.lastrowid)
                cur.execute(
                    "UPDATE posts SET reply_count=(SELECT COUNT(*) FROM replies WHERE post_id=%s) "
                    "WHERE id=%s", (int(pid), int(pid)))
                cur.execute("SELECT reply_count FROM posts WHERE id=%s", (int(pid),))
                # 回给前端刚发的那条（2026-12-15）：带 id 和时刻，才点得了赞、显示得出时间。
                return {"reply_count": int(cur.fetchone()["reply_count"]),
                        "reply": {"id": rid, "nickname": nickname,
                                  "text": (text or "").strip(),
                                  "created_at": _iso(created),
                                  "up_count": 0, "liked": False}}, ""
    except Exception:
        _mark_down()
        return None


def up_reply(pid, rid, viewer="我"):
    """给一条回应点赞（2026-12-15）。每人每条一次，重复点不涨数。"""
    key = viewer or "我"
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "SELECT id FROM replies WHERE id=%s AND post_id=%s",
                    (int(rid), int(pid)))
                if not cur.fetchone():
                    return None
                cur.execute(
                    "INSERT IGNORE INTO reply_ups (reply_id,viewer,created_at)"
                    " VALUES (%s,%s,%s)", (int(rid), key, _now()))
                already = cur.rowcount == 0
                cur.execute(
                    "UPDATE replies SET up_count=(SELECT COUNT(*) FROM reply_ups"
                    " WHERE reply_id=%s) WHERE id=%s", (int(rid), int(rid)))
                cur.execute("SELECT up_count FROM replies WHERE id=%s", (int(rid),))
                row = cur.fetchone()
                if not row:
                    return None
                return {"up_count": int(row["up_count"]), "already": already}
    except Exception:
        _mark_down()
        return None


def flag(pid, reason="", note=""):
    """骗人 / 广告类同时把帖子移出热门（review_status=pending），但不删帖。"""
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "INSERT INTO flags (post_id,reason,note,created_at) VALUES (%s,%s,%s,%s)",
                    (int(pid), reason or "", (note or "")[:200], _now()))
                if reason in ("fraud", "ad", "骗人", "广告", "这是骗人的", "这是发广告"):
                    cur.execute(
                        "UPDATE posts SET review_status='pending' WHERE id=%s", (int(pid),))
                cur.execute("SELECT COUNT(*) AS n FROM flags WHERE post_id=%s", (int(pid),))
                return {"flags": int(cur.fetchone()["n"])}
    except Exception:
        _mark_down()
        return None


def del_post(pid, by="我", owner=""):
    """软删（taken_down=1）。与 store.del_post 语义逐条对齐：只删自己的。

    2026-12-13 起「自己的」只认凭据（posts.owner），**不再认昵称**。
    原来只比对 by 与帖子昵称，而调用方传的 by 就是帖子自己的昵称 ——
    等于拿对方的名字证明自己是对方，谁的帖子都能删（用户抓到的线上 bug）。
    老帖 owner 是空串：一律拒绝，不退回昵称比对（退回去就是把洞重新打开）。
    """
    if not owner:
        return None
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "SELECT owner FROM posts WHERE id=%s AND taken_down=0", (int(pid),))
                row = cur.fetchone()
                if not row:
                    return None
                if (row["owner"] or "") != owner:
                    return None
                cur.execute("UPDATE posts SET taken_down=1 WHERE id=%s", (int(pid),))
                return {"ok": True}
    except Exception:
        _mark_down()
        return None


def solve(pid, by="", owner=""):
    """把一条求助标成「已经解决了」（2026-12-13 用户要求：已解决的帖子不该一直占资源）。

    只能标自己的：和 del_post 同一套凭据（posts.owner），**不认昵称** ——
    昵称是可以在欢迎页随便改的称呼，同一个小区重名的太多了，
    拿它当身份等于谁都能替别人把求助摘下来。
    只能标求助帖（kind='help'）：对一条闲聊标「解决了」没有意义，
    真点了也让前端别给这个按钮。
    返回 {"ok":True,"id":,"solved":True}；不是自己的 / 不是求助 / 没这条 → None。
    """
    if not owner:
        return None
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "SELECT owner,kind,solved FROM posts"
                    " WHERE id=%s AND taken_down=0", (int(pid),))
                row = cur.fetchone()
                if not row:
                    return None
                if (row["kind"] or "") != "help":
                    return None
                if (row["owner"] or "") != owner:
                    return None
                cur.execute("UPDATE posts SET solved=1 WHERE id=%s", (int(pid),))
                return {"ok": True, "id": int(pid), "solved": True}
    except Exception:
        _mark_down()
        return None


def add_feedback(text, contact=""):
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "INSERT INTO feedback (text,contact,created_at) VALUES (%s,%s,%s)",
                    ((text or "")[:1000], (contact or "")[:64], _now()))
                return {"id": cur.lastrowid}
    except Exception:
        _mark_down()
        return None


def list_feedback(limit=50):
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "SELECT id,text,contact,created_at FROM feedback ORDER BY id DESC LIMIT %s",
                    (int(limit),))
                return [{"id": r["id"], "text": r["text"], "contact": r["contact"],
                         "created_at": _iso(r["created_at"])} for r in cur.fetchall()]
    except Exception:
        _mark_down()
        return None


def add_notify(kind="", reason="", snippet="", code=""):
    """只存不推。用户第②条：不主动打电话，只发通知，不强制打扰。"""
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "INSERT INTO notify_log (kind,reason,snippet,code,created_at)"
                    " VALUES (%s,%s,%s,%s,%s)",
                    ((kind or "")[:32], (reason or "")[:120],
                     (snippet or "")[:300], (code or "")[:12], _now()))
                return {"ok": True, "id": cur.lastrowid}
    except Exception:
        _mark_down()
        return None


def list_notify(code="", limit=50):
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "SELECT id,kind,reason,snippet,code,seen,created_at AS at"
                    " FROM notify_log WHERE code=%s ORDER BY id DESC LIMIT %s",
                    ((code or "")[:12], int(limit)))
                return [dict(x) for x in cur.fetchall()]
    except Exception:
        _mark_down()
        return None


def add_complaint(kind="", text="", contact="", code=""):
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "INSERT INTO complaint (kind,text,contact,code,created_at)"
                    " VALUES (%s,%s,%s,%s,%s)",
                    ((kind or "")[:40], (text or "")[:500],
                     (contact or "")[:64], (code or "")[:12], _now()))
                return {"ok": True, "id": cur.lastrowid}
    except Exception:
        _mark_down()
        return None


def list_complaint(limit=50):
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute(
                    "SELECT id,kind,text,contact,code,handled,created_at AS at"
                    " FROM complaint ORDER BY handled, id DESC LIMIT %s", (int(limit),))
                return [dict(x) for x in cur.fetchall()]
    except Exception:
        _mark_down()
        return None


def mark_complaint(cid):
    """点一下「回过访了」。不删记录 —— 不痛快的原话删掉，复盘就没材料了。"""
    try:
        with _conn() as c:
            with c.cursor() as cur:
                cur.execute("UPDATE complaint SET handled=1 WHERE id=%s", (int(cid),))
                return bool(cur.rowcount)
    except Exception:
        _mark_down()
        return False


def status():
    """给 /healthz 看的：现场一眼知道现在到底写哪儿。"""
    _ensure_env()
    return {
        "backend": "mysql" if available() else "json",
        "host": os.environ.get("RDS_HOST", ""),
        "db": os.environ.get("RDS_DB", "ylzs"),
        "driver": "pymysql" if pymysql is not None else "",
    }
