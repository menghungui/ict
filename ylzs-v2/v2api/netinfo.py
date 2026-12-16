#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""联网查一层 —— 老人问「网上怎么说」，从这里出。

## 这一层解决什么问题
2026-12-11 用户提的要求：「小智小包必须有联网获取信息的能力」。
之前项目里能联网的地方只有三处，而且都是**固定用途**：
    weather.py    问天气 → 中央气象台现取
    anti_live.py  每天一条防骗 → 辟谣平台 + 警察网
    factbook.py   86 条常识 → 本地词表
老人问「养老金今年涨了吗」「今天有什么大事」，一条都接不上，回兜底
「嗯，您慢慢说」。听着在听，其实一个字没答。

## 源怎么选的（2026-12-11 本机现跑，不是查资料抄的）
| 源 | 实测 | 用不用 | 为什么 |
|---|---|---|---|
| 中央气象台 nmc.cn | 200 / 0.8s | 已用（weather.py） | 官方，结构化 |
| 必应网页搜索 format=rss | 200 / 4.3s | **不用** | 问「大白菜今天多少钱」返回「大（汉语文字）_百度百科」；问「郑州天气」返回别处 12 月 8 日的天气。念给老人就是答错事 |
| 新华网时政 RSS | 200 / 174KB | **不用** | 条目全是 2022-12 的，早已停更 |
| 人民网时政/社会 RSS | 200 / 382KB | **不用** | 条目停在 2025-06-05 |
| 60s.viki.moe | 本机 200 / 2.3s；**2026-12-11 服务器与本机同时 429** | 用（多源里的第一顺位）| 结构化 JSON，每条带发布机构；日期字段可校验 |

后三条栽在同一个坑上：**能连上不等于内容新鲜**。所以本文件有一段
`_fresh()`：日期不是今天或昨天，一律当「没取到」。宁可不念，不许念旧闻 ——
一条两年前的「疫情优化」，念给老人听比不说话糟得多。

## 429 这一课（2026-12-11，用户部署后自查时发现）

服务器上 `curl` 那条连通性检查回来的是 `429 1.091602s`，不是 `200`。
429 = **对方限流**（"error code: 1027"），不是我们网不通；本机同一时刻也是 429。
所以：

1. **`why` 必须把「排队」和「不通」分开**。老人听见「网上不通」会以为自家
   宽带坏了，去拔路由器；听见「那头问的人太多」，他知道等一会儿就行。
2. **一个源不够**。同一个接口被限流时，换一个镜像往往还通 —— 所以改成
   `SRC_LIST` 顺次试，第一个成功的就用。
3. **全被限流时，宁可念旧的、把日期说清**。磁盘里存着前几天的原话，
   念出来并说明「这是 12 月 10 号的」= 诚实且有用；说「我查不着」= 什么都没给。
   前提是**日期念出来**，不许把旧的当今天的糊过去。
4. 失败后 **120 秒内不再打网络**。越打越被限流，而老人连问三遍
   「今天有啥新闻」是常事。

## 三条纪律（照 anti_live.py）
1. **不编**。取不到就 ok:False，话术明说「这回没查着」，并给一个真能问的渠道。
2. **不总结成结论**。只念源里真有的那一条原话，不改写成「专家说」。
3. **说清是哪儿来的**。返回体 `src` 带机构名和链接；话术里点名是哪个部门说的。

第 2 条不是洁癖：网上搜到的标题党，一旦被我们改写成一句肯定的结论，
老人会当成「小智说的」，出事就是我们担。原样转述，他还能自己判断。

## 不碰什么
症状、急症、防骗、钱被人骗走 —— 那些层比这一层早跑，这里**只做"有没有上网查过"这一件事**。
`_body_ok()` 会在句子里有身体不适时主动让路，理由见那一段注释。
"""

from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

__all__ = ["news", "topic", "answer", "status"]

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
CACHE = os.path.join(DATA, "net.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

SRC_NEWS = "https://60s.viki.moe/v2/60s"

# 顺次试。同一个聚合接口被限流时，换镜像常常还通 —— 一个源不够。
# 顺序有意义：第一顺位是实测格式最稳的那个，第二是它的镜像。
#
# **为什么不塞第三个同类源**（比如 vvhan 的 60s json）：
# 它的返回体里没有日期字段，我们**没法校验新不新**。
# 一个不能校验日期的源，等于允许自己念旧闻 —— 这正是文件头那张表栽的坑。
# 要加第三源，先证明它带可校验的发布日期（MEMORY 第 37 条）。
SRC_LIST = (
    "https://60s.viki.moe/v2/60s",
    "https://60s-api.viki.moe/v2/60s",
)

# 备用源：中国新闻网滚动新闻 RSS（2026-12-11 本机实测 200、17KB、
# 首条 pubDate = 当天 20:07，确实是活的）。为什么要它：
# 上面那两个聚合接口在华为云这台服务器的出口 IP 上被 Cloudflare 挡了
# （429 / "error code: 1027"），换镜像也一样 —— 按 IP 挡的，换不了的。
# RSS 的好处是**每一条自带 pubDate**，正好能过 `_fresh()` 那道闸；
# 坏处是只有标题、没有摘要（所以我们只念标题，不替它总结）。
SRC_RSS = (
    "https://www.chinanews.com.cn/rss/society.xml",
    "https://www.chinanews.com.cn/rss/china.xml",
)

TTL = 20 * 60          # 同一个问题 20 分钟内不再打网络
RETRY_SEC = 120        # 这一次没取着，两分钟内别再去撞（越撞越被限流）
HIST_DAYS = 8          # 历史留 8 天，够回答「这几天有没有提」

_lock = threading.Lock()
_mem = {"at": 0.0, "date": "", "news": [], "ok": False, "why": "", "old": False}


# ── 日期 ─────────────────────────────────────────────────────────
def _today():
    return datetime.date.today()


def _fresh(date_str):
    """这条数据还算不算新鲜：今天或昨天。

    为什么放宽到昨天：跨零点那几分钟，源站可能还没换日 —— 那时候说
    「今天没新闻」是假话，说昨天的才诚实。再往前就不行了。
    """
    try:
        d = datetime.date.fromisoformat(str(date_str)[:10])
    except (TypeError, ValueError):
        return False
    return ( _today() - d).days <= 1


def _cndate(date_str):
    """2026-12-11 → 12 月 11 号。念日期时不许念成「二零二六减十二减十一」。"""
    try:
        d = datetime.date.fromisoformat(str(date_str)[:10])
    except (TypeError, ValueError):
        return ""
    return "%d 月 %d 号" % (d.month, d.day)


# ── 取数 ─────────────────────────────────────────────────────────
def _get(url, timeout=6.0):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# 限流码。403 也放进来：有的免费接口对云服务器 IP 直接 403（云厂商网段常被当爬虫）。
_BUSY_CODE = (403, 429, 503)


def _fetch(url):
    """取一个源。返回 (data, why)。

    why:  ""    取到了
          busy  对方限流 / 拦了云服务器 IP  → 话术必须是「问的人多」，不是「网坏了」
          error 压根连不上

    为什么单独分出 busy：这两个错对老人的意思完全相反。
    说「网上不通」，他会去拔路由器、打运营商电话；
    说「那头问的人多」，他知道等一会儿就行 —— 而且这话是真的。
    """
    try:
        return _get(url), ""
    except urllib.error.HTTPError as e:
        code = int(getattr(e, "code", 0) or 0)
        return None, ("busy" if code in _BUSY_CODE else "error")
    except Exception:                            # noqa: BLE001
        return None, "error"


def _get_text(url, timeout=8.0):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/xml, text/xml",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _pub_iso(s):
    """RSS 的 pubDate 换成 2026-12-11 这种。两种格式都要认：

    中新网给的是 `Fri, 11 Dec 2026 20:07:31 +0800`（RFC 822），
    人民网那种是 `2025-06-05 20:50:18`。认不出来就返回空 —— 空会被
    `_fresh()` 判成不新鲜，也就是「没取到」，不会硬念。
    """
    s = str(s or "").strip()
    if not s:
        return ""
    try:
        from email.utils import parsedate_to_datetime
        d = parsedate_to_datetime(s)
        if d is not None:
            return d.astimezone(datetime.timezone(datetime.timedelta(hours=8))
                                ).date().isoformat() if d.tzinfo else d.date().isoformat()
    except (TypeError, ValueError):
        pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return "%s-%s-%s" % (m.group(1), m.group(2), m.group(3))
    return ""


def _rss_items(url):
    """RSS 里的 (标题, 日期)。**不解析摘要** —— 我们只念原文标题，
    不自作聪明把正文缩成一句结论（文件头第 2 条纪律）。"""
    import html as _html
    try:
        raw = _get_text(url)
    except Exception:                     # noqa: BLE001
        return []
    out = []
    for it in re.findall(r"<item>(.*?)</item>", raw, re.S)[:40]:
        m = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it, re.S)
        d = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        title = _html.unescape((m.group(1) if m else "")).strip()
        date = _pub_iso(d.group(1) if d else "")
        if title and date:
            out.append((title, date))
    return out


def _load():
    try:
        with open(CACHE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(store):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(store, f, ensure_ascii=False, indent=1)
    except OSError:
        pass       # 存不下也能跑：内存里有，只是重启后要重新取


def refresh(force=False):
    """取今天的要闻。返回 {"ok","date","news","why","old","src"}。

    返回 ok:False 的四种情形，话术完全不同，所以 `why` 要分清：
      busy   对方限流 —— 不是我们的网坏了，过一会儿还能查
      stale  源站给的是旧日期 —— 说明它可能停更了，不能念
      empty  取到了但一条都没有
      error  网都不通

    `old`:True 表示这是**前几天存下来的原话**，不是今天的。
    这时 `ok` 仍是 True（有话可念），但 `date` 是那份旧数据的日期，
    话术里必须把这个日期念出来 —— 糊过去就是把旧闻当新闻。
    """
    now = time.time()
    with _lock:
        if (not force and _mem["ok"] and now - _mem["at"] < TTL
                and _fresh(_mem["date"])):
            return dict(_mem)

    with _lock:
        # 上一次就没取着：两分钟内别再撞同一个接口。
        # 老人连问三遍「今天有啥新闻」是常事，每问一遍打三次网络，
        # 只会让限流更久（我们这个 IP 现在就是被限着的）。
        if (not force and _mem["at"] and now - _mem["at"] < RETRY_SEC
                and not _mem["ok"]):
            return dict(_mem)

    store = _load()
    today = _today().isoformat()

    # 缓存里已经有今天的，且不过期 → 直接给，不打网络
    cached = (store.get("days") or {}).get(today) or {}
    if (not force and cached.get("news")
            and now - float(store.get("at") or 0) < TTL):
        out = {"ok": True, "date": today, "news": cached["news"], "why": "",
               "old": False, "src": store.get("src") or SRC_LIST[0],
               "at": float(store.get("at") or 0)}
        with _lock:
            _mem.update(out)
        return out

    fail = {"busy": False, "stale": False, "empty": False, "error": False}
    for url in SRC_LIST:
        raw, why = _fetch(url)
        if why:
            fail[why] = True
            continue

        data = (raw or {}).get("data")
        # 返回体可能被改成列表形态 —— 那就不认（认不出日期＝没法判新旧）
        if not isinstance(data, dict):
            fail["stale"] = True
            continue

        date = str(data.get("date") or "")
        news = [str(x).strip() for x in (data.get("news") or []) if str(x).strip()]

        if not _fresh(date):
            fail["stale"] = True           # 能连上、内容是旧的 → 当没取到
            continue
        if not news:
            fail["empty"] = True
            continue

        out = {"ok": True, "date": date, "news": news, "why": "",
               "old": False, "src": url}
        days = store.get("days")
        days = days if isinstance(days, dict) else {}
        days[date] = {"news": news}
        # 只留最近 HIST_DAYS 天，别让这个文件慢慢长到几兆
        keep = sorted(days)[-HIST_DAYS:]
        store["days"] = {k: days[k] for k in keep}
        store["at"] = now
        store["src"] = url
        _save(store)
        with _lock:
            _mem.update({"at": now, "date": date, "news": news, "ok": True,
                         "why": "", "old": False})
        return out

    # 聚合接口一个都不通 → 换中新网 RSS。为什么这条顺位在后：
    # RSS 只有标题、没有机构摘要，念出来不如要闻那条像话；但只要 60s 通，就用 60s。
    rss = []
    seen = set()
    rss_saw_any = False
    for url in SRC_RSS:
        for title, date in _rss_items(url):
            rss_saw_any = True
            if not _fresh(date) or title in seen:
                continue
            seen.add(title)
            rss.append((title, date))
        if len(rss) >= 40:
            break

    if rss_saw_any and not rss:
        fail["stale"] = True        # 只有旧条目 → 跟「源给了旧日期」是一回事

    if rss:
        date = max(d for _t, d in rss)          # 最新那天当这份的日期
        rows = ([t for t, d in rss if d == date]
                + [t for t, d in rss if d != date])[:40]
        out = {"ok": True, "date": date, "news": rows, "why": "",
               "old": False, "src": SRC_RSS[0], "src_kind": "rss"}
        days = store.get("days")
        days = days if isinstance(days, dict) else {}
        days[date] = {"news": rows}
        keep = sorted(days)[-HIST_DAYS:]
        store["days"] = {k: days[k] for k in keep}
        store["at"] = now
        store["src"] = SRC_RSS[0]
        _save(store)
        with _lock:
            _mem.update({"at": now, "date": date, "news": rows, "ok": True,
                         "why": "", "old": False})
            _mem["src_kind"] = "rss"
        return out

    why = ("stale" if fail["stale"]
           else "busy" if fail["busy"]
           else "error" if fail["error"]
           else "empty")

    # 全都没取着 —— 但磁盘里存着前几天的原话。念那个，**把日期说清**。
    # 这不是「对付」，是诚实且有用：说「我查不着」等于什么都没给，
    # 而「这是 12 月 10 号的，今天的还没取到」老人听得懂，也用得上。
    old = _recent(store)
    if old:
        out = {"ok": True, "date": old[0], "news": old[1], "why": why,
               "old": True, "src": SRC_LIST[0]}
        with _lock:
            _mem.update({"at": now, "date": old[0], "news": old[1], "ok": True,
                         "why": why, "old": True})
        return out

    out = {"ok": False, "date": "", "news": [], "why": why, "old": False,
           "src": SRC_LIST[0]}
    with _lock:
        _mem.update({"at": now, "date": "", "news": [], "ok": False,
                     "why": why, "old": False})
    return out


def _recent(store):
    """磁盘里最近几天存下的那一条。返回 (date, news) 或 None。

    只认 HIST_DAYS 天以内的：再往前就别念了，半个月前的「要闻」
    念出来，老人第二句就会问「这是哪天的」。
    """
    days = store.get("days")
    if not isinstance(days, dict):
        return None
    for date in sorted(days, reverse=True)[:HIST_DAYS]:
        rows = (days.get(date) or {}).get("news") or []
        rows = [str(x) for x in rows if str(x).strip()]
        if rows and _fresh(date):
            return date, rows
    return None


# ── 筛：老人该听什么 ─────────────────────────────────────────────
# 只念跟日子近的。新闻里一大半是纪检、事故、国际冲突 ——
# 那些念给一个独居老人听，除了添堵没有用处，也不是小智该干的事。
_PREFER = (
    "养老金", "退休", "医保", "社保", "补贴", "电价", "电费", "水价", "燃气",
    "油价", "取暖", "供暖", "物价", "菜价", "粮食", "天气", "冷空气", "降雨",
    "降雪", "暴雨", "大风", "寒潮", "老年", "养老", "门诊", "报销", "疫苗",
    "流感", "就医", "医疗", "食品", "药价", "报销比例",
)

# 这些一律不念。不是过滤敏感词，是**不该拿来当闲聊素材**：
# 老人一个人在家，听「某地火灾 5 人遇难」只会一晚上睡不着。
_AVOID = (
    "审查", "落马", "双开", "违纪", "贪", "受贿", "逮捕", "判刑", "判决",
    "起诉", "免职", "查处", "巡视", "事故", "遇难", "身亡", "死亡", "失联",
    "疫情", "病毒", "暴恐", "袭击", "枪", "毒品", "自杀", "性侵", "猥亵",
    "爆炸", "火灾", "塌", "溃", "罢免", "地震", "洪灾", "溺水",
    # 2026-12-11 晚从 RSS 真跑出来一条「模拟寒潮大风天气险情…应急演练」。
    # 是演练不是事故，但老人只听前半句「险情」就够心里发紧了 —— 不念。
    "险情", "突发事件", "抢险",
)


def _clean(s):
    """一条新闻原话，去掉多余空白。不改写、不缩写 —— 原样转述。"""
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s


def _good(s):
    if not s or len(s) < 10:
        return False
    if any(w in s for w in _AVOID):
        return False
    return True


def _pref(s):
    """这条跟他的日子有多近。数字越大越先说。"""
    n = sum(1 for w in _PREFER if w in s)
    return n


def news(n=4):
    """今天跟日子近的几条。返回 (条目, 情况, 是否「挑的」)。

    第三种返回值为什么要有：中新网 RSS 那种滚动新闻里，一天几十条大多是
    文化、地方经济，沾不上「养老金/菜价/天气」。这时候要么一条不念
    （说「今天没什么跟咱有关的」），要么明说是**我挑的**。
    两者都是实话，但后者对老人更有用 —— 前提是话术里必须说清「我挑了几条」，
    不能装成「今天要闻就这几条」。
    """
    d = refresh()
    if not d.get("ok"):
        return [], d, False
    rows = [_clean(x) for x in d.get("news") or []]
    rows = [x for x in rows if _good(x)]
    rows.sort(key=_pref, reverse=True)
    hit = [x for x in rows if _pref(x) > 0]
    if hit:
        return hit[:n], d, False
    # 一条都不沾民生：要闻源就明说「今天没什么跟咱有关的」；
    # 滚动新闻源就挑前几条，并说清是挑的。
    if d.get("src_kind") == "rss" and rows:
        return rows[:n], d, True
    return [], d, False


def topic(words, days=HIST_DAYS):
    """这几天哪条新闻提到了这几个字。返回 (条目列表, 日期列表)。

    为什么翻历史：老人问「养老金涨了吗」，今天没有不代表这几天没有。
    只翻我们自己存下来的那几天，**不现搜全网** —— 现搜的结果没法核实
    （见文件头那张表的第二行）。
    """
    store = _load()
    got = []
    dates = []
    all_days = store.get("days") or {}
    # 新的日期优先：昨天存的和今天存的一起命中时，先说今天那条。
    for date in sorted(all_days, reverse=True)[:days]:
        rows = (all_days.get(date) or {}).get("news") or []
        for s in rows:
            s = _clean(s)
            if not s or not _good(s):
                continue
            if any(w in s for w in words):
                if s not in got:
                    got.append(s)
                    dates.append(date)
    return got, dates


# ── 判据：这一句是不是「要上网查」 ───────────────────────────────
# 一律用整句短语，不用宽词。这一条是被打过无数次的（MEMORY 第 6 条）：
# 「新闻」两个字能出现在「我看新闻上说吃这个好」里，
# 「补贴」能出现在「我闺女单位发补贴」里。宽词一进判据，
# 老人聊天就会被当成在下命令。

_NEWS_ASK = (
    "有什么新闻", "有啥新闻", "有没有新闻", "讲个新闻", "念念新闻",
    "说说新闻", "今天新闻", "最近的新闻", "有什么大事", "有啥大事",
    "国家有什么事", "今天发生什么", "最近发生什么", "外面有什么事",
    "有什么新消息", "有啥新消息", "最近有什么消息",
)

# 民生类关键词 → 用来在新闻里找。每组词都必须是**老人会说的那个说法**。
_TOPIC = {
    "养老金": ("养老金", "退休金", "退休人员"),
    "医保": ("医保", "医疗保险", "看病报销"),
    "社保": ("社保", "养老保险"),
    "补贴": ("补贴", "高龄补贴", "取暖补贴"),
    "电价": ("电价", "电费", "阶梯电价"),
    "油价": ("油价", "汽油", "柴油"),
    "气价": ("气价", "燃气", "天然气"),
}

# 这些字出现，说明他是在**问**，不是在陈述。
_ASK_MARK = ("吗", "没", "多少", "什么时候", "啥时候", "涨", "降", "变",
             "有没有", "是不是", "新政策", "调整", "几时")

# 句子里有这些，就不是「上网查」——
# 查出来的是什么病 / 你查查我记的 / 帮我查我血压。
_NOT_WEB = (
    "查出来", "查出", "检查出来", "体检", "化验", "查体",
    "你查查我", "查查我记", "你还记得", "我记的", "查我",
)

# 问「这个月电费多少钱」「我还欠多少」—— 那是**账单**，该走办事（陪他去查），
# 不是问电价政策。接错了就是答一件事问了另一件（MEMORY 第 28 条）。
# 注意用「多少钱」不用「多少」：养老金那句是「涨多少」，不能被误伤。
_BILL = ("多少钱", "多少度", "欠费", "欠多少", "交多少", "该交", "余额",
         "账单", "出账", "扣了多少")

# 身体不适一律让路。这一条是**漏命级**的：
# 老人说「我胸口疼，网上说这是啥」，该接的是急症层，不是新闻层。
# 反证：去掉它，eval_netinfo 里那两条当场报红。
_BODY = (
    "疼", "痛", "晕", "吐", "喘", "发烧", "发热", "心慌", "胸闷", "胸痛",
    "拉肚子", "闹肚子", "咳嗽", "麻", "抽", "出血", "摔", "肿",
)


def _norm(s):
    return re.sub(r"[\s，。！？、,.!?~…；;：:]+", "", str(s or ""))


def want(text):
    """这句要不要上网查。返回 "news" / "topic" / None。

    判据顺序有意：先排身体，再排"查自己"，最后才看是不是要查网。
    """
    t = _norm(text)
    if not t or len(t) < 3:
        return None
    if any(w in t for w in _NOT_WEB):
        return None
    if any(w in t for w in _BODY):
        return None
    if any(w in t for w in _NEWS_ASK):
        return "news"
    # 民生类：命中关键词，并且句子里有「问」的意思
    if any(k in t for ws in _TOPIC.values() for k in ws):
        if any(w in t for w in _BILL):
            return None
        if any(m in t for m in _ASK_MARK):
            return "topic"
    return None


# ── 话术 ─────────────────────────────────────────────────────────
def _why_cn(why):
    """失败原因，说成老人听得懂的一句半句。

    busy 和 error 必须分开说：说「网不通」他会去拔路由器，
    说「问的人多」他知道等一会儿就行。两句话都真，但只有一句对他有用。
    """
    return {"busy": "那头问的人太多，排不上",
            "stale": "那头还没换新的",
            "empty": "那头今天还没出",
            "error": "网上没连上"}.get(why or "", "没取到")


def _say_news(who="main"):
    rows, d, picked = news(4)
    d = d or {}
    head0 = "我给您瞅了一眼 —— " if who == "elf" else ""
    org = ("中国新闻网滚动新闻（原文标题）" if d.get("src_kind") == "rss"
           else "今日要闻（60s 读世界聚合，原文出自各官方媒体）")

    if rows:
        if d.get("old"):
            # 全被限流 / 源站停更，念的是前几天存下的原话。
            # **日期必须念出来**：这是「旧闻」和「新闻」唯一的分界。
            head = (head0 + "今天的还没取到（%s），我先把 %s 那天的给您念一遍："
                    % (_why_cn(d.get("why")), _cndate(d.get("date"))))
            body = "\n".join("· " + r for r in rows)
            tail = ("\n这几条是那天报的，不是今天的 —— 我不会把旧的当新的说。"
                    "等今天的一出来，我再给您念新的。")
            return {"ok": True, "say": head + "\n" + body + tail,
                    "items": rows, "date": d.get("date"), "kind": "news",
                    "old": True,
                    "src": {"org": "今日要闻（60s 读世界聚合，原文出自各官方媒体）",
                            "url": d.get("src") or SRC_NEWS}}

        if picked:
            # 滚动新闻里没有民生条目：明说「这是我挑的」，不装成「今日要闻」。
            head = (head0 + "今天（%s）的新闻挺杂，我挑了这几条念给您："
                    % _cndate(d.get("date")))
            body = "\n".join("· " + r for r in rows)
            tail = ("\n这条是我按您平常关心的挑的，不是今天要紧事就这些 —— "
                    "哪条想细听，我再给您念。")
            return {"ok": True, "say": head + "\n" + body + tail,
                    "items": rows, "date": d.get("date"), "kind": "news",
                    "old": False, "picked": True,
                    "src": {"org": org, "url": d.get("src") or SRC_NEWS}}

        head = head0 + "今天（%s）的新闻里，跟咱日子近的有这几条：" % _cndate(d.get("date"))
        body = "\n".join("· " + r for r in rows)
        tail = ("\n这几条是中国新闻网上今天的滚动新闻，我只念标题，不替它下结论；"
                "哪条您想细听，我再给您念。"
                if d.get("src_kind") == "rss"
                else "\n这是网上整理的今日要闻，哪条您想细听，我再给您念。")
        return {"ok": True, "say": head + "\n" + body + tail,
                "items": rows, "date": d.get("date"), "kind": "news",
                "old": False,
                "src": {"org": org, "url": d.get("src") or SRC_NEWS}}

    why = d.get("why") or ""
    if why == "busy":
        say = ("我这会儿问得太勤，那头让我等一会儿，这回没查着。\n"
               "过一两分钟您再问一句就成，我给您查。"
               "要是正等着听，电视上的新闻联播最准。")
    elif why == "error":
        say = ("这会儿网上不通，我没查着。\n"
               "您要是就想知道国家有啥事，打开电视看新闻联播，那个最准，"
               "我这儿网一通就给您念。")
    elif why == "stale":
        say = ("我这儿取到的是旧新闻，不敢念给您听 —— 念错了比不说糟。\n"
               "等它更新了我再说。")
    else:
        say = ("今天新闻里，没什么跟咱日子贴着的。\n"
               "都是些远处的事，不爱听也罢。")
    return {"ok": False, "say": say, "items": [], "kind": "news", "why": why,
            "src": {"org": "今日要闻", "url": SRC_NEWS}}


def _say_topic(words, label, who="main"):
    rows, dates = topic(words)
    if rows:
        head = ("我给您瞅了一眼 —— " if who == "elf" else "")
        if dates and not _fresh(dates[0]):
            head += ("新闻里提到%s了（最近一条是 %s 的）："
                     % (label, _cndate(dates[0])))
        else:
            head += "这几天新闻里提到%s了：" % label
        body = "\n".join("· " + r for r in rows[:3])
        # 「以官方为准」不是免责，是实话：新闻稿子不是政策原文，
        # 具体到他能领多少钱，得看当地社保局怎么说。
        tail = ("\n我只念原文，不敢替它下结论。真到您那笔钱怎么算，"
                "得问当地社保，12333 那个电话最准。")
        return {"ok": True, "say": head + "\n" + body + tail,
                "items": rows[:3], "dates": dates, "kind": "topic",
                "label": label,
                "src": {"org": "今日要闻（原文出自各官方媒体）", "url": SRC_NEWS}}

    d = refresh()
    if not (d or {}).get("ok"):
        why = (d or {}).get("why") or ""
        if why == "busy":
            say = ("我这会儿问得太勤，那头让我等一会儿，%s的事没查着。\n"
                   "过一两分钟您再问一句就成。" % label)
        else:
            say = ("网上这会儿没连上，%s的事我没查着。\n" % label
                   + ("您要是急着问，打 12333 问社保，他们那儿最准。"
                      if label in ("养老金", "医保", "社保", "补贴")
                      else "等网通了我再给您查。"))
        return {"ok": False, "say": say, "items": [], "kind": "topic",
                "why": why, "src": {"org": "今日要闻", "url": SRC_NEWS}}

    say = ("这几天的新闻里，我没看到说%s的。\n" % label
           + "没影儿的事我不编。要问准的，%s。"
           % ("打 12333 问社保最直接" if label in ("养老金", "医保", "社保", "补贴")
              else "您说得再具体点，我照着这几个字再找"))
    return {"ok": False, "say": say, "items": [], "kind": "topic",
            "label": label, "src": {"org": "今日要闻", "url": SRC_NEWS}}


def answer(text, who="main"):
    """对外唯一入口。要查就返回 dict，不该查就返回 None。

    返回的 dict 里 `say` 是给小智念的话，`items` 是原文条目（前端可列出），
    `src` 是出处（答辩和页面都要能指着它说话）。
    """
    kind = want(text)
    if not kind:
        return None
    if kind == "news":
        return _say_news(who)
    t = _norm(text)
    # 挑命中的那一组，先到先得 —— 一句话里同时提养老金和医保时，
    # 说养老金（他先说的那个词）比说医保更贴他的问法。
    for label, words in _TOPIC.items():
        if any(w in t for w in words):
            return _say_topic(words, label, who)
    # 命中 `want` 却挑不出组，说明 _TOPIC 和判据不同步了 —— 不许抛异常，
    # 也不许假装查过，直接让后面的层接。
    return None


def status():
    d = refresh()
    return {"ok": d.get("ok"), "date": d.get("date"), "why": d.get("why"),
            "old": bool(d.get("old")), "n": len(d.get("news") or []),
            "src": d.get("src") or SRC_NEWS}


if __name__ == "__main__":
    for q in ["今天有什么新闻", "养老金今年涨了吗", "医保有没有新政策",
              "我胸口疼，网上说这是啥", "你查查我血压多少", "我看新闻上说吃蒜好"]:
        r = answer(q)
        print("──", q)
        print("  ", (r or {}).get("say", "（不归这层管）").replace("\n", " / ")[:120])
