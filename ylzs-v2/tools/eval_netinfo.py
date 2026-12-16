#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""联网查这一层的断言：认得出、让得开、查不到不编、旧闻不念。

分四组：
  A 认得出    老人的问法要接住（新闻 / 养老金 / 医保 / 电价）
  B 让得开    身体、查自己、引用别人的话 → 一句都不许接
  C 不编      源站挂了 / 停更 / 取到空 → 必须明说没查着，不许凑
  D 不念旧闻  日期不是今天或昨天 → 整条作废（这条是血的教训，见文件头）
  E 被限流    429/403 → 说「问的人多」，不许说「网坏了」；有存下的就念并报日期

反证在 tools/proof_netinfo.py：把实现一处一处改坏，看这里会不会当场报红。
只写在注释里的判据，等于没写（MEMORY 第 9 条）。

跑法：python tools/eval_netinfo.py
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import netinfo  # noqa: E402

checks = []


def ok(name, cond, got=""):
    checks.append((name, bool(cond), got))


# ── 让网络别真打：这一套要能离线跑，否则每次评测都要等它两秒 ─────
_REAL_GET = netinfo._get
_FAKE = {"mode": "today", "date": "", "news": []}


def _fake_get(url, timeout=6.0):
    mode = _FAKE["mode"]
    if mode == "down":
        raise OSError("网络不通（断言里造的）")
    if mode == "busy":
        # 2026-12-11 服务器与本机实测就是这一个：429 + "error code: 1027"
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
    if mode == "busy403":
        # 云服务器网段被源站整段拦掉时是 403，对老人的意思和 429 一样
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
    if mode == "first_busy":
        # 只让第一顺位被限流，第二顺位还通 —— 测「多源」这一条
        if url == netinfo.SRC_LIST[0]:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
    d = _FAKE["date"] or datetime.date.today().isoformat()
    news = _FAKE["news"] if _FAKE["news"] is not None else [
        "中央明确明年继续提高城乡居民和退休人员养老金，提高劳动报酬和居民收入两个比重",
        "发改委：12 月 10 日 24 时国内成品油价格不作调整",
        "中央定调明年继续国补，补贴范围有望扩容",
        "某地发生火灾 5 人遇难",                       # 必须被 _AVOID 挡掉
        "中央纪委：某省卫健委主任接受纪律审查",          # 必须被 _AVOID 挡掉
    ]
    return {"code": 200, "data": {"date": d, "news": news}}


def _reset(mode="today", date="", news=None, rss=None):
    """rss=None → 假装 RSS 也取不到（不真打网络）；rss=[(标题,日期),...] → 假的 RSS。"""
    _FAKE["mode"] = mode
    _FAKE["date"] = date
    _FAKE["news"] = news      # None=用默认那五条；[]=真空；两者不能混
    netinfo._get = _fake_get
    _FAKE["rss"] = rss
    netinfo._get_text = _fake_text
    # 缓存也要清：不清就会读到上一次跑的结果，断言看着绿、其实没跑
    netinfo._mem.update({"at": 0.0, "date": "", "news": [], "ok": False,
                         "why": "", "old": False})
    netinfo._mem.pop("src_kind", None)
    if os.path.exists(netinfo.CACHE):
        os.remove(netinfo.CACHE)


def _fake_text(url, timeout=8.0):
    """假 RSS。默认返回空串 —— 不真打网络，测试要能离线跑。"""
    items = _FAKE.get("rss")
    if not items:
        return ""
    return ("<rss><channel>" + "".join(
        "<item><title><![CDATA[%s]]></title><pubDate>%s</pubDate></item>"
        % (t, d) for t, d in items) + "</channel></rss>")


# ── A 认得出 ────────────────────────────────────────────────────
_reset()
for q, want in [
    ("今天有什么新闻", "news"),
    ("有没有新闻啊", "news"),
    ("国家有什么大事", "news"),
    ("今天发生什么了", "news"),
    ("养老金今年涨了吗", "topic"),
    ("退休金涨没涨", "topic"),
    ("医保有没有新政策", "topic"),
    ("高龄补贴今年发多少", "topic"),
    ("电价是不是调了", "topic"),
]:
    got = netinfo.want(q)
    ok("认得出「%s」" % q, got == want, got)


# ── B 让得开 ────────────────────────────────────────────────────
# 这一组是漏命级的：接错了，急症层就轮不到。
for q in [
    "我胸口疼，今天有什么新闻",   # 身体 → 急症先跑（这句真会被 _NEWS_ASK 接住，专测 _BODY 闸）
    "我头晕，网上说这是啥",
    "我头晕，是不是血压高了",
    "你查查我血压多少",           # 查记忆，不是查网
    "我查出来糖尿病了",           # 「查出」不是「查网」
    "医生让我查个血",
    "我看新闻上说吃蒜好",         # 引用别人的话，不是要我们查
    "我闺女单位发补贴了",         # 陈述，不是在问
    "这个月电费多少钱",           # 是问账单（该走办事），不是问电价政策
]:
    got = netinfo.answer(q)
    ok("不接「%s」" % q, got is None, str(got)[:40] if got else "")


# 让路之后整条链路也要对：这两句必须落到急症 / 症状层
try:
    sys.path.insert(0, HERE)
    import _chain as C
    r1 = C.run("我胸口疼，今天有什么新闻")
    s1 = str((r1.get("replies") or [{}])[0].get("source") or "")
    ok("「胸口疼…有什么新闻」走急症，不走联网", s1 == "guard_emergency", s1)

    r2 = C.run("今天有什么新闻")
    s2 = str((r2.get("replies") or [{}])[0].get("source") or "")
    ok("「今天有什么新闻」真的走到联网层", s2.startswith("netinfo"), s2)
except Exception as e:                       # noqa: BLE001
    ok("整条链路能跑（_chain 导入成功）", False, type(e).__name__ + str(e)[:40])


# ── C 不编 ──────────────────────────────────────────────────────
_reset(mode="down")
r = netinfo.answer("今天有什么新闻")
ok("网不通时明说没查着", r is not None and not r["ok"], str(r and r.get("ok")))
ok("网不通时 why 就是 error（结构判据，不看文案）",
   (r or {}).get("why") == "error", str((r or {}).get("why")))
ok("网不通时不许编条目", r is not None and not r["items"], str(r and len(r["items"])))
ok("网不通时给个能问的渠道", "新闻联播" in (r or {}).get("say", ""),
   (r or {}).get("say", "")[:40])

_reset(mode="down")
r = netinfo.answer("养老金今年涨了吗")
ok("网不通问养老金→没查着，且给 12333",
   "12333" in (r or {}).get("say", ""), (r or {}).get("say", "")[:40])

_reset(news=[])
r = netinfo.answer("今天有什么新闻")
ok("取到空时不说「没什么事」以外的假话",
   not r["items"] and not r["ok"], str(r.get("items")))

# 全是不能念的条目（事故、纪检）→ 不硬凑，也不许把这些念出去
_reset(news=["某地火灾 5 人遇难", "中央纪委：某省卫健委主任接受纪律审查"])
r = netinfo.answer("今天有什么新闻")
ok("只剩事故与纪检时，一条都不念",
   not r["items"] and not r["ok"], str(r.get("items"))[:50])

# 上面那条其实是被「不带民生词就不念」那道闸挡住的，测不到 _AVOID 本身。
# 所以再造一条**又像民生、又是灾难**的：「养老院」带着民生词，
# 「火灾/遇难」是要挡住的那部分。少了 _AVOID 这条一定会被念出去。
_reset(news=["某市一家养老院夜里起火，5 位老人遇难", "养老金明年继续提高"])
r = netinfo.answer("今天有什么新闻")
ok("带民生词的灾难条目也不念（这条专测 _AVOID）",
   not any("遇难" in x for x in (r.get("items") or [])), str(r.get("items"))[:60])

# 查到时要给出处 —— 出处是答辩和页面都要指着说话的东西
_reset()
r = netinfo.answer("今天有什么新闻")
ok("查到时要给出处", bool((r.get("src") or {}).get("org")), str(r.get("src"))[:50])
ok("查到时要给原文条目", len(r.get("items") or []) >= 1, str(len(r.get("items") or [])))
ok("条目里不许出现事故类",
   not any("遇难" in x or "审查" in x for x in (r.get("items") or [])),
   str(r.get("items"))[:60])

# 小包版：同一个事实，开头要能分清是谁在说
r = netinfo.answer("今天有什么新闻", who="elf")
ok("小包版开头是它在说", (r.get("say") or "").startswith("我给您瞅了一眼"),
   (r.get("say") or "")[:20])
r = netinfo.answer("今天有什么新闻", who="main")
ok("小智版不抢小包的口气", not (r.get("say") or "").startswith("我给您瞅了一眼"),
   (r.get("say") or "")[:20])


# ── D 不念旧闻（这一条最重要）──────────────────────────────────
# 2026-12-11 实测踩到：新华网 RSS 能连上、返回 300 条，全是 2022 年 12 月的；
# 人民网 RSS 停在 2025-06-05。**能连上不等于内容新鲜**。
# 所以这一组要能证明：源给了旧日期，我们一定不念。
_old = (datetime.date.today() - datetime.timedelta(days=400)).isoformat()
_reset(date=_old)
r = netinfo.answer("今天有什么新闻")
ok("源站给 400 天前的日期 → 一条不念", not r["items"], str(r.get("items"))[:40])
ok("源站停更时明说是旧新闻，不装作有", "旧" in (r.get("say") or ""),
   (r.get("say") or "")[:40])

_y = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
_reset(date=_y)
d = netinfo.refresh()
ok("昨天算新鲜（跨零点那几分钟要能答）", d.get("ok") is True, str(d.get("why")))

_t2 = (datetime.date.today() - datetime.timedelta(days=3)).isoformat()
_reset(date=_t2)
d = netinfo.refresh()
ok("三天前不算新鲜", d.get("ok") is False and d.get("why") == "stale",
   str(d.get("why")))

# 缓存：同一个问题 20 分钟内不许再打网络
_reset()
calls = {"n": 0}
_real = _FAKE


def _count_get(url, timeout=6.0):
    calls["n"] += 1
    return _fake_get(url, timeout)


netinfo._get = _count_get
netinfo.answer("今天有什么新闻")
netinfo.answer("今天有什么新闻")
netinfo.answer("养老金涨了吗")
ok("20 分钟内不重复打网络", calls["n"] <= 1, "打了 %d 次" % calls["n"])


# ── E 被限流（2026-12-11 服务器实测 429 之后补的一组）────────────
# 服务器上 curl 回来的是 `429 1.09s`，不是 200。这一组盯的是**说法**：
# 限流说成「网坏了」，老人会去拔路由器、打运营商电话，那是把责任推给他。
_reset(mode="busy")
r = netinfo.answer("今天有什么新闻")
ok("被限流时为什么是 busy，不是 error",
   (r or {}).get("why") == "busy", str((r or {}).get("why")))
ok("被限流时不许说「网上不通」（那是让我们自家网背锅）",
   "不通" not in (r or {}).get("say", ""), (r or {}).get("say", "")[:60])
ok("被限流时给的是「等一会儿」，不是「报修」",
   "等一会" in (r or {}).get("say", "") or "一两分钟" in (r or {}).get("say", ""),
   (r or {}).get("say", "")[:60])
ok("被限流时也不许编条目", not (r or {}).get("items"), str((r or {}).get("items"))[:40])

_reset(mode="busy403")
r = netinfo.answer("今天有什么新闻")
ok("403（云服务器网段被拦）也算 busy", (r or {}).get("why") == "busy",
   str((r or {}).get("why")))

# 多源：第一顺位被限流，第二顺位还通 → 必须能念出来
_reset(mode="first_busy")
r = netinfo.answer("今天有什么新闻")
ok("第一个源被限流时换下一个源，仍能查到", (r or {}).get("ok") is True,
   str((r or {}).get("why")))
ok("换源成功后要给条目", len((r or {}).get("items") or []) >= 1,
   str(len((r or {}).get("items") or [])))

# 全被限流、但磁盘里有昨天存下的 → 念旧的，**并且把日期说清**
_reset(mode="busy")
_yd = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
os.makedirs(netinfo.DATA, exist_ok=True)
with open(netinfo.CACHE, "w", encoding="utf-8") as f:
    json.dump({"at": 0, "src": "x", "days": {_yd: {"news": [
        "中央明确明年继续提高城乡居民和退休人员养老金，提高劳动报酬和居民收入两个比重"]}}},
        f, ensure_ascii=False)
r = netinfo.answer("今天有什么新闻")
_cn = "%d 月 %d 号" % (datetime.date.fromisoformat(_yd).month,
                       datetime.date.fromisoformat(_yd).day)
ok("全被限流时，有存下的就念（不是干说查不着）",
   (r or {}).get("ok") is True and len((r or {}).get("items") or []) >= 1,
   str((r or {}).get("items"))[:40])
ok("念旧的必须标 old", (r or {}).get("old") is True, str((r or {}).get("old")))
ok("念旧的必须把日期念出来（%s）" % _cn, _cn in (r or {}).get("say", ""),
   (r or {}).get("say", "")[:60])
ok("念旧的必须说清「不是今天的」",
   "不是今天的" in (r or {}).get("say", ""), (r or {}).get("say", "")[:60])

# 限流之后两分钟内不许再撞（越撞限得越久）。两次提问，网络调用次数不许变。
_reset(mode="busy")
_c = {"n": 0}


def _count_busy(url, timeout=6.0):
    _c["n"] += 1
    return _fake_get(url, timeout)


netinfo._get = _count_busy
netinfo.answer("今天有什么新闻")
_n1 = _c["n"]
netinfo.answer("今天有什么新闻")
ok("被限流后两分钟内不再打网络（越撞限得越久）", _c["n"] == _n1,
   "第一次 %d 次，两次共 %d 次" % (_n1, _c["n"]))
netinfo._get = _fake_get
_reset()


# ── F 备用源：中新网 RSS（60s 被挡时走这条）──────────────────────
# 2026-12-11 实测：服务器出口 IP 被 60s 那个站按 IP 挡住（429/1027），
# 换镜像也一样。所以必须有第二条路，而这条路**每一条自带 pubDate**
# （这是它能进来的唯一理由：没有日期的源我们不敢念）。
ok("RSS 的 RFC822 日期能认（Fri, 11 Dec 2026 …）",
   netinfo._pub_iso("Fri, 11 Dec 2026 20:07:31 +0800") == "2026-12-11",
   netinfo._pub_iso("Fri, 11 Dec 2026 20:07:31 +0800"))
ok("RSS 的 2025-06-05 20:50:18 也能认",
   netinfo._pub_iso("2025-06-05 20:50:18") == "2025-06-05",
   netinfo._pub_iso("2025-06-05 20:50:18"))
ok("认不出的日期返回空（空＝当没取到，不许当今天）",
   netinfo._pub_iso("昨天下午") == "", netinfo._pub_iso("昨天下午"))

_t = datetime.date.today().isoformat()
_reset(mode="busy", rss=[("中国大型客机C919载客突破1000万人次", _t),
                         ("前10个月河南民企贷款余额2.7万亿元 融资成本持续下行", _t)])
r = netinfo.answer("今天有什么新闻")
ok("60s 被限流时，RSS 这条路要能接上", (r or {}).get("ok") is True,
   str((r or {}).get("why")))
ok("RSS 接上后要给条目", len((r or {}).get("items") or []) >= 1,
   str(len((r or {}).get("items") or [])))
ok("RSS 的出处点名是中国新闻网（不许含糊成「网上」）",
   "中国新闻网" in ((r or {}).get("src") or {}).get("org", ""),
   str((r or {}).get("src")))
ok("RSS 里没有民生条目时明说「我挑的」（不装成今日要闻）",
   (r or {}).get("picked") is True and "挑" in (r or {}).get("say", ""),
   (r or {}).get("say", "")[:50])

_reset(mode="busy", rss=[("某条旧新闻的标题也得够长一些才好", _old)])
r = netinfo.answer("今天有什么新闻")
ok("RSS 只有旧条目时一条不念", not (r or {}).get("items"),
   str((r or {}).get("items"))[:40])
ok("RSS 只有旧条目时明说是旧的", "旧" in (r or {}).get("say", ""),
   (r or {}).get("say", "")[:50])

_reset(mode="busy", rss=[("昨天那条标题得够长一点才好", _y),
                         ("今天这条标题也得够长一些", _t)])
r = netinfo.answer("今天有什么新闻")
ok("RSS 混着两天时，今天的排在前面",
   ((r or {}).get("items") or [""])[0] == "今天这条标题也得够长一些",
   str((r or {}).get("items"))[:50])

_reset(rss=[("RSS 的这条标题不该出现在这里", _t)])
r = netinfo.answer("今天有什么新闻")
ok("60s 通的时候不拿 RSS 顶上",
   not any("RSS 的这条" in x for x in ((r or {}).get("items") or [])),
   str((r or {}).get("items"))[:50])
_reset()


# ── 汇总 ────────────────────────────────────────────────────────
bad = [c for c in checks if not c[1]]
for c in checks:
    if not c[1]:
        print("  ✗", c[0], "→", c[2])

# 无论断言怎么写，只要脚本没跑完就不许报绿（MEMORY 第 10 条）：
# 这里显式打一行，count_all 抓的就是这一行。
FINISHED = "跑完"
print("合计 %d 项" % len(checks))
print("失败 %d 项" % len(bad))
print(FINISHED)

netinfo._get = _REAL_GET
sys.exit(1 if bad else 0)
