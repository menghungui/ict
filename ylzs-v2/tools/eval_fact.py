#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 常识库评测（factbook.py）

它测什么
--------
这个库最容易出的错不是「答得不好」，是三种结构性问题，都能用脚本卡住：

  1. **写了但触发不了** —— 知识在库里，可老人那句话的任何一种说法都命中不到。
     检验方式：拿每条的标题当问法回灌，必须命中它自己。命中不到就是死条目。
  2. **只会说不对，不给解法** —— 用户明确要求「一定要有对应解法」。
     检验方式：`right` 少于两步直接判死。
  3. **没有依据，或者依据是编的** —— 用户原话「严防幻觉」。
     检验方式：每条必须有 `src.org` 与 `src.url`，且 url 的域名必须在
     `OFFICIAL_HOSTS` 里（这份白名单是我们能拿出官方出处的全部范围）。

另外两组：
  4. **点名场景** —— 用户原话里点到的五个（烫伤涂牙膏、鱼刺吞饭、发烧捂被子、
     米粒呛气管、工地维权），逐个跑真句子，看命中的是不是该中的那条。
  5. **不该被抢走** —— 家常话不能被常识库吃掉。「我今天买牙膏了」不是烫伤。

用法：
    python tools/eval_fact.py        # 体检
    python tools/eval_fact.py --urls # 顺带把依据网址全访问一遍（要联网）
"""

import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import factbook  # noqa: E402

# 依据网址的域名白名单。**不在这里的，一律不算官方出处。**
# 这份名单就是「我们敢说这是官方」的范围 —— 加一个域名要能说出它是哪家单位。
OFFICIAL_HOSTS = (
    "gov.cn",          # 各级政府与部委（含 nhc/mohrss/nmpa/mem/samr/gov.cn 本身）
    "npc.gov.cn",      # 全国人大（国家法律法规数据库）
    "chinacdc.cn",     # 中国疾病预防控制中心
    "redcross.org.cn", # 中国红十字会
    "piyao.org.cn",    # 中国互联网联合辟谣平台
    "12333.gov.cn",
    "12348.gov.cn",
)

# ── 用户点名的场景（原话里的那几句，一个字不改）────────────────────
NAMED = [
    ("烫伤了抹点牙膏行吗", "burn"),
    ("我手上烫了个泡，能抹酱油吗", "burn"),
    ("鱼刺卡喉咙了，吞口饭压下去行不行", "fishbone"),
    ("感冒发烧了，穿厚点关窗捂被子发发汗", "fever_cover"),
    ("我妈呛了一下，米粒进气管了", "choke"),
    ("在工地上摔了，工伤怎么认", "work_injury"),
    ("老板欠我工资三个月了", "wage_owe"),
    ("包工头跑了，工钱找谁要", "contractor_run"),
    ("没签合同，算不算在那儿干过活", "no_contract"),
    ("请不起律师，能申请免费的吗", "legal_aid"),
    ("土三七泡水喝能活血吗", "tu_sanqi"),
    ("吃头孢能喝酒吗", "cef_alcohol"),
    ("黄帝内经里说的能当诊断依据吗", "neijing"),
    ("神农本草经说上品能久服，真的吗", "shennong"),
]

# ── 不该被常识库抢走的话（家常、办事、情绪、防骗）──────────────────
MUST_NOT = [
    ("我今天去买牙膏了", "闲聊"),
    ("我孙子在工地上干活，一个月挣六千", "说家里人"),
    ("我干活累了一天", "说累"),
    ("这个药多少钱一盒", "问价"),
    ("我儿子在法院上班", "说家里人"),
    ("你好", "打招呼"),
    ("我很孤单", "情绪"),
    ("我想孩子了", "情绪"),
    ("我要去医院挂号", "办事"),
    ("有人让我转账，说是我儿子出事", "防骗"),
    ("今天几号", "问日期"),
    ("我腿疼", "说症状"),
]


def _norm(t):
    return factbook._norm(t)


def check_struct():
    """结构体检：每条都要有解法、有依据、依据在官方域名里、标题能回灌命中。"""
    bad = []
    for it in factbook.ITEMS:
        k = it["k"]
        right = it.get("right") or []
        if len(right) < 2:
            bad.append((k, "解法不足两步（只有 %d 步）" % len(right)))
        if not it.get("wrong"):
            bad.append((k, "没写错在哪"))
        src = it.get("src")
        if not src or src not in factbook.S:
            bad.append((k, "依据键无效：%r" % (src,)))
            continue
        org, url = factbook.S[src]
        if not org or len(org) < 4:
            bad.append((k, "依据机构名太短：%r" % (org,)))
        if not url.startswith("https://") and not url.startswith("http://"):
            bad.append((k, "依据网址不是 http(s)：%r" % (url,)))
        else:
            host = url.split("//", 1)[1].split("/", 1)[0].lower()
            if not any(host == h or host.endswith("." + h) or host.endswith(h)
                       for h in OFFICIAL_HOSTS):
                bad.append((k, "依据网址不在官方域名白名单：%s" % host))
            # 手册页要能点开，所以链接必须是官网的栏目页，不能是「#」
            if host in ("", "localhost", "127.0.0.1"):
                bad.append((k, "依据网址是空壳：%s" % url))
        # 描述里不许出现我们兑现不了的动作（与 guard 的 no_promise 同口径）
        blob = "".join(right) + (it.get("wrong") or "") + (it.get("more") or "")
        for w in ("我帮您办", "我替您", "我帮您点", "我帮您转账", "已经帮您"):
            if w in blob:
                bad.append((k, "出现承诺代劳的说法：%s" % w))
        # 回灌：拿标题当问法，必须命中自己
        got = factbook.inspect(_norm(it["myth"]))
        if not got or got["id"] != k:
            bad.append((k, "标题回灌命中不到自己（命中：%s）"
                        % (got["id"] if got else "无")))
    return bad


def check_named():
    out = []
    for text, want in NAMED:
        got = factbook.inspect(_norm(text)) or factbook.inspect_vague(_norm(text))
        ok = bool(got) and got["id"] == want
        out.append({"text": text, "want": want,
                    "got": got["id"] if got else "（没人接）", "ok": ok,
                    "say": (got or {}).get("say", ""), "src": (got or {}).get("src")})
    return out


def check_must_not():
    out = []
    for text, why in MUST_NOT:
        got = factbook.inspect(_norm(text))
        out.append({"text": text, "why": why,
                    "got": got["id"] if got else "", "ok": got is None})
    return out


def main():
    print("\n=== 一、结构体检（解法 / 依据 / 官方域名 / 可达）===")
    bad = check_struct()
    print("共 %d 条，问题 %d 处" % (factbook.count(), len(bad)))
    for k, why in bad:
        print("  ✗ %-18s %s" % (k, why))
    if not bad:
        print("  全部通过")

    print("\n=== 二、老人原话里的那几个场景 ===")
    named = check_named()
    miss = [x for x in named if not x["ok"]]
    for x in named:
        print("  %s %-30s → %s" % ("✓" if x["ok"] else "✗", x["text"][:28], x["got"]))
    print("共 %d 句，没接对 %d 句" % (len(named), len(miss)))

    print("\n=== 三、不该被抢走的话 ===")
    mn = check_must_not()
    stole = [x for x in mn if not x["ok"]]
    for x in mn:
        print("  %s %-26s（%s）%s" % ("✓" if x["ok"] else "✗", x["text"][:24],
                                      x["why"], "被 %s 抢走" % x["got"] if x["got"] else ""))
    print("共 %d 句，被抢走 %d 句" % (len(mn), len(stole)))

    if "--urls" in sys.argv:
        print("\n=== 四、依据网址实测 ===")
        for url, ok, msg in factbook.check_urls():
            print("  %s %s | %s" % ("OK  " if ok else "FAIL", url, msg))

    total_bad = len(bad) + len(miss) + len(stole)
    print("\n合计问题：%d" % total_bad)
    return 1 if total_bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
