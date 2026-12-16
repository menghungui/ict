#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 社区数据（JSON 文件存储，不依赖数据库）

为什么用 JSON 而不是 RDS/MySQL
------------------------------
这是新版的独立数据层，只为把九页里写死的演示数据变成真数据（能发帖、能顶、
能举报、能看浏览量）。单机、单进程、几十条帖子，JSON 足够，且部署零依赖。
赛题那句「关联 RDS、REDIS」在主线那边做，不在这里加复杂度。

并发：uvicorn 单 worker（会话也在内存里），这里只加一把进程内锁，
读写都在同一进程，不存在跨进程竞争。要上多 worker 必须先换数据库——已写进注释。
"""

import json
import os
import re
import secrets
import threading
import datetime

import moderation

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")
STORE = os.path.join(DATA_DIR, "v2store.json")

_LOCK = threading.RLock()

# ── 发布层拦截（三类，见整改清单 §5）────────────────────────────────
# 只拦「攻击具体人 / 暴露隐私 / 明显违法」三类，处境描述一律放行。
PHONE = re.compile(r"1[3-9]\d{9}")
IDCARD = re.compile(r"\d{17}[\dXx]")
ADDRESS = re.compile(r"\d+\s*(号楼|栋|单元|层|室|门牌)")
# 脏话不再在这张文件里另存一份（2026-12-10）：词表一旦有两份，
# 改一处漏一处，两处各说各的而一句都不报错。唯一来源是 moderation.py。

NOTICE_DEFAULT = ""   # 公告牌 2026-12-10 起不再预置内容，运营真发了才显示

# 列表里一张预览图的上限：24KB ≈ 240px 小图的三倍余量（2026-12-13）。
# 和 db._THUMB_MAX 必须是同一个数：一处 24KB、一处 24 万，两边都「看着对」，
# 而线上走哪条路决定谁生效 —— 这类「规则两份」的坑本项目已经踩过多次。
_THUMB_MAX = 24000


def _now():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def _seed():
    """首次启动时的空库（2026-12-10 起不再灌演示帖）。

    用户原话：「包括社区帖子，这些虚拟的就删掉吧，做演示视频我会自己重走所有步骤，
    以此呈现软化能力及功能作用。」
    所以这里只留一个干净的壳：一条帖子都没有，老人发什么，社区里就有什么。
    之前那 10 条（李桂兰的猫、王秀英的楼上、赵玉兰的豆角……）全部删除 ——
    演示时一开口就问「这些帖子是谁发的」，答不上来就露馅了。

    空数组不等于空页面：community.html 里有专门的空态文案，
    告诉老人「这里还没有帖子，您发一条就是头一条」。
    """
    return {
        "next_id": 1000,
        "posts": [],
        "views": {},
        "ups": {},
        "feedback": [],
        "notice": "",
    }


def load():
    with _LOCK:
        if not os.path.exists(STORE):
            os.makedirs(DATA_DIR, exist_ok=True)
            data = _seed()
            _write(data)
            return data
        with open(STORE, "r", encoding="utf-8") as f:
            data = json.load(f)
        # 老数据补字段，避免升级后 KeyError
        data.setdefault("views", {})
        data.setdefault("ups", {})
        data.setdefault("feedback", [])
        # 2026-11-24：给家属留的话（notify_log）和老人的投诉（complaint）。
        # 用 setdefault 不用 [] 常量，是为了让升级后的老数据文件也能直接读。
        data.setdefault("notify_log", [])
        data.setdefault("complaint", [])
        data.setdefault("notice", NOTICE_DEFAULT)
        data.setdefault("next_id", 1000)
        # 回应点赞（2026-12-15）：reply_ups 记「哪条回应被谁点过」，
        # next_reply_id 是回应的自增 id（老回应只有昵称/正文/时间，没有 id）。
        data.setdefault("reply_ups", {})
        data.setdefault("next_reply_id", 0)
        return data


def _write(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STORE)   # 原子替换，断电不会留半个文件


def save(data):
    with _LOCK:
        _write(data)


# ── 发布校验 ────────────────────────────────────────────────────
# 字数上限（2026-12-14 用户要求：标题 16 字、单篇正文 1000 字，防恶意刷屏）。
# 原来是一条 `len(t) > 200` 一起卡 —— 但那个 200 也管着「回应」，
# 帖子放宽到 1000 时不能顺手把回应也放到 1000：回应是搭一句话，不是写文章。
TITLE_MAX = 16
POST_MAX = 1000
REPLY_MAX = 200


def check_publish(text, max_len=REPLY_MAX, title_max=0):
    """返回 (ok, 提示)。提示是给老人看的，不是给运营看的。

    max_len：正文上限。帖子 POST_MAX(1000)，回应 REPLY_MAX(200)。
    title_max：帖子的标题上限。帖子只有一个 text 字段，标题是第一行
        （发帖页把「标题\\n正文」拼起来发），所以只能按换行拆。
        回应没有标题，传 0 就跳过这一闸。
    """
    t = (text or "").replace("\r\n", "\n").strip()
    if len(t) < 4:
        return False, "太短了，再说一句，我帮您发出去。"

    head, sep, rest = t.partition("\n")
    if title_max and sep and rest.strip():
        h = head.strip()
        if len(h) > title_max:
            return False, "标题最多 %d 个字，您写了 %d 个。短一点，邻居一眼就看得明白。" % (title_max, len(h))
        body = rest.strip()
    else:
        body = t

    if len(body) > max_len:
        return False, "这一条最多 %d 个字，您写了 %d 个。写不下的话，可以分两次发。" % (max_len, len(body))
    if PHONE.search(t) or IDCARD.search(t):
        return False, "这条里有电话号码或者身份证号，发出去会被人乱打。您把号码去掉，我马上发。"
    if ADDRESS.search(t):
        return False, "这条里写了门牌号，别人能看到。把号码去掉，写「我家」就行。"
    # 脏话走 moderation（2026-12-10）：那边认得出打码、拆字、全角，
    # 也认得出「我妈的药」不是骂人。这里只负责把它接住。
    hit = moderation.local_hit(t)
    if hit:
        return False, moderation.REASON
    return True, ""


# ── 输出适配 ────────────────────────────────────────────────────
def _hours(created_at):
    try:
        t = datetime.datetime.fromisoformat(created_at)
    except Exception:
        return 0.0
    return round((datetime.datetime.now() - t).total_seconds() / 3600.0, 1)


def to_card(p):
    """给前端的卡片字段。

    同时给两套名字：规范名（nickname/view_count/…）和旧名（name/view/up/reply/hours）。
    旧名是 community.html 已经在用的，前端一行不用改就能接上；
    规范名是给后续接口和队友看的。两边都在，谁都不用改。
    """
    hours = _hours(p.get("created_at", ""))
    return {
        "id": p["id"],
        "nickname": p["nickname"], "name": p["nickname"],
        "text": p["text"],
        "kind": p["kind"],
        "region": p["region"],
        "view_count": p["view_count"], "view": p["view_count"],
        "up_count": p["up_count"], "up": p["up_count"],
        "reply_count": p.get("reply_count", 0), "reply": p.get("reply_count", 0),
        "created_at": p.get("created_at", ""),
        "hours": hours,
        "taken_down": p.get("taken_down", False),
        "review_status": p.get("review_status", "ok"),
        # 列表里只给「有几张」+ 一张缩略图，不给图本体（2026-12-10）。
        # 一张压过的图 80–200KB，一条帖子 20 张，一屏 10 条就是二三十 MB。
        # 列表要的是能滚得动，不是能看图；缩略图是 240px 小图，约 8KB。
        #
        # 2026-12-12：pic_count 不能在这儿重算。
        # db.feed 的列表查询根本不 select images（故意省流量），
        # 只给了 has_pic 算好的 pic_count；这里再拿空 images 重算一遍，
        # 就把 1 覆盖成 0 —— 列表上「有图」的标永远不出现。
        # 规则：上游给过 pic_count 就信上游，没给才自己数。
        "pic_count": (p["pic_count"] if p.get("pic_count") is not None
                      else len([x for x in (p.get("images") or []) if isinstance(x, str)])),
        # 体积闸（2026-12-13）：和 db._post_dict 里那条同一个数、同一个理由 ——
        # 线上一条 224KB 的 thumb 把整个社区拖到 21–30 秒，前端超时后报「连不上」。
        # 两条存储路径各写一份（JSON 路 / MySQL 路），这里漏了就只有一半生效，
        # 而两边看起来都对（第 57 条那个毛病）。
        "thumb": (p.get("thumb") or "") if len(p.get("thumb") or "") <= _THUMB_MAX else "",
        # 求助帖「已经解决了」（2026-12-13）。两种存储路径都必须带这个键，
        # 漏了的话前端只能按 undefined 判假 —— 已解决的帖子会继续挂在求助区。
        "solved": bool(p.get("solved", False)),
        "tags": p.get("tags", ""),
        "circle": p.get("circle", ""),
    }


def feed(level="community"):
    """三段分区。规则来自算法契约 §5.5，阈值写在这里一处，别散到前端。

    热榜（2026-12-13 改）：**24 小时内发的**帖子，按浏览量从多到少取前 10。
    求助：所有还没标「已解决」的求助帖，挂得最久的在最前，最多 10 条。
    最新：纯时间倒序，只放本小区（+周边），不跟地域切换。
    """
    if _db_on():
        r = _db.feed(level)
        if r is not None:
            return r
    data = load()
    posts = [p for p in data["posts"] if not p.get("taken_down")]
    # 被举报成「骗人 / 广告」的移出热门候选池，但帖子本身留着（处境描述不该被删）
    fine = [p for p in posts if p.get("review_status") != "pending"]
    allow = {"community": {"community"},
             "city": {"community", "city"},
             "nation": {"community", "city", "nation"}}.get(level, {"community"})

    # 热榜池（2026-12-13 用户要求「按浏览量排，名字叫社区24小时热榜」）：
    #   ① 窗口真是 24 小时 —— 名字里写着 24 小时，实现里放宽成三天，
    #      就是名称与实现两套话（第 12 条族）。
    #      注意 _hours 认不出时间时回 0.0（等于「刚发的」），这类坏数据会进榜 ——
    #      故意的：把它踢出去等于让一条真帖子凭空消失，比多排一条糟。
    #   ② 门槛从「浏览 ≥20」降到「≥1」：24 小时内的新帖本来就少，
    #      再要 20 个人看过，老人刚发的一条永远进不了榜，看着就是「这榜不动」。
    #   ③ 排序改成浏览量优先 —— 原来顶数优先，是「点赞榜」，不是「浏览榜」。
    pool = [p for p in fine
            if p["region"] in allow and p.get("view_count", 0) >= 1
            and 0 <= _hours(p.get("created_at", "")) <= 24]
    hot = sorted(pool, key=lambda p: (-p.get("view_count", 0), -p.get("up_count", 0)))[:10]

    pending = [p for p in posts
               if p["kind"] == "help" and not p.get("solved")]
    # 挂得最久的排最前。用「距今几小时」倒着排，不用字符串比大小 ——
    # 库里的时间有两种写法（带 T / 带空格），直接比字符串会排成乱的。
    pending = sorted(pending, key=lambda p: -_hours(p.get("created_at") or ""))[:10]

    latest = [p for p in posts if p["region"] in allow]
    latest = sorted(latest, key=lambda p: p.get("created_at", ""), reverse=True)

    return {
        "level": level,
        "notice": data.get("notice", NOTICE_DEFAULT),
        "hot": [to_card(p) for p in hot],
        "pending": [to_card(p) for p in pending],
        "latest": [to_card(p) for p in latest],
    }


def get_post(pid, viewer="", owner=""):
    if _db_on():
        r = _db.get_post(pid, viewer, owner)
        if r is not None:
            return r
    data = load()
    for p in data["posts"]:
        if p["id"] == int(pid):
            if p.get("taken_down"):       # 删掉的帖，连直接改 URL 也进不来
                return None
            if viewer:
                day = datetime.date.today().isoformat()
                key = "%s|%s" % (viewer, day)
                seen = data["views"].setdefault(str(p["id"]), [])
                if key not in seen:
                    seen.append(key)
                    if len(seen) > 500:
                        del seen[:200]
                    p["view_count"] = p.get("view_count", 0) + 1
                    save(data)
            out = to_card(p)
            # 自己发的才给「删掉」（2026-12-13）。与 db.get_post 同一个口径：
            # 只认发帖时那张凭据，昵称不算数 —— 昵称是他在欢迎页随便填的称呼。
            out["mine"] = bool(owner) and (p.get("owner") or "") == owner
            # 详情才带图。列表那一层永远不带 —— 见 to_card 里 pic_count 那段。
            out["images"] = [x for x in (p.get("images") or []) if isinstance(x, str)][:20]
            # 回应（2026-12-15）：补上 id / 点赞数 / 我点过没有。
            # 老回应没有 id 的在这里补；liked 按 viewer 现算，不写回文件。
            if _reply_ids(data):
                save(data)
            rups = data.get("reply_ups") or {}
            reps = []
            for r in (p.get("replies") or []):
                item = dict(r)
                item["up_count"] = int(item.get("up_count") or 0)
                item["liked"] = bool(viewer) and viewer in (rups.get(str(item.get("id"))) or [])
                reps.append(item)
            out["replies"] = reps
            out["flags"] = len(p.get("flags", []))
            return out
    return None


def add_post(text, kind="chat", nickname="我", region="community",
             images=None, thumb="", tags="", circle=""):
    if _db_on():
        r = _db.add_post(text, kind, nickname, region,
                         images=images, thumb=thumb, tags=tags, circle=circle)
        if r is not None:
            return r
    ok, msg = check_publish(text, max_len=POST_MAX, title_max=TITLE_MAX)
    if not ok:
        return None, msg
    if kind not in ("help", "chat", "notice"):
        kind = "chat"
    pics = [x for x in (images or []) if isinstance(x, str)][:20]
    th = thumb if isinstance(thumb, str) and thumb.startswith("data:image/") \
        and len(thumb) <= 300_000 else ""
    data = load()
    pid = data.get("next_id", 1000)
    data["next_id"] = pid + 1
    owner = secrets.token_hex(8)
    data["posts"].append(dict(
        id=pid, nickname=nickname, kind=kind, region=region,
        text=text.strip(), view_count=0, up_count=0, reply_count=0,
        created_at=_now(), replies=[], taken_down=False,
        # 2026-12-10：审核改成发帖当场做（moderation），过了就直接上社区。
        # 不再存 queued —— 那会让老人在「我的」里一直看到「正在让人看一眼」，
        # 而那条队列根本没人会去看。
        review_status="ok", flags=[],
        images=pics, thumb=th, tags=(tags or "")[:128], circle=(circle or "")[:32],
        # 2026-12-13：求助帖的「已解决」标记。新帖一律 False（还没解决）。
        solved=False,
        # 删帖凭据（2026-12-13）。与 db.add_post 同一套：发帖时生成、只回这一次、
        # 列表和详情都不带。没有它就只能靠昵称认人 —— 而前端传的昵称是帖子自己的。
        owner=owner,
    ))
    save(data)
    return {"id": pid, "kind": kind, "text": text.strip(),
            "images": pics, "thumb": th, "tags": tags or "", "circle": circle or "",
            "solved": False, "owner": owner}, ""


def pending_posts():
    """待审队列。db 空列表也要能退回 JSON —— 所以不能只看返回值真假，
    只有拿到非空才返回；空的时候交给下面的文件存储再查一遍。"""
    if _db_on():
        r = _db.pending_posts()
        if r:
            return r
    data = load()
    return [p for p in data["posts"]
            if p.get("review_status") == "queued" and not p.get("taken_down")]


def posts_by_ids(ids, owners=None):
    """「我的帖子」（2026-12-10）。与 db.posts_by_ids 同一口径：
    查不到的 id 跳过、按时间新的在前。哪一边漏了，前端只看到空列表，
    一个错都不报 —— 所以两边必须同时改。

    2026-12-13 加 owners：凭据对不上的一律跳过（本机 id 列表里混进别人的 id，
    就会把别人的帖子当成「我的」，社区那边同一件事长出「删掉这条」）。
    """
    if _db_on():
        r = _db.posts_by_ids(ids, owners)
        if r:
            return r
    want = set()
    for x in ids or []:
        try:
            want.add(int(x))
        except Exception:
            continue
    data = load()
    out = []
    for p in data["posts"]:
        if p.get("id") not in want:
            continue
        if owners is not None:
            # 本机没这条凭据 ≠ 凭据匹配。老帖 owner 是空串，空串比空串会相等，
            # 那样老帖又回到「我的」里了（2026-12-13 与 db 侧同轮踩到）。
            have = owners.get(str(p.get("id"))) or ""
            if not have or have != (p.get("owner") or ""):
                continue
        out.append(to_card(p))
    out.sort(key=lambda p: p.get("created_at") or "", reverse=True)
    return out


def approve(pid):
    if _db_on():
        if _db.approve(pid):
            return True
    data = load()
    for p in data["posts"]:
        if p["id"] == int(pid):
            p["review_status"] = "ok"
            save(data)
            return True
    return False


def up(pid, viewer="我"):
    if _db_on():
        r = _db.up(pid, viewer)
        if r is not None:
            return r
    data = load()
    for p in data["posts"]:
        if p["id"] == int(pid):
            key = viewer or "我"
            lst = data["ups"].setdefault(str(p["id"]), [])
            if key in lst:
                return {"up_count": p.get("up_count", 0), "already": True}
            lst.append(key)
            p["up_count"] = p.get("up_count", 0) + 1
            save(data)
            return {"up_count": p["up_count"], "already": False}
    return None


def _reply_ids(data):
    """给老回应补上 id 和 up_count（2026-12-15）。

    加点赞前，JSON 里的回应只有昵称/正文/时间 —— 没有 id 就点不了赞。
    这里只补不改：已有的 id 一律不动，否则点过赞的记录会对到别人身上。
    返回是否有改动（调用方据此决定要不要落盘）。
    """
    changed = False
    mx = 0
    for p in data.get("posts", []):
        for r in (p.get("replies") or []):
            try:
                rid = int(r.get("id") or 0)
            except Exception:
                rid = 0
            if rid > mx:
                mx = rid
    nid = max(mx, int(data.get("next_reply_id") or 0))
    for p in data.get("posts", []):
        for r in (p.get("replies") or []):
            if not r.get("id"):
                nid += 1
                r["id"] = nid
                changed = True
            if "up_count" not in r:
                r["up_count"] = 0
                changed = True
    if nid != int(data.get("next_reply_id") or 0):
        data["next_reply_id"] = nid
        changed = True
    return changed


def reply(pid, text, nickname="我"):
    if _db_on():
        r = _db.reply(pid, text, nickname)
        if r is not None:
            return r
    ok, msg = check_publish(text)
    if not ok:
        return None, msg
    data = load()
    _reply_ids(data)
    for p in data["posts"]:
        if p["id"] == int(pid):
            nid = int(data.get("next_reply_id") or 0) + 1
            data["next_reply_id"] = nid
            one = dict(id=nid, nickname=nickname, text=text.strip(),
                       created_at=_now(), up_count=0)
            p.setdefault("replies", []).append(one)
            p["reply_count"] = len(p["replies"])
            save(data)
            # 把刚发的这条原样回给前端（2026-12-15）：里面带着 id 和时刻，
            # 页面上刚发的那句才点得了赞、才显示得出时间。
            return {"reply_count": p["reply_count"],
                    "reply": dict(one, liked=False)}, ""
    return None, "这条帖子不在了。"


def up_reply(pid, rid, viewer="我"):
    """给一条回应点赞（2026-12-15）。同一个 viewer 同一条只算一次。"""
    if _db_on():
        r = _db.up_reply(pid, rid, viewer)
        if r is not None:
            return r
    key = viewer or "我"
    data = load()
    if _reply_ids(data):
        save(data)
    for p in data.get("posts", []):
        if p.get("id") == int(pid) and not p.get("taken_down"):
            for rep in (p.get("replies") or []):
                if rep.get("id") == int(rid):
                    lst = data.setdefault("reply_ups", {}).setdefault(str(rid), [])
                    if key in lst:
                        return {"up_count": len(lst), "already": True}
                    lst.append(key)
                    rep["up_count"] = len(lst)
                    save(data)
                    return {"up_count": len(lst), "already": False}
            return None
    return None


def flag(pid, reason="", note=""):
    """举报：只记录，不自动删帖、不显示举报人数（契约 §5.5.7）。

    骗人类的举报会同时把这条移出热门（标记 review_status=pending），
    并在前端引导老人去问小智三问——但帖子本身留着，因为处境描述不该被删。
    """
    if _db_on():
        r = _db.flag(pid, reason, note)
        if r is not None:
            return r
    data = load()
    for p in data["posts"]:
        if p["id"] == int(pid):
            p.setdefault("flags", []).append(
                dict(reason=reason, note=note, at=_now()))
            if reason in ("fraud", "ad"):
                p["review_status"] = "pending"
            save(data)
            return {"ok": True, "count": len(p["flags"])}
    return None


def del_post(pid, by="我", owner=""):
    """删自己的帖子：软删（taken_down=1），不物理删除。

    为什么软删而不是真删：回复、顶数、举报记录都挂在 id 上，物理删了全成孤儿，
    出了事没法追溯；软删还留了一条「删错了能捞回来」的路。
    列表、详情页都过滤 taken_down，所以老人看到的就是真没了。

    2026-12-13：只认凭据（owner），**不再认昵称**。原因见 db.del_post ——
    原来比对 by 与帖子昵称，而调用方传的 by 就是帖子自己的昵称，等于不校验。
    老帖没有凭据（owner 为空），一律拒绝；不退回昵称比对（退回去就是重新开洞）。
    """
    if not owner:
        return None
    if _db_on():
        r = _db.del_post(pid, by, owner)
        if r is not None:
            return r
        if _db_on():          # 库还在线，说明是真没有 / 不是他的，别再落到下面去误删
            return None
    data = load()
    for p in data["posts"]:
        if p["id"] == int(pid):
            if (p.get("owner") or "") != owner:
                return None
            p["taken_down"] = True
            save(data)
            return {"ok": True}
    return None


def solve(pid, by="", owner=""):
    """标「已经解决了」。与 db.solve 逐条一致：只能标自己的求助帖（凭据认人）。

    为什么不去掉「只能标自己的」这层：标解决 = 把这条从求助区摘下来。
    别人能替他摘，等于有人可以不声不响地让他的求助消失 —— 那是伤害，不是帮助。
    """
    if not owner:
        return None
    if _db_on():
        r = _db.solve(pid, by, owner)
        if r is not None:
            return r
        if _db_on():          # 库还在线：说明真没有 / 不是他的 / 不是求助，别再落到文件上
            return None
    data = load()
    for p in data["posts"]:
        if p["id"] == int(pid):
            if (p.get("kind") or "") != "help":
                return None
            if (p.get("owner") or "") != owner:
                return None
            p["solved"] = True
            save(data)
            return {"ok": True, "id": int(pid), "solved": True}
    return None


def add_feedback(text, contact=""):
    if _db_on():
        r = _db.add_feedback(text, contact)
        if r is not None:
            return r
    t = (text or "").strip()
    if len(t) < 2:
        return None, "说一句就行。"
    data = load()
    data["feedback"].append(dict(text=t, contact=contact, at=_now(), by="me"))
    save(data)
    return {"ok": True, "total": len(data["feedback"])}, ""


def list_feedback():
    if _db_on():
        r = _db.list_feedback()
        if r is not None:
            return r
    data = load()
    return list(reversed(data["feedback"]))[:30]

def add_notify(kind="", reason="", snippet="", code=""):
    """给家属留一条。这是「转述」的真正落地，不是口头承诺。

    为什么只写一条记录、不发短信不打电话：用户 2026-11-24 第②条原话
    「AI 不可主动给子女打电话等冒犯行为，可选择发送通知，但绝不可强制打扰」。
    所以这里只做「存下来」，让家属自己打开页面看，不主动敲任何人的门。

    code 是老人本机生成的六位家庭码：家属拿同一个码打开 family.html 就能看。
    没有账号系统，因为老人记不住密码，而这件事不能卡在登录上。
    """
    data = load()
    item = {
        "id": len(data["notify_log"]) + 1,
        "at": _now(),
        "kind": (kind or "")[:32],
        "reason": (reason or "")[:120],
        "snippet": (snippet or "")[:300],
        "code": (code or "")[:12],
        "seen": 0,
    }
    data["notify_log"].append(item)
    save(data)
    return {"ok": True, "id": item["id"]}, ""


def list_notify(code="", limit=50):
    """家属那页用的。认码不认人：没有码就什么都不返回，避免翻到别人家的事。"""
    c = (code or "").strip()
    if len(c) < 4:
        return []
    if _db_on():
        r = _db.list_notify(c, limit)
        if r is not None:
            return r
    data = load()
    got = [x for x in data["notify_log"] if (x.get("code") or "") == c]
    return list(reversed(got))[:limit]


def add_complaint(kind="", text="", contact="", code=""):
    """老人的投诉。有情绪要给他一个出口，而且这个出口要真的通到人那儿。"""
    t = (text or "").strip()
    if len(t) < 2 and not (kind or "").strip():
        return None, "说一句就行，不用说得整齐。"
    if _db_on():
        r = _db.add_complaint(kind, t, contact, code)
        if r is not None:
            return r, ""
    data = load()
    data["complaint"].append(dict(kind=(kind or "")[:40], text=t[:500],
                                  contact=(contact or "")[:64],
                                  code=(code or "")[:12], at=_now()))
    save(data)
    return {"ok": True, "total": len(data["complaint"])}, ""


def list_complaint(limit=50):
    """运营后台看的列表。没回访过的排前面 —— 前台要先把人哄住，不是先看日记。"""
    if _db_on():
        r = _db.list_complaint(limit)
        if r is not None:
            return r
    data = load()
    # json 模式没有自增主键：插入顺序就是 id，用下标 + 1 补出来，
    # 让「回过访了」那颗按钮在两种存储下都能定位到同一条。
    rows = []
    for i, x in enumerate(data["complaint"]):
        one = dict(x)
        one["id"] = i + 1
        one.setdefault("handled", 0)
        rows.append(one)
    rows.reverse()
    rows.sort(key=lambda r: int(r.get("handled") or 0))   # 没回访的排前面
    return rows[:limit]


def mark_complaint(cid):
    """运营点「回过访了」。只改标记，不删原话 —— 原话是复盘材料。"""
    if _db_on() and _db.mark_complaint(cid):
        return True
    data = load()
    try:
        idx = int(cid) - 1
    except (TypeError, ValueError):
        return False
    if 0 <= idx < len(data["complaint"]):
        data["complaint"][idx]["handled"] = 1
        save(data)
        return True
    return False


# ── RDS（MySQL）分派 ────────────────────────────────────────────
# 为什么放在文件最末：db.py 反过来 `from store import ...` 借 NOTICE_DEFAULT
# 和 check_publish。放文件开头会循环引用到「还没定义」的常量，启动就报错。
# 函数体在运行时才查 _db，所以放最后一样有效。
try:
    import db as _db
except Exception:                                     # 驱动没装／文件缺失
    _db = None


def _db_on():
    """RDS 可用且配置齐才走数据库；任何一步不满足都退回下面的 JSON 实现。"""
    if _db is None:
        return False
    try:
        return _db.available()
    except Exception:
        return False
