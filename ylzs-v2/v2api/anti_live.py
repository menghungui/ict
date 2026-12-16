#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""防骗内容：「每天从官方站取一条真的」，不是前端写死的八句话。

## 这个文件解决什么问题
2026-11-23 之前，小精灵的「防骗小课堂」是 `app.js` 里写死的八条文案。
文案本身没错（取自 96110 公布的高发骗局），但它是**死**的：
- 没有原文链接，老人看不到出处，也没法接着往下看；
- 内容不会更新，一条骗局在 2026 年 11 月还在讲 2024 年的话术；
- 材料里只能说「我们整理了八条」，不能说「每天从官方站取」。

现在改成：后端每天从**官方站**抓列表 → 筛出跟老人有关的 → 存本地缓存 →
页面读接口。每一条都带官方原网址，点开真能看到那篇文章。

## 用哪几个站，为什么是它们
| 站 | 主管 | 为什么收 |
|---|---|---|
| 中国互联网联合辟谣平台 piyao.org.cn | 中央网信办违法和不良信息举报中心 | 养老、社保、医保、保健品这几类谣言的第一发布口 |
| 中国警察网 cpd.com.cn | 公安部主管、人民公安报社主办 | 有真实涉老诈骗警情，讲的是「怎么被骗的」 |

**不收**：自媒体转载、聚合号、商业资讯站。本文件只认这两个域名及其子域，
域名不在表里的链接一律丢掉 —— 这条不是洁癖，是防止有一天列表页被塞进
一条指向别处的链接，而那别处正等着老人填身份证。

## 三条纪律
1. **抓不到就说抓不到**。接口返回 ok:false，页面退回本地那八条，并写明
   「今天没取到官网的，这条是本地整理的」。绝不拿旧内容冒充今天的新内容。
2. **不编链接、不拼链接**。链接只来自列表页的 href，用 urljoin 补全相对路径，
   补完还要再过一遍域名白名单。
3. **不让老人等**。抓取在后台线程里做，接口只读缓存。

## 定时怎么做的
不起 cron，也不装 apscheduler（这台 1 核 1G，多一个依赖不值）：
一个 daemon 线程，每 30 分钟醒一次，发现「今天还没抓过」就抓一遍。
进程重启也会自己补 —— 缓存里的日期不是今天就抓。
"""

from __future__ import annotations

import html as _html
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

__all__ = ["get", "refresh", "read", "status", "ALLOW_HOSTS"]

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
CACHE = os.path.join(DATA, "anti.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# ── 官方来源 ────────────────────────────────────────────────────
# allow 是域名白名单（含子域）。列表页和文章页都必须落在里面。
SOURCES = (
    {
        "name": "中国互联网联合辟谣平台",
        "org": "中央网信办违法和不良信息举报中心主办",
        "list": (
            "https://www.piyao.org.cn/jj.htm",
            "https://www.piyao.org.cn/",
        ),
        "allow": ("piyao.org.cn",),
    },
    {
        "name": "中国警察网",
        "org": "公安部主管 · 人民公安报社主办",
        "list": (
            "https://www.cpd.com.cn/",
            "https://news.cpd.com.cn/n12021581/",
        ),
        "allow": ("cpd.com.cn",),
    },
)

ALLOW_HOSTS = tuple(a for s in SOURCES for a in s["allow"])

# ── 筛什么 ──────────────────────────────────────────────────────
# 老人用得上的：骗局怎么起手、要什么、怎么躲。
_WANT = (
    (re.compile(r"诈骗|骗局|骗术|被骗|防骗|反诈|涉诈|电诈"), 3),
    (re.compile(r"养老|老人|老年|独居|儿女|子女"), 3),
    (re.compile(r"社保|医保|养老金|退休|补贴|保健品|养生|理财|投资|集资"), 2),
    (re.compile(r"警惕|提防|小心|当心|套路|陷阱|识破|揭秘|盯上|别信|千万别|提醒"), 2),
    (re.compile(r"辟谣|不实|谣言|假的|假的"), 1),
    (re.compile(r"退款|快递|客服|验证码|扫码|免费领|中奖|转账|汇款|个人信息"), 2),
)

# 这些是「警方工作报道」，不是给老人看的。留着只会让推送变成内部简报。
_DROP = re.compile(
    r"抓获|查破|破获|刑拘|逮捕|宣判|判决|起诉|庭审|"
    r"开展|推进|构建|打造|矩阵|练兵|演练|座谈|培训|会议|部署|"
    r"招聘|中标|采购|招标|述职|表彰|考核|督导|调研|检查|"
    r"交通安全|消防|防火|禁毒|缉毒|酒驾|醉驾"
)

# 标题里常带的尾巴，去掉再上屏。
_TAIL = re.compile(r"[\s\-—>＞|｜]+$")

# 官网 <title> 里的站点后缀。只认我们收的这两家，别的「某某网」不动。
_SITE_SUFFIX = re.compile(
    r"\s*[-_—|｜]\s*(?:中国互联网联合辟谣平台|中国警察网|人民公安报)\s*$"
)


def _clean(s):
    s = _html.unescape(re.sub(r"<[^>]+>", "", s or ""))
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def _get(url, timeout=8.0, limit=2_000_000):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(limit)
        enc = "utf-8"
        head = raw[:2048].decode("ascii", "ignore").lower()
        m = re.search(r'charset=["\']?([\w-]+)', head)
        if m:
            enc = m.group(1)
    try:
        return raw.decode(enc, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def host_ok(url):
    """域名在白名单里（含子域）才算官方。"""
    try:
        h = urllib.parse.urlparse(url).netloc.split(":")[0].lower()
    except Exception:  # noqa: BLE001
        return False
    return any(h == a or h.endswith("." + a) for a in ALLOW_HOSTS)


def _score(title):
    if _DROP.search(title):
        return -1
    n = 0
    for rx, w in _WANT:
        if rx.search(title):
            n += w
    return n


def _date_of(url):
    """从网址里认日期。认不出就留空 —— 不猜。"""
    m = re.search(r"/(20\d{2})(\d{2})(\d{2})/", url)
    if m:
        return "%s-%s-%s" % m.groups()
    m = re.search(r"/(20\d{2})-(\d{2})/(\d{2})/", url)
    if m:
        return "%s-%s-%s" % m.groups()
    return ""


def _scrape_one(src):
    """抓一个来源的所有列表页。返回 [(score, item)]。"""
    got = []
    for base in src["list"]:
        try:
            page = _get(base)
        except Exception:  # noqa: BLE001
            continue
        seen = set()
        for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
            href = (m.group(1) or "").strip()
            title = _TAIL.sub("", _clean(m.group(2)))
            if not href or not (8 <= len(title) <= 48):
                continue
            try:
                absu = urllib.parse.urljoin(base, href)
            except Exception:  # noqa: BLE001
                continue
            if not absu.startswith(("http://", "https://")):
                continue
            if not host_ok(absu):
                continue
            path = urllib.parse.urlparse(absu).path
            if not re.search(r"\.(?:html?|shtml)$", path):
                continue
            if absu in seen:
                continue
            seen.add(absu)
            sc = _score(title)
            if sc < 3:
                continue
            got.append((sc, {
                "title": title,
                "url": absu,
                "src": src["name"],
                "org": src["org"],
                "date": _date_of(absu),
            }))
    return got


# ── 缓存与刷新 ──────────────────────────────────────────────────
_lock = threading.Lock()
_state = {"data": None, "busy": False}


def _today():
    return time.strftime("%Y-%m-%d")


def _load():
    if _state["data"] is not None:
        return _state["data"]
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            _state["data"] = json.load(f)
    except Exception:  # noqa: BLE001
        _state["data"] = None
    return _state["data"]


def refresh(force=False):
    """抓一遍并落盘。返回抓到的条数。抓不到保留上一份，不清空。"""
    with _lock:
        if _state["busy"]:
            return 0
        _state["busy"] = True
    try:
        old = _load() or {}
        if not force and old.get("day") == _today() and old.get("items"):
            return len(old.get("items") or [])

        items, seen = [], set()
        for src in SOURCES:
            try:
                pairs = _scrape_one(src)
            except Exception:  # noqa: BLE001
                pairs = []
            pairs.sort(key=lambda p: -p[0])
            for sc, it in pairs:
                if it["url"] in seen:
                    continue
                seen.add(it["url"])
                items.append(it)

        # 来源轮着上：两个站各取前几条，不让一个站把列表占满。
        items.sort(key=lambda x: x.get("date") or "", reverse=True)
        picked, per = [], {}
        for it in items:
            n = per.get(it["src"], 0)
            if n >= 6:
                continue
            per[it["src"]] = n + 1
            picked.append(it)
        picked = picked[:12]

        if not picked:
            # 一条都没抓到。别把旧缓存当成今天的：标 stale，让页面说实话。
            if old.get("items"):
                old["stale"] = True
                old["checked"] = time.strftime("%Y-%m-%d %H:%M")
                _state["data"] = old
                _save(old)
            _state["busy"] = False
            return 0

        data = {
            "ok": True,
            "day": _today(),
            "at": time.strftime("%Y-%m-%d %H:%M"),
            "stale": False,
            "items": picked,
            "sources": [{"name": s["name"], "org": s["org"], "list": s["list"][0]}
                        for s in SOURCES],
        }
        _state["data"] = data
        _save(data)
        return len(picked)
    finally:
        _state["busy"] = False


def _save(data):
    try:
        os.makedirs(DATA, exist_ok=True)
        tmp = CACHE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, CACHE)
    except Exception:  # noqa: BLE001
        pass


def get():
    """给页面用的那份。缓存不是今天的，就在后台补抓，这次先给旧的并标 outdate。

    **不在请求里同步抓**：抓两个站要 5~15 秒，页面等不起，nginx 也可能先超时。
    缓存空就回 ok:false（页面退回本地八条，横条上写「本地整理」是实话），
    同时起一个后台线程去抓 —— 老人下次进来就是官网内容了。
    真正的「首次抓」在 start() 那个线程里，进程起来 20 秒后自己就做了。
    """
    d = _load()
    if not d or not d.get("items"):
        threading.Thread(target=refresh, daemon=True).start()
        return {"ok": False, "why": "今天还没取到官网内容", "items": []}
    out = dict(d)
    out["ok"] = True
    out["outdate"] = bool(d.get("day") != _today())
    out["today"] = _today()
    if out["outdate"]:
        threading.Thread(target=refresh, daemon=True).start()
    return out


def status():
    d = _load() or {}
    return {
        "ok": bool(d.get("items")),
        "count": len(d.get("items") or []),
        "day": d.get("day") or "",
        "stale": bool(d.get("stale")),
    }


# ── 读一篇文章（正文按我们自己的字号重排）────────────────────────
# 为什么不让页面直接 iframe 官网：
#   官网是电脑版排版，字号 14px、行高 1.6，手机上要两只手放大才看得清。
#   老人点进来看不见字，等于没给。所以由后端抓回原文，我们排成大字。
#   底部永远留一个「看官方原网页」—— 内容是我们的排版，出处仍是官方。
_CONTENT_BOX = (
    r'<div[^>]*id="detailContent"[^>]*>(.*?)</div>\s*(?:<div|<script|</td|$)',
    r'<div[^>]*class="[^"]*TRS_Editor[^"]*"[^>]*>(.*?)</div>\s*(?:<div|<script|</td|$)',
    r'<div[^>]*id="content"[^>]*>(.*?)</div>\s*(?:<div|<script|</td|$)',
)


def read(url):
    """抓官方原文，抽标题与正文段落。抓不到就 ok:false，让页面直嵌官网。"""
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")) or not host_ok(u):
        return {"ok": False, "why": "这个网址不在官方名单里"}

    try:
        page = _get(u, timeout=10)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "why": "%s: %s" % (type(e).__name__, str(e)[:60])}

    src = next((s for s in SOURCES if host_ok(u) and
                any(u.find(a) >= 0 for a in s["allow"])), None)
    src_name = src["name"] if src else "官方网站"
    src_org = src["org"] if src else ""

    title = ""
    for rx in (r'<h1[^>]*>(.*?)</h1>', r'<title[^>]*>(.*?)</title>'):
        m = re.search(rx, page, re.S)
        if m:
            title = _clean(m.group(1))
            if title:
                break
    # 官网标题常带「-中国互联网联合辟谣平台」这类尾巴。切掉，来源我们自己那行会写。
    title = _SITE_SUFFIX.sub("", title).strip()
    title = re.split(r"[_|｜]", title)[0].strip() or "官方原文"

    body = ""
    for rx in _CONTENT_BOX:
        m = re.search(rx, page, re.S)
        if m and len(m.group(1)) > 200:
            body = m.group(1)
            break
    if not body:
        m = re.search(r"<body[^>]*>(.*?)</body>", page, re.S)
        body = m.group(1) if m else page

    paras = []
    for p in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S):
        t = _clean(p)
        if len(t) >= 12:
            paras.append(t)
    if len(paras) < 2:
        # 有些页把正文放在 div 里、不用 p。退一步按纯文本切段。
        plain = _clean(body)
        paras = [x for x in re.split(r"(?<=[。！？；])", plain) if len(x) >= 18]
    paras = paras[:80]

    return {
        "ok": len(paras) >= 2,
        "why": "" if len(paras) >= 2 else "这篇文章的正文抓不下来",
        "title": title,
        "paras": paras,
        "url": u,
        "src": src_name,
        "org": src_org,
        "at": time.strftime("%Y-%m-%d %H:%M"),
    }


# ── 每日自动取 ──────────────────────────────────────────────────
def _loop():
    # 启动先等 20 秒：让 uvicorn 把端口和 /healthz 起来，别在启动阶段抢网络。
    time.sleep(20)
    while True:
        d = _load() or {}
        if d.get("day") != _today() or not d.get("items"):
            try:
                refresh()
            except Exception:  # noqa: BLE001
                pass
        time.sleep(30 * 60)


def start():
    t = threading.Thread(target=_loop, name="anti-daily", daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    n = refresh(force=True)
    print("抓到 %d 条" % n)
    for it in (_load() or {}).get("items", []):
        print(" -", it["date"] or "----", "|", it["title"][:40])
        print("   ", it["url"])
    if (_load() or {}).get("items"):
        one = _load()["items"][0]
        r = read(one["url"])
        print("\n读一篇：", r.get("ok"), r.get("title"), len(r.get("paras") or []), "段")
        for p in (r.get("paras") or [])[:3]:
            print("  >", p[:80])
