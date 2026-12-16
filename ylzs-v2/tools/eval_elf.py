"""小包插话体检（2026-11-24 新建）

用户的要求是两条硬指标，这个脚本就是拿它们当判据：
  「最少三轮回答中参与一次回答」
  「识别到重要信息必辅助主 AI 进行回答」

六组：
  ① 重要信息必说话 —— 诈骗 / 急症 / 育儿 / 血压 / 情绪，一句都不许漏
  ② 三轮一次 —— 连续 12 轮日常，间隔不许超过 3
  ③ 不许抢话 —— 小包那句不能和小智那句重复
  ④ 不许说假话 —— 不出现「我帮您」「我这就」「三步」「点下面」「我给您」
  ⑤ 标点 —— 不出现感叹号、不出现 ASCII 颜文字、一句最多一个 ~
  ⑥ 不许连着说同一句

跑法：python tools/eval_elf.py
"""
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, r"D:/ylzs/backend/algo")

import guard          # noqa: E402
import orchestrator   # noqa: E402
import elfsay         # noqa: E402

# ① 重要信息：必须有小包那句
MUST = [
    ("诈骗", "有人让我转账"),
    ("诈骗", "他说我中奖了，要先交税"),
    ("急症", "我胸口疼得厉害"),
    ("急症", "我吐血了"),
    ("育儿", "我孙子三岁还不会说话"),
    ("育儿", "孩子身上起红疹了"),
    ("血压", "血压 185 115"),
    ("情绪", "我心里空落落的"),
    ("情绪", "我孤单"),
]

# ② 日常：不该被当成重要信息，用来测节奏
DAILY = [
    "我想吃碗烩面", "今天天气冷", "我今年七十二了", "我年轻时候在厂里上班",
    "我孙子考上大学了", "院子里那棵石榴熟了", "我腿脚不利索了",
    "睡不着觉", "我养了只猫", "早上去公园走了两圈",
    "我爱看戏", "中午吃的面条",
]

BAD_WORDS = ("我帮您", "我这就", "三步", "点下面", "我给您", "包在我身上")
ASCII_FACE = re.compile(r"[\^\-_]{2,}|[（(][\s]*[A-Za-z]{1,4}[\s]*[)）]")


def run(text, ctx):
    """走一遍和小包相关的完整链路：编排 → 守卫 → 插话。"""
    res = orchestrator.handle_turn(text, ctx, None)
    res, _ = guard.apply(text, res)
    res = elfsay.attach(text, res, ctx)
    return res


def main():
    rows = []
    problems = []

    # ① 必说
    for kind, text in MUST:
        ctx = {"session_id": "elf-must"}
        res = run(text, ctx)
        say = res.get("elf_say") or ""
        ok = bool(say)
        rows.append({"n": 1, "kind": kind, "text": text,
                     "say": say or "（没说话）", "ok": ok})
        if not ok:
            problems.append("①重要信息没开口：%s（%s）" % (text, kind))

    # ② 三轮一次
    ctx = {"session_id": "elf-daily"}
    seq = []
    for t in DAILY:
        res = run(t, ctx)
        ctx = res.get("next_context") or ctx
        seq.append(res.get("elf_say") or "")
    # 间隔：找相邻两次开口的下标差
    idx = [i for i, s in enumerate(seq) if s]
    gaps = [idx[i + 1] - idx[i] for i in range(len(idx) - 1)]
    worst = max(gaps) if gaps else 99
    ok2 = bool(idx) and worst <= 3
    rows.append({"n": 2, "kind": "节奏", "text": "12 轮日常",
                 "say": "开口 %d 次，最大间隔 %d 轮" % (len(idx), worst), "ok": ok2})
    if not ok2:
        problems.append("②三轮一次没做到：最大间隔 %d 轮" % worst)

    # ③ 不抢话 + ④ 假话 + ⑤ 标点 + ⑥ 重复
    ctx = {"session_id": "elf-check"}
    last = ""
    for t in (DAILY + [x[1] for x in MUST]):
        res = run(t, ctx)
        ctx = res.get("next_context") or ctx
        say = res.get("elf_say") or ""
        if not say:
            continue
        main_say = str((res.get("replies") or [{}])[0].get("final_text") or "")
        # ③ 两条不能一字不差
        ok3 = say.strip() != main_say.strip()
        # ④
        bad = [w for w in BAD_WORDS if w in say]
        ok4 = not bad
        # ⑤
        ok5 = ("！" not in say and "!" not in say
               and not ASCII_FACE.search(say) and say.count("~") <= 1)
        # ⑥
        ok6 = say != last
        last = say
        ok = ok3 and ok4 and ok5 and ok6
        note = []
        if not ok3:
            note.append("和小智那句重复")
        if bad:
            note.append("说了假话：" + "/".join(bad))
        if not ok5:
            note.append("标点不合格")
        if not ok6:
            note.append("连着说同一句")
        rows.append({"n": 3, "kind": "检查", "text": t,
                     "say": say, "ok": ok, "note": "；".join(note)})
        if not ok:
            problems.append("③④⑤⑥ %s：%s" % (t, "；".join(note)))

    # ── 输出 ─────────────────────────────────────────────────
    print("\n=== 小包插话体检 ===\n")
    for r in rows:
        print(("OK  " if r["ok"] else "BAD ") + "| %d | %s | %s | %s%s" % (
            r["n"], r["kind"], r["text"],
            r["say"].replace("\n", " "),
            ("  ← " + r["note"]) if r.get("note") else ""))
    # ⑦ 语病：{call} 后面不许再跟第二人称或自然自称
    #
    # 2026-12-02 这个错一天里犯了两次：「{call}您慢慢讲」拼出「您您慢慢讲」，
    # 「{call}咱先做一件小事」拼出「您咱先做」。而 elfsay.py 自己的注释里
    # 早就写着「{call} 已经是『您』，模板里不能再写一个『您』」——
    # 注释管不住手，必须机器扫。
    _src = io.open(os.path.join(ROOT, "v2api", "elfsay.py"),
                   encoding="utf-8").read()
    _lines = _src.split("\n")
    for m in re.finditer(r"\{call\}(您|咱|我)", _src):
        _ln = _src[:m.start()].count("\n") + 1
        # 跳过注释：注释里写着「第一版写成 {call}您」这种反面教材，不是真语病。
        if _lines[_ln - 1].lstrip().startswith("#"):
            continue
        problems.append("语病：elfsay.py 第 %d 行「{call}%s」拼出来是「您%s」"
                        % (_ln, m.group(1), m.group(1)))
        rows.append({"n": 0, "kind": "语病", "text": "第 %d 行" % _ln,
                     "say": "{call}" + m.group(1), "ok": False})

    print("\n合计 %d 条，问题 %d 处" % (len(rows), len(problems)))
    for p in problems:
        print("  · " + p)

    # 写文档
    md = ["# 小包插话体检（自动生成）", "",
          "判据来自用户原话：「最少三轮回答中参与一次回答」"
          "「识别到重要信息必辅助主 AI 进行回答」。", "",
          "| 组 | 场景 | 老人说 | 小包说 | 结果 |", "|---|---|---|---|---|"]
    for r in rows:
        md.append("| %d | %s | %s | %s | %s |" % (
            r["n"], r["kind"], r["text"], r["say"].replace("|", "/"),
            "OK" if r["ok"] else "**失败**"))
    md.append("")
    md.append("合计 %d 条，问题 %d 处。" % (len(rows), len(problems)))
    if problems:
        md.append("")
        for p in problems:
            md.append("- " + p)
    out = os.path.join(ROOT, "docs", "评测结果-小包插话.md")
    io.open(out, "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")
    print("\n已写入 " + out)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
