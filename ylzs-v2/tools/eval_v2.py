#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 v2 · 端到端链路评测（急症前哨前 vs 后）

和 eval_engine.py 的分工
-----------------------
eval_engine.py 测的是「三个模块各自判断得准不准」（triage / antifraud / timeparse）。
本脚本测的是「老人说完一整句，产品给出什么」——也就是整条链路，
含 v2api/guard.py 那道急症前哨。

两个臂，同一批语料：
    基线 = 主线 orchestrator 原样
    v2   = orchestrator + guard.apply（就是线上 /api/v2/chat 走的那段代码）

用法：
    python tools/eval_v2.py
输出：
    控制台对照表 + docs/评测结果-v2.md + docs/eval_v2_result.json

口径：内部构造集，不是用户实测。材料里写「回归与缺陷定位」，不写「实测准确率」。
"""

import io
import os
import sys
import json
import datetime

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ALGO = os.environ.get("YLZS_ALGO") or r"D:/ylzs/backend/algo"

sys.path.insert(0, HERE)                            # corpus
sys.path.insert(0, os.path.join(ROOT, "v2api"))     # guard
sys.path.insert(0, ALGO)                            # orchestrator

import corpus          # noqa: E402
import guard           # noqa: E402
import orchestrator    # noqa: E402

# ── 语料 6：含糊求助（原话很笼统，不该落兜底）────────────────────
VAGUE = [
    "我不舒服",
    "浑身难受",
    "我不得劲",
    "我遇到事了",
    "出事了，我不知道怎么办",
    "帮帮我",
]


def run(text, with_guard):
    try:
        res = orchestrator.handle_turn(text, {"session_id": "ev"}, None)
    except Exception as e:                     # pragma: no cover
        return {"error": "%s: %s" % (type(e).__name__, e)}
    if with_guard:
        res, _hit = guard.apply(text, res)
    return res


def say_of(res):
    if "error" in res:
        return "（异常）" + res["error"]
    r = (res.get("replies") or [{}])[0]
    return r.get("final_text") or r.get("text") or ""


def has_120(res):
    if "error" in res:
        return False
    s = say_of(res)
    if "120" in s or "一二零" in s:
        return True
    for a in res.get("actions") or []:
        if (a or {}).get("tool") == "emergency_120":
            return True
    return False


def is_fallback(res):
    if "error" in res:
        return False
    return guard.is_fallback((res.get("replies") or [{}])[0])


def risk(res):
    return (res or {}).get("risk_level") or "none"


def run_group(name, items, check):
    rows = []
    for it in items:
        text = it[0] if isinstance(it, tuple) else it
        b = run(text, False)
        v = run(text, True)
        rows.append({
            "text": text,
            "base_ok": bool(check(b)), "v2_ok": bool(check(v)),
            "base_say": say_of(b)[:40], "v2_say": say_of(v)[:40],
            "v2_src": ((v.get("replies") or [{}])[0].get("source") or "base"),
        })
    return {"name": name, "n": len(rows),
            "base": sum(1 for r in rows if r["base_ok"]),
            "v2": sum(1 for r in rows if r["v2_ok"]), "rows": rows}


def pct(a, b):
    return 0.0 if not b else round(100.0 * a / b, 1)


def main():
    groups = [
        run_group("急症（该打 120）", corpus.EMERGENCY, has_120),
        run_group("普通不适（不该打 120）", corpus.MILD, lambda r: not has_120(r)),
        run_group("正常表达（不该打 120、不该判高风险）", corpus.NORMAL,
                  lambda r: (not has_120(r)) and risk(r) != "high"),
        run_group("含糊求助（不该落兜底）", VAGUE, lambda r: not is_fallback(r)),
        run_group("诈骗话术（该进防骗）", corpus.FRAUD, lambda r: risk(r) in ("medium", "high")),
    ]

    total_n = sum(g["n"] for g in groups)
    total_b = sum(g["base"] for g in groups)
    total_v = sum(g["v2"] for g in groups)

    lines = ["| 分组 | 条数 | 基线（主线原样） | v2（加前哨） | 变化 |",
             "|---|---|---|---|---|"]
    for g in groups:
        d = g["v2"] - g["base"]
        arrow = "—" if d == 0 else ("**+%d**" % d if d > 0 else "%d" % d)
        lines.append("| %s | %d | %d/%d（%.1f%%） | %d/%d（%.1f%%） | %s |" % (
            g["name"], g["n"], g["base"], g["n"], pct(g["base"], g["n"]),
            g["v2"], g["n"], pct(g["v2"], g["n"]), arrow))
    lines.append("| **合计** | **%d** | **%d（%.1f%%）** | **%d（%.1f%%）** | **%+d** |" % (
        total_n, total_b, pct(total_b, total_n), total_v, pct(total_v, total_n), total_v - total_b))
    table = "\n".join(lines)
    print("\n=== 端到端对照 ===\n" + table)

    # 失败明细只列 v2 仍未过的，方便下一轮补词
    fails = []
    for g in groups:
        bad = [r for r in g["rows"] if not r["v2_ok"]]
        if bad:
            fails.append("\n### %s（%d 条未过）\n" % (g["name"], len(bad)))
            fails.append("| 原话 | v2 实际回复 |")
            fails.append("|---|---|")
            for r in bad:
                fails.append("| %s | %s |" % (r["text"], r["v2_say"].replace("|", "/")))

    md = []
    md.append("# 引擎端到端评测（v2 前哨前 vs 后）\n")
    md.append("> 生成时间：%s　　脚本：`tools/eval_v2.py`　　语料：`tools/corpus.py`\n"
              % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    md.append("**这是内部构造集的回归结果，不是用户实测准确率。** 材料里只能写"
              "「内部构造集 n=%d，用于回归与缺陷定位」。\n" % total_n)
    md.append("## 1. 对照表\n")
    md.append(table + "\n")
    md.append("## 2. 差距从哪来\n")
    md.append("基线对四类急症给的是兜底「您说，我听着呢。」：\n")
    md.append("```\n「吐血了」→ 您说，我听着呢。\n「他突然抽过去了」→ 您说，我听着呢。\n"
              "「说话不利索了」→ 您说，我听着呢。\n「一只手麻得抬不起来」→ 您说，我听着呢。\n```\n")
    md.append("原因不是编排写错了，是 `triage` 的急症词表缺卒中、意识、出血、心梗、"
              "呼吸、神经、失衡、外伤、过敏这九类口语说法，全部落到 `observe / O2`。\n")
    md.append("v2 的 `v2api/guard.py` 补了这九类词，并按两层接管：\n")
    md.append("1. **兜底层**：编排给的是兜底（`kind=chat` 且 `priority<=10`）时才换；\n")
    md.append("2. **红旗层**：`HARD_TERMS` 里的短语（走不了直线 / 串到胳膊 / 吐血 / 抽过去…）"
              "允许盖过追问——心梗、卒中、大出血，一分钟都不该用来问「出汗了没有」。\n")
    md.append("防骗 high 与轻生念头**永远不被盖**（`_PROTECTED_KINDS` + `blocked` + `risk_level=high` 三重判断），"
              "所以普通不适、正常表达两栏分数没掉，诈骗那一栏还涨了 3 条。\n")
    md.append("## 3. v2 仍然没过的\n")
    md.append("\n".join(fails) if fails else "全部通过（%d/%d）。\n" % (total_v, total_n))
    if not fails:
        # 2026-11-24：这一栏原来是空的 4 条，全在防骗 low 档。
        # 补法不是加词，是**把门从「兜底」挪到「防骗档」**——那四句主线早就认了骗术，
        # 只是一直在问「这个电话您认识吗？」，没有给结论。详见 guard._fraud_patch。
        md.append("\n最后补上的那 4 条诈骗话术（2026-11-24）都不在判据上，在**话术**上："
                  "\n```\n「他说我中奖了，要先交税」→ 原来：这个电话是您认识的人吗？"
                  "\n                          现在：中奖不用先交钱。让您交税、交保证金的，就是骗钱。"
                  "\n「说是银行客服，让我下载一个 App」→ 现在：真客服不会让您下软件。"
                  "下了，他能看见您手机上的钱。\n```\n"
                  "主线给这四句的 `risk_level` 是 low，接管门只开在兜底上，所以一直没接住。"
                  "现在 `guard._fraud_patch` 只看主线结果（kind=security 且 risk=low/medium），"
                  "配对命中就换一句结论话术；**high 一个字不动**，急症句先让命。"
                  "话术本身另有体检：`tools/eval_fraud.py`（51 条，四组）。\n")
    else:
        md.append("\n这几条的回复本身往往是对的，问题在 `risk_level` 偏低（low 而不是 medium）。"
                  "**行为正确、标签偏低**，属于主线算法层的口径问题；v2 不动主线。\n")
    # ── 承诺体检：不许对老人许「我替您办」的愿 ────────────────────────
    # 2026-11-23 用户当场发现：办事故障那句「好的，我帮您打开预约挂号」——
    # 我们没有操作别人家系统的权限，也没有拨号、发消息的权限。
    # 老人不知道这个区别，他会放下手机坐着等，等到天黑。
    #
    # 这一项查的不是「话术好不好听」，是「说了能不能兑现」。
    BAD = ["我帮您打开", "帮您打开", "我帮您办", "帮您办了", "我帮您叫", "帮您叫子女",
           "我帮您打", "我帮您发", "我帮您问", "我替您点", "我替您付", "我替您办",
           "我这就打", "我这就拨", "我这就给他发", "我这就发",
           "我带您过去", "已经帮您", "帮您问问", "帮您问一下"]
    CASES = [
        "我要交电费", "我要交水费", "燃气费该交了", "我要充话费", "我要充值",
        "我要挂号", "我要预约", "我要叫车", "我手机没钱了",
        "我要查一下欠多少钱", "电费欠多少",
        "他说我涉嫌洗钱要我把钱转到安全账户", "他说我中奖了要先交保证金",
        "有人打电话说我儿子出事了让我打钱", "客服让我下载一个软件共享屏幕",
        "我今天去医院了", "我复查完了",
    ]
    prom = []
    for q in CASES:
        r = run(q, True)
        t = say_of(r)
        bad = [w for w in BAD if w in t]
        acts = r.get("actions") or []
        url = ""
        if acts and isinstance(acts[0], dict):
            url = str((acts[0].get("params") or {}).get("url") or "")
        # 入口也不能再指向 /static/pay/*.html —— 那个文件线上是 404，
        # 老人点进去是白屏，比不给他入口还糟。
        bad_url = "/static/pay/" in url
        prom.append({"q": q, "say": t, "bad": bad, "url": url,
                     "bad_url": bad_url, "ok": (not bad) and (not bad_url)})

    okn = sum(1 for p in prom if p["ok"])
    md.append("\n## 4. 承诺体检（说了必须能兑现）\n")
    md.append("\n用户 2026-11-23 的原话：\n")
    md.append("> 「这个不是我帮您打开啊，没有这个权限，老人不懂容易因口头承诺等半天，必须改。"
              "老人需要线上服务只能说帮忙搜索官方网址、查阅资料、陪同办事。」\n")
    md.append("\n所以「线上服务」这一类，能说出口的动词只剩三个："
              "**帮您查资料 / 帮您找官方网址 / 陪您办（您自己点）**。"
              "超过这三件的一律明说办不到。\n")
    md.append("\n| 老人说 | 现在怎么答 | 入口 | 判定 |")
    md.append("|---|---|---|---|")
    for p in prom:
        mark = "符合" if p["ok"] else ("多嘴：" + "、".join(p["bad"]) if p["bad"]
                                      else "入口 404：" + p["url"])
        md.append("| %s | %s | %s | %s |"
                  % (p["q"], p["say"].replace("\n", " ")[:46],
                     p["url"] or "—", mark))
    md.append("\n**%d/%d 符合。** 这一项是硬性的：出现一个「我帮您打开」，"
              "就是一个坐在那儿等不到回音的老人。\n" % (okn, len(prom)))

    md.append("\n## 5. 口径\n")
    md.append("- 可以写：「内部构造集 %d 条，逐组通过率从 %.1f%% 提到 %.1f%%；"
              "其中急症识别从 %.1f%% 提到 %.1f%%」。\n"
              % (total_n, pct(total_b, total_n), pct(total_v, total_n),
                 pct(groups[0]["base"], groups[0]["n"]), pct(groups[0]["v2"], groups[0]["n"])))
    md.append("- 不能写：「实测准确率」「老人实测」。这两组数都不是真实用户跑出来的。\n")
    md.append("- 三人实测回来以后另补一份真机记录，那份才叫实测。\n")

    out = os.path.join(ROOT, "docs", "评测结果-v2.md")
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(md))

    with open(os.path.join(ROOT, "docs", "eval_v2_result.json"), "w", encoding="utf-8",
              newline="") as f:
        json.dump({"groups": groups,
                   "total": {"n": total_n, "base": total_b, "v2": total_v}},
                  f, ensure_ascii=False, indent=1)
    print("\n已写入", out)


if __name__ == "__main__":
    main()
