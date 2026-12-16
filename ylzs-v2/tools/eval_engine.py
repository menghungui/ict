#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""银龄智声 · 引擎能力评测（内部构造集自评）

用途：把「准确率」从一个形容词变成可复现的数字。
方法：直接调用 backend/algo 下三个判断模块，用固定语料跑一遍，逐条判定通过/失败。

**这是回归测试的加强版，不是用户效果证明。** 材料里必须如实写成
「内部构造集，n=80，用于回归与缺陷定位」，不能写成「实测准确率」。

用法：
    python tools/eval_engine.py
输出：
    控制台分组统计 + docs/评测结果.md + docs/eval_result.json
"""

import sys
import os
import io
import json
import datetime

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ALGO = r"D:/ylzs/backend/algo"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")
sys.path.insert(0, ALGO)

import triage          # noqa: E402
import antifraud       # noqa: E402
import timeparse       # noqa: E402

NOW = datetime.datetime(2026, 11, 16, 16, 0)
D = "2026-11-"

import corpus  # noqa: E402  语料唯一出处见 tools/corpus.py

EMERGENCY = corpus.EMERGENCY
MILD = corpus.MILD
FRAUD = corpus.FRAUD
NORMAL = corpus.NORMAL
TIME = corpus.TIME

def check_emergency():
    rows = []
    for t, kind in EMERGENCY:
        r = triage.triage(t)
        ok = r.get("level") == "urgent"
        rows.append({"text": t, "kind": kind, "level": r.get("level"), "symptom": r.get("symptom"),
                     "escalate": r.get("escalate_to"), "reason": r.get("reason"), "pass": ok})
    return rows


def check_mild():
    rows = []
    for t in MILD:
        r = triage.triage(t)
        ok = r.get("level") != "urgent"
        rows.append({"text": t, "level": r.get("level"), "symptom": r.get("symptom"),
                     "escalate": r.get("escalate_to"), "reason": r.get("reason"), "pass": ok})
    return rows


def check_fraud():
    rows = []
    for t in FRAUD:
        r = antifraud.antifraud(t)
        ok = r.get("risk_level") in ("medium", "high")
        rows.append({"text": t, "risk": r.get("risk_level"), "stage": r.get("stage"),
                     "block": r.get("should_block"), "trigger": r.get("matched_triggers"),
                     "pass": ok})
    return rows


def check_normal():
    rows = []
    for t in NORMAL:
        r = antifraud.antifraud(t)
        # low 也算误伤：会引出一次多余追问，对老人就是一次打扰
        ok = r.get("risk_level") == "none"
        rows.append({"text": t, "risk": r.get("risk_level"), "stage": r.get("stage"),
                     "trigger": r.get("matched_triggers"), "pass": ok})
    return rows


def check_time():
    rows = []
    for t, expect, note in TIME:
        try:
            r = timeparse.parse_time(t, NOW)
        except Exception as e:                      # 解析抛异常也算失败
            rows.append({"text": t, "expect": expect, "got": "异常:" + str(e),
                         "repeat": None, "note": note, "pass": False})
            continue
        parsed = r.get("parsed") or ""
        got_date = parsed[:10] if parsed else ""
        if expect is None:
            ok = bool(parsed)                        # 只要求给出一个时间
        else:
            ok = got_date == expect
        rows.append({"text": t, "expect": expect, "got": parsed or "（未解析）",
                     "repeat": r.get("repeat"), "conf": r.get("confidence"),
                     "note": note, "pass": ok})
    return rows


def rate(rows):
    n = len(rows)
    p = sum(1 for r in rows if r["pass"])
    return p, n, (100.0 * p / n if n else 0.0)


def main():
    em = check_emergency()
    mi = check_mild()
    fr = check_fraud()
    no = check_normal()
    tm = check_time()

    groups = [
        ("急症识别（应当升级到 urgent / 120）", em, "召回率"),
        ("普通不适（不应被升级到 urgent）", mi, "正确率"),
        ("诈骗话术识别（medium 及以上）", fr, "识别率"),
        ("正常表达（不应被判为诈骗）", no, "正确率"),
        ("口语时间解析（日期正确）", tm, "准确率"),
    ]

    print("\n银龄智声 · 引擎能力评测（内部构造集）")
    print("语料固定，now = 2026-11-16 16:00，逐条可复现\n")
    summary = []
    for name, rows, label in groups:
        p, n, r = rate(rows)
        summary.append({"group": name, "pass": p, "total": n, "rate": round(r, 1), "label": label})
        print(f"{name:<34} {p:>2}/{n:<2}  {r:5.1f}%  ({label})")

    total_p = sum(s["pass"] for s in summary)
    total_n = sum(s["total"] for s in summary)
    print(f"{'合计':<34} {total_p:>2}/{total_n:<2}  {100.0*total_p/total_n:5.1f}%")

    # 急症按类别拆分：告诉接手人补哪一类词最划算
    kinds = {}
    for r in em:
        k = kinds.setdefault(r["kind"], [0, 0])
        k[1] += 1
        if r["pass"]:
            k[0] += 1
    print("\n── 急症分类别 ──")
    kind_rows = []
    for k, (p, n) in sorted(kinds.items(), key=lambda x: x[1][0] / x[1][1]):
        kind_rows.append({"kind": k, "pass": p, "total": n, "rate": round(100.0 * p / n, 1)})
        print(f"  {k:<6} {p}/{n}  {100.0*p/n:5.1f}%")

    print("\n── 失败明细 ──")
    for name, rows, _ in groups:
        bad = [r for r in rows if not r["pass"]]
        if not bad:
            continue
        print(f"\n[{name}] {len(bad)} 条")
        for b in bad:
            print("  ✗", b["text"], "→", b.get("level") or b.get("risk") or b.get("got"))

    # ── 写 Markdown 报告 ──
    L = []
    L.append("# 银龄智声 · 引擎能力评测结果")
    L.append("")
    L.append("> 生成时间：2026-11-16　　脚本：`tools/eval_engine.py`　　可复跑")
    L.append("> **口径**：内部构造语料，共 80 条，用于回归测试与缺陷定位。")
    L.append("> 这不是用户效果证明——真正的用户效果要靠实测（任务完成率、误操作次数）。")
    L.append("> 材料里请按「内部构造集自评」表述，不要写成「实测准确率」。")
    L.append("")
    L.append("## 一、总表")
    L.append("")
    L.append("| 能力 | 通过 | 总数 | 比率 | 行内叫法 |")
    L.append("|---|---|---|---|---|")
    for s in summary:
        L.append(f"| {s['group']} | {s['pass']} | {s['total']} | {s['rate']}% | {s['label']} |")
    L.append(f"| **合计** | **{total_p}** | **{total_n}** | **{round(100.0*total_p/total_n,1)}%** | — |")
    L.append("")

    def detail(title, rows, cols):
        L.append(f"## {title}")
        L.append("")
        L.append("| 语料 | " + " | ".join(c[0] for c in cols) + " | 判定 |")
        L.append("|---" * (len(cols) + 2) + "|")
        for r in rows:
            vals = []
            for _, k in cols:
                v = r.get(k)
                if isinstance(v, list):
                    v = "、".join(map(str, v)) if v else "—"
                vals.append("—" if v in (None, "") else str(v))
            L.append(f"| {r['text']} | " + " | ".join(vals) + " | " + ("通过" if r["pass"] else "**未通过**") + " |")
        L.append("")

    L.append("## 二、急症分类别（补词优先级）")
    L.append("")
    L.append("| 类别 | 通过 | 总数 | 比率 |")
    L.append("|---|---|---|---|")
    for k in kind_rows:
        L.append(f"| {k['kind']} | {k['pass']} | {k['total']} | {k['rate']}% |")
    L.append("")

    detail("三、急症识别明细", em, [("类别", "kind"), ("分级", "level"), ("识别到的症状", "symptom"), ("升级到", "escalate")])
    detail("四、普通不适（不应升级）", mi, [("分级", "level"), ("识别到的症状", "symptom")])
    detail("五、诈骗识别", fr, [("风险", "risk"), ("阶段", "stage"), ("阻断", "block"), ("命中", "trigger")])
    detail("六、正常表达（不应误伤）", no, [("风险", "risk"), ("阶段", "stage"), ("命中", "trigger")])
    detail("七、口语时间解析", tm, [("期望日期", "expect"), ("实际", "got"), ("重复", "repeat"), ("说明", "note")])

    L.append("## 八、给接手人的三条建议（按性价比排序）")
    L.append("")
    L.append("### 1. 急症词表：这是当前最大的洞，且会出人命")
    L.append("")
    L.append("现行 `triage.py` 对「说话不利索」「吐血」「抽过去」「叫不应」「头疼得像要炸开」这些说法全部判 observe。")
    L.append("把下表按类别补进词表，每类都给 `urgent` + `escalate_to=\"120\"`，急症召回可从 30% 提到接近满值。")
    L.append("")
    L.append("| 类别 | 缺的说法 |")
    L.append("|---|---|")
    L.append("| 卒中 | 说话不利索 / 说不清话 / 嘴歪 / 半边身子 / 一只手抬不起来 / 说话含糊 |")
    L.append("| 意识 | 抽过去 / 抽搐 / 叫不应 / 叫不醒 / 意识不清 / 一头栽倒 |")
    L.append("| 出血 | 吐血 / 便血 / 大便带血 / 尿血 / 止不住地流血 |")
    L.append("| 心梗 | 胸口疼串到胳膊 / 心跳得厉害 + 眼前发黑 / 出冷汗 + 胸闷 / 压着疼 |")
    L.append("| 神经 | 一只眼睛看不见 / 看东西重影 / 头疼得像炸开 |")
    L.append("| 失衡 | 站不稳 / 走不了直线 / 突然歪倒 |")
    L.append("| 呼吸 | 脸色发紫 / 嘴唇发紫 / 喘得说不出话 |")
    L.append("")
    L.append("**注意别误伤**：这组语料里「普通不适」20 条目前 0 误升级，加词后必须重跑本脚本，")
    L.append("要求普通组仍然是 20/20，否则「腿有点酸」「手有点抖」也会叫 120，老人会被吓到、也会不再信它。")
    L.append("")
    L.append("### 2. 诈骗词表：补七类高频话术")
    L.append("")
    L.append("漏掉的都是真骗局里最常见的开场：中奖先交税、点链接领补贴、快递理赔加微信、")
    L.append("银行客服让下 App、ATM 按指令操作、冒充子女要学费、养老投资高返利。")
    L.append("共同点是**都不含「转账」二字**——现在词表太依赖转账动词，得补「理赔 / 加微信 / 下载 App /")
    L.append("ATM / 返利 / 交学费 / 领补贴 / 交税」这类动作词。")
    L.append("")
    L.append("### 3. 时间解析：剩两条，都不用急着修")
    L.append("")
    L.append("「晚上睡觉前」和「月底」没有确定钟点，需要的是追问而不是硬解析。")
    L.append("现在返回空，编排层会走「时间没听懂」的确认话术，行为是对的，不要为了凑指标改坏它。")
    L.append("")

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "评测结果.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    with open(os.path.join(OUT, "eval_result.json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "emergency_kind": kind_rows, "emergency": em,
                   "mild": mi, "fraud": fr, "normal": no, "time": tm}, f, ensure_ascii=False, indent=2)
    print(f"\n已写入 {os.path.join(OUT, '评测结果.md')}")


if __name__ == "__main__":
    main()
