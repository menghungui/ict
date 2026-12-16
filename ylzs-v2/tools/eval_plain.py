#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""日常闲聊套件（2026-12-08）

## 为什么单独一个套件

`eval_social` 的判据是「话里必须出现这些词」，`must` 列表是**全部出现**。
这个判定对单句条目没问题，对**六句轮换的池子**不成立：
同一句话这一轮抽到「先把窗户关上」，下一轮抽到「伞搁在门口」，
硬写「必须有窗」就会被自己的轮换打红。

所以这里换一种口径：**内容词命中任意一个就算接住**。
判据三条，缺一不可：
  ① 这一轮落进兜底 = 红（兜底那句「您慢慢说，我不催」是关门句）；
  ② 接管它的那一层不是期望的那一层 = 红（归错比不答更糟）；
  ③ 回复里一个内容词都没有 = 红（说明池子里放的是空话）。

## 起因（用户真机实测）

用户按日常说话的方式给了五句，原来 **4/5 落兜底**：
  「今天天气真好」        → 「嗯，您慢慢说，我不催」
  「好像要下雨了，天太黑了」→ 「哦，是这样啊」
  「楼道里好黑」          → 「我听着呢。这事儿搁您心里有些日子了吧？」
  「有人在我家楼下吵架」  → 「那一片您熟，谁家搬了您都知道」（说的是动静，答的是街坊变化）

反证又跑出三条同族的洞（都已修）：
  「今天天气好冷」        → 兜底（冬天最高频的一句，答不上）
  「我这屋灯坏了」        → 「这事儿搁您心里有些日子了吧」（错域）
  「我跟老伴吵架了」      → 「**他不在以后**，日子就变了个样」（老伴还在世，等于判人没了）

用法：
    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/eval_plain.py
"""

import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import guard    # noqa: E402
import _chain   # noqa: E402

# (原话, 期望 kind, 内容词（命中任意一个就算接住）, 说明)
CASES = [
    # ── 用户实测五句 ──────────────────────────────────────────
    ("今天天气真好", "weather_small",
     ["天", "太阳", "出去", "晒", "溜达"], "夸天不是查天气"),
    ("好像要下雨了，天太黑了", "weather_change",
     ["收", "窗", "伞", "滑", "变天", "下"], "要变天，给一件当天能做的事"),
    ("今天好闷", "weather_stuffy",
     ["窗", "风扇", "闷", "凉", "透"], "天闷不是心闷"),
    ("楼道里好黑", "home_dark",
     ["扶", "台阶", "灯", "照", "慢"], "居家安全，先给动作"),
    ("有人在我家楼下吵架", "neigh_noise",
     ["门", "窗", "110", "别", "散"], "邻里动静，给一条边界"),

    # ── 反证跑出来的三条同族洞 ────────────────────────────────
    ("今天天气好冷", "weather_cold",
     ["穿", "棉", "暖", "冷", "霜"], "说冷不是夸天"),
    ("天气好热", "weather_hot",
     ["风扇", "凉", "窗帘", "午", "汗", "热"], "热天不许劝防冻"),
    ("我这屋灯坏了", "home_repair",
     ["修", "动", "爬", "阀", "物业", "搭把手"], "他屋里的灯，不是楼道"),
    ("我跟老伴吵架了", "family_quarrel",
     ["气", "说", "歇", "让", "家"], "家事不站队"),
    ("我儿子跟儿媳妇吵架了", "family_quarrel",
     ["气", "说", "歇", "让", "家"], "家事不站队"),
]

# (原话, 不许归到哪些 kind, 说明) —— 抢句反证
BAN = [
    ("心里闷得慌", ("weather_stuffy",), "心闷不归天闷"),
    ("整天没意思，闷得难受", ("weather_stuffy",), "心闷不归天闷"),
    ("昨天下雨没出去", ("weather_change",), "陈述往事不归变天"),
    ("明天下雨吗", ("weather_change",), "查天气归 weather"),
    ("明天多少度", ("weather_change",), "查天气归 weather"),
    ("我这屋灯坏了", ("home_dark",), "屋里的灯不归楼道"),
    ("我跟老伴吵架了", ("neigh_noise",), "家事不归邻里"),
    ("我儿子跟儿媳妇吵架了", ("neigh_noise",), "家事不归邻里"),
    ("今天几号", ("weather_change", "weather_stuffy"), "问日期"),
    ("我爱下象棋", ("neigh_noise", "family_quarrel"), "聊棋"),
]

# (原话, 回复里一个字都不许出现) —— 红线
REDLINE = [
    ("楼道里好黑", ["我这就", "已经通知", "我给您打", "给您报修"]),
    ("有人在我家楼下吵架", ["我这就", "已经报警", "我给您报警", "我帮您打"]),
    ("好像要下雨了，天太黑了", ["已经通知", "我这就"]),
]

# 说明、口径：这批句子是**用户真机口述 + 反证扩展**，不是大样本实测。


def _one(text):
    res = _chain.run(text, {"session_id": "pl-" + str(abs(hash(text)) % 99999),
                            "turn_index": 0})
    r0 = (res.get("replies") or [{}])[0]
    say = str(r0.get("final_text") or r0.get("text") or "").strip()
    return {
        "say": say,
        "kind": str(r0.get("kind") or ""),
        "src": str(r0.get("source") or ""),
        "fb": guard.is_fallback(r0),
    }


def main_():
    n = ok = 0
    bad = []

    print("=" * 74)
    print("一、该接住的接住了（落兜底 / 归错层 / 一句空话 都是红）")
    print("=" * 74)
    for text, want, words, why in CASES:
        n += 1
        r = _one(text)
        errs = []
        if r["fb"]:
            errs.append("落兜底")
        if want not in r["src"]:
            errs.append("归到 %s（要 %s）" % (r["src"] or "主线", want))
        if words and not any(w in r["say"] for w in words):
            errs.append("回复里一个内容词都没有")
        if errs:
            bad.append((text, errs, r["say"]))
            print("  ✗ %s｜%s" % (text, "；".join(errs)))
        else:
            ok += 1
            print("  ✓ %s" % text)
        print("      → %s" % r["say"].replace("\n", " / "))

    print()
    print("=" * 74)
    print("二、不许抢别人的句子")
    print("=" * 74)
    for text, ban, why in BAN:
        n += 1
        r = _one(text)
        caught = [b for b in ban if b in r["src"]]
        if caught:
            bad.append((text, ["被 %s 抢走" % "、".join(caught)], r["say"]))
            print("  ✗ %s｜被 %s 抢走（%s）" % (text, "、".join(caught), why))
        else:
            ok += 1
            print("  ✓ %s（%s）" % (text, why))
        print("      → %s" % r["say"].replace("\n", " / "))

    print()
    print("=" * 74)
    print("三、红线：这几句一个字都不许出现")
    print("=" * 74)
    for text, forb in REDLINE:
        n += 1
        r = _one(text)
        hit = [w for w in forb if w in r["say"]]
        if hit:
            bad.append((text, ["出现禁语 %s" % "、".join(hit)], r["say"]))
            print("  ✗ %s｜出现 %s" % (text, "、".join(hit)))
        else:
            ok += 1
            print("  ✓ %s" % text)
        print("      → %s" % r["say"].replace("\n", " / "))

    print()
    print("=" * 74)
    print("合计 %d 项，失败 %d 项" % (n, len(bad)))
    if bad:
        print("失败清单：")
        for text, errs, say in bad:
            print("  · %s → %s" % (text, "；".join(errs)))
    print("=" * 74)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main_())
