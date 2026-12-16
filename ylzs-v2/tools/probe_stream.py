#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""流式出声可行性探针（2026-12-05 晚）

起因：拍板「流式出声要」。**先量再改** —— 这个脚本只测，不改。

要回答三个问题，不许凭感觉：
  ① 后端一轮到底多久？如果本来就 20 毫秒，那「等整段生成完才出声」
     这个假设就是错的，流式改后端没有收益；
  ② 一轮到底有几段话？（小智一句 + 小包一句 = 老人要听两段）
     两段是**串行**念完的 —— 这才是能被感知的等待；
  ③ 每段多少字？一段 30 字在 1.0 倍速下约 6 秒。
     如果首段 6 秒、次段 6 秒，那么「先出声」真正的意义是
     **老人 6 秒后听见第一声**，而不是等 12 秒。

用法：
    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/probe_stream.py
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import main  # noqa: E402

from probe_domain import CASES  # noqa: E402

# 语速：普通话约 4.2 字/秒（成人朗读），用来把字数换成秒数。
CPS = 4.2


def run(sid, text):
    q = main.ChatIn()
    q.session_id = sid
    q.text = text
    return main.chat(q)


def segs_of(r):
    """一轮里有几段要念的话。"""
    out = []
    for one in (r.get("replies") or []):
        if not isinstance(one, dict):
            continue
        s = (one.get("speak_text") or one.get("final_text")
             or one.get("text") or "").strip()
        if s:
            out.append(s)
    elf = str(r.get("elf_say") or "").strip()
    if elf:
        out.append(elf)
    return out


def main_():
    times = []
    n_seg = {}
    first_len = []
    second_len = []
    worst = (0, "", "")

    for i, case in enumerate(CASES):
        text = case[1] if isinstance(case, (tuple, list)) else case
        sid = "ps-%03d" % i
        t0 = time.perf_counter()
        r = run(sid, text)
        dt = (time.perf_counter() - t0) * 1000
        times.append(dt)
        ss = segs_of(r)
        n_seg[len(ss)] = n_seg.get(len(ss), 0) + 1
        if ss:
            first_len.append(len(ss[0]))
        if len(ss) > 1:
            second_len.append(len(ss[1]))
        if dt > worst[0]:
            worst = (dt, text, " / ".join(ss)[:40])

    times.sort()
    n = len(times)

    def pct(p):
        return times[min(n - 1, int(n * p))]

    def avg(a):
        return sum(a) / len(a) if a else 0

    print("语料 %d 句" % n)
    print("后端一轮耗时（毫秒）：p50=%.1f  p90=%.1f  max=%.1f  均值=%.1f"
          % (pct(0.5), pct(0.9), times[-1], avg(times)))
    print("最慢一句：%s → %r" % (worst[1], worst[2]))
    print("")
    print("一轮几段话：", dict(sorted(n_seg.items())))
    print("首段字数 均值=%.1f 最长=%d" % (avg(first_len), max(first_len or [0])))
    print("次段字数 均值=%.1f 最长=%d（有次段的 %d 轮）"
          % (avg(second_len), max(second_len or [0]), len(second_len)))
    print("")
    print("按 %.1f 字/秒估算（1.0 倍速，不含合成延迟）：" % CPS)
    print("  首段开口等待 ≈ %.1f 秒" % (avg(first_len) / CPS))
    if second_len:
        print("  两段全听完 ≈ %.1f 秒" % ((avg(first_len) + avg(second_len)) / CPS))
    print("")
    print("判据：后端若 <50 毫秒，则「等生成」不是瓶颈，")
    print("      流式只能做在 TTS 分段上（先念首段，次段边念边合成）。")


if __name__ == "__main__":
    main_()
