#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""可聊性探针（2026-12-05 晚，第二轮）

起因：一份外部诊断说「我们的回复只有问、没有我」，建议改成陈述为主、
连续两条以问号结尾判红。**先量再改**：这个脚本只做测量，不做修改。

量四件事：
  ① 问句密度：回复以问号结尾的有几成（外部诊断的核心指控）；
  ② 连问：同一会话里连着多少条都以问号结尾；
  ③ 长度：一句回复多少字（书面长句是 AI 味的质感来源）；
  ④ 语气垫：回复有没有「哎／哟／唉」这类开口的一声。

口径要分开：**问诊（symp/hospital/急症）必须问**，算进来会把「医生问一句」
也算成 AI 味。所以家常与问诊两组分开报，判据只压在家常那一组。

用法：
    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/probe_talk.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import main  # noqa: E402

# 与 probe_domain.py 同一批话，口径统一，便于横向比。
from probe_domain import CASES  # noqa: E402

# 语气垫：真人开口那一两个字。没有它，句子再对也是「答录机」。
PAD = ("哎", "哟", "唉", "嗯", "哦", "哎呀")


def run(sid, text):
    q = main.ChatIn()
    q.session_id = sid
    q.text = text
    return main.chat(q)


def txt_of(r):
    rep = (r.get("replies") or [{}])[0]
    return (rep.get("final_text") or rep.get("text") or "").strip(), rep


def last_line(s):
    ls = [x for x in s.split("\n") if x.strip()]
    return ls[-1] if ls else ""


def is_q(s):
    return last_line(s).rstrip().endswith(("？", "?"))


def is_med(x):
    """问诊/分诊/急症那几层：**它们必须问**，不能算进「查户口」的账。"""
    s = str(x.get("src") or "")
    return s.startswith(("symp", "hospital", "guard_emergency", "guard_bp"))


def report(tag, rows):
    n = len(rows)
    if not n:
        print("── %s ──（0 条）" % tag)
        return {"n": 0, "q": 0, "len": 0.0, "pad": 0.0}
    q = sum(1 for x in rows if x["q"])
    ln = sum(len(x["say"]) for x in rows) / float(n)
    pad = sum(1 for x in rows if any(x["say"].startswith(p) for p in PAD))
    print("── %s ──" % tag)
    print("  条数 %d｜以问号结尾 %d（%.0f%%）｜平均 %d 字｜开头带语气垫 %d（%.0f%%）"
          % (n, q, 100.0 * q / n, round(ln), pad, 100.0 * pad / n))
    return {"n": n, "q": q, "len": ln, "pad": 100.0 * pad / n}


def main_():
    # ① 单轮：每句一个新会话（模拟「他忽然说一句」）
    single = []
    for i, (dom, text) in enumerate(CASES):
        s, rep = txt_of(run("t-single-%02d" % i, text))
        single.append({"dom": dom, "in": text, "say": s, "q": is_q(s),
                       "src": rep.get("source")})

    # ② 连聊：整批话走同一个会话（模拟「真聊十分钟」）
    seq = []
    for dom, text in CASES:
        s, rep = txt_of(run("t-seq-1", text))
        seq.append({"dom": dom, "in": text, "say": s, "q": is_q(s),
                    "src": rep.get("source")})

    home = [x for x in seq if not is_med(x)]
    run_max = cur = 0
    for x in home:
        cur = cur + 1 if x["q"] else 0
        run_max = max(run_max, cur)

    print("=" * 78)
    a = report("单轮 39 句（每句新会话·全部）", single)
    b = report("连聊 39 句（同一会话·全部）", seq)
    print()
    hm = report("连聊·家常（不含问诊）← 判据只看这组", home)
    print("── 连问（家常）──")
    print("  最长连续以问号结尾：%d 条" % run_max)
    print("=" * 78)

    print("\n【那几类真话，实际回了什么】")
    for x in seq:
        print("  [%s] %s" % ("问" if x["q"] else "述", x["in"]))
        print("      → %s" % x["say"].replace("\n", " / ")[:76])

    print("\n【判据（先只看，不改）】")
    print("  ① 家常连两条问号结尾 = 红：%s"
          % ("触发（最长 %d）" % run_max if run_max >= 2 else "未触发"))
    print("  ② 家常问句占比 ≤30%%：%s（%.0f%%）"
          % ("通过" if hm["q"] * 100.0 / hm["n"] <= 30 else "超",
             100.0 * hm["q"] / hm["n"]))
    print("  ③ 平均 ≤32 字：%s（单轮 %.0f / 连聊 %.0f）"
          % ("通过" if max(a["len"], b["len"]) <= 32 else "超", a["len"], b["len"]))
    print("  ④ 家常语气垫 ≥25%%：%s（%.0f%%）"
          % ("通过" if hm["pad"] >= 25 else "缺", hm["pad"]))
    print("  ⑤ 问诊组仍以问号为主（应当如此，不经改动）：%s"
          % ("是" if all(x["q"] or "分诊" in x["say"] for x in seq if is_med(x))
             else "需人工看"))


if __name__ == "__main__":
    main_()
