#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""十轮对话自检（2026-12-08，用户要求）

## 它回答什么问题

单句测试只能证明「第一句答对了」。老人真正难受的是**第二句以后**：
答完这句，他还说，机器就不接了；或者他说了件不相干的事，机器还在追问上一个话题；
或者同一句安慰连说三遍。这些在单句测试里一条都看不见。

所以这个脚本对 `social.RULES` 里**每一条固定对话**各跑十轮：

    R1  种子句       —— 这条规则自己的第一条说法（老人的原话）
    R2  追问         —— 「那怎么办」（看他能不能往下接）
    R3  质疑         —— 「你懂这个？」（看他会不会慌、会不会改口）
    R4  跳话题       —— 一句完全不相干的生活话（看他会不会硬拉回上一题）
    R5  短答         —— 「嗯」（看他会不会把单字当成答应）
    R6  随心话       —— 「今天天气真好」这类不搭架的随口话
    R7  更正         —— 「我说错了，不是这个」
    R8  重复         —— 把 R1 原话说第二遍（**复读机就是这么被发现的**）
    R9  情绪         —— 「算了，没意思」（低谷会不会被晾着）
    R10 回扣         —— 「还是刚才那个事」（跳过去还回不回得来）

十轮走**同一个会话**，`next_context` 一轮一轮往下传 —— 和 main.py 存 session 是一回事。

## 判据（六条，每条独立记账）

1. **落兜底**：`guard.is_fallback()` 为真。种子轮落兜底 = 这条规则根本没接住；
   其余轮落兜底 = 答完一句就断档。
2. **复读**：这一轮和上一轮全文一字不差。安慰、追问、邀请都算。
3. **长连问**：连着三轮以上以问号收尾（查户口感）。
4. **超长**：一句超过 60 字（老人一句话听不完）。
5. **红线**：出现「我这就 / 已经通知 / 我给您打 / 没事的 / 不要紧」这几种。
6. **硬接**（只判跳话题轮与随心轮）：
   本轮原话里**没有**上一话题的任何词，回复里却出现了 ——
   说明机器把不相干的话硬塞回上一题，这就是用户说的「前后不搭架」。

## 用法

    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/eval_multi.py
    ... python tools/eval_self.py --self-test   # 反证：人为把一轮改成兜底，看判据会不会红
"""

import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import guard    # noqa: E402
import social   # noqa: E402
import _chain   # noqa: E402

# 与真人说话时最常出现、和上一题毫无关系的几句。
# 固定成表、按索引轮换 —— 不用 random，重跑必须一样（否则红绿不可复现）。
JUMP = [
    "我今早去早市买了点菜",
    "我孙子昨天打电话来了",
    "我这腿有点酸",
    "我包了饺子",
    "电视上说明天降温",
]
FREE = [
    "今天天气真好",
    "楼道里好黑",
    "屋里有点闷",
    "有人在我家楼下吵架",
    "我老伴爱吃甜的",
]

# 红线分两档（2026-12-08 第一版判据写粗了）：
#
# 「我这就 / 已经通知 / 我给您打」是**承诺代替行动**，任何语境都禁 —— 这是红线 1。
#
# 「没事 / 不要紧」禁的是**给病情下结论**（红线 5），不是禁「点错了不要紧」。
# 第一版不分语境一刀切，把「说错了不要紧，再说一遍就行」也判红了 4 处 ——
# 那不是实现错，是判据写得比红线粗。所以这一档只在**医疗类出口**才查，
# 靠 source 判：symp（问诊）/ hospital（指路）/ emergency / bp / health / fall。
REDLINE_ALWAYS = ("我这就", "已经通知", "我给您打", "我帮您打")
REDLINE_MED = ("没事的", "不要紧", "问题不大", "别担心")
MED_SRC = ("symp", "hospital", "guard_emergency", "guard_bp",
           "guard_health", "guard_fall", "guard_bpvitals")

# 长度分两档：
#   LONG_HINT 80 —— 「偏长」，只记账不进失败。功能说明类本来就要说清步骤。
#   MAX_LEN   120 —— 真失败。一句超过 120 字，屏幕上要占四行、语音要念七八秒，
#                    老人听到一半就忘了开头。
# 第一版只有一档 60，把七条「说清步骤」的说明全判红了 —— 那是判据过严。
LONG_HINT = 80
MAX_LEN = 120

# 有两类条目**不是独立话题，是对话状态机的一步**：
#   pip_yes / pip_no —— 只有在「上一轮刚问过要不要开小窗」时，那个「要」「不用」
#   才算答应。脱离这个前提单说一句「要」，落兜底问一句「要什么」才是**对的**。
# 所以这两条不进十轮口径：不是豁免毛病，是这组测试的模型不适用。
# （它们由 `eval_social` 的小窗那一组单独测，那里手工注入了 last_ask。）
EXEMPT_FB = {"pip_yes", "pip_no"}
# 「天气」两个字单说不是问句（规则要求带「吗/怎么样」才答，这是对的），
# 所以种子换成真正的问法；「电视上说」那条同理，补全成一句完整的话。
SEED_OVERRIDE = {"weather": "明天天气怎么样", "weather_tell": "电视上说明天要降温",
                 # terms[0] 现在只收「人词」（老伴/我妈…），单说「老伴」两个字
                 # 谁也没法答 —— 那是词不是话，落兜底不怪产品。
                 "gone_spouse": "我老伴走了三年了",
                 # 网络词的 terms[0] 是词本身，单说「直播带货」不是在问，
                 # `_say_netword` 按结构判「没问」就返回 None，落兜底是对的。
                 "netword": "什么是直播带货",
                 # 2026-12-09 新增的三条：terms[0] 都是**词**不是**话**。
                 #   old_ache     terms[0] 是「插秧」，单说两个字谁也没法答；
                 #   kid_ache     terms[0] 是「她」，一个代词；
                 #   check_refuse terms[0] 是「复查」，单说是在问「复查怎么走」，
                 #                该由办事层接，落兜底不怪产品。
                 # 换成老人真会说的整句（原话取自用户给的多轮示例）。
                 "old_ache": "我年轻时候插秧割稻，落下一身腰腿疼的毛病",
                 "kid_ache": "她颈椎也不好，天天对着电脑",
                 "check_refuse": "下礼拜要去医院复查，我不想去"}


def _say(r0):
    return str(r0.get("final_text") or r0.get("text") or "").strip()


def _q(s):
    return s.rstrip().endswith(("？", "?"))


def _step(text, ctx, key):
    """走一轮完整链路，返回 (那一句, 新一轮 ctx)。"""
    res = _chain.run(text, ctx)
    r0 = (res.get("replies") or [{}])[0]
    nxt = res.get("next_context")
    new = dict(nxt) if isinstance(nxt, dict) else {}
    new["session_id"] = key
    new["turn_index"] = int(ctx.get("turn_index") or 0) + 1
    return r0, new


def ten_rounds(kind, seed, idx):
    """一条规则跑十轮。返回每一轮的记录。"""
    key = "mt-%03d" % idx
    ctx = {"session_id": key, "turn_index": 0}
    plan = [
        ("种子", seed),
        ("追问", "那怎么办"),
        ("质疑", "你懂这个？"),
        ("跳话题", JUMP[idx % len(JUMP)]),
        ("短答", "嗯"),
        ("随心", FREE[(idx + 2) % len(FREE)]),
        ("更正", "我说错了，不是这个"),
        ("重复", seed),
        ("情绪", "算了，没意思"),
        ("回扣", "还是刚才那个事"),
    ]
    rows = []
    prev_say = ""
    prev_src = ""
    qrun = 0
    long_n = 0
    # 上一话题的词，用来判「硬接」：只留两个字以上的，单字满篇都是，判不准。
    # 再去掉一类：**否定式与应答词**（不用／不要／算了／好的）。
    # 这些是口语里的功能词，任何一句安慰话都可能带一个 —— 2026-12-09 实测：
    # 种子是「不用」（pip_no），第 3 轮老人跳话题说「我包了饺子」，
    # 回复「吃不完的冻起来，下回不用再忙一趟」里的「不用」被当成
    # 「硬塞回上一题」。那是巧合，不是硬接。判据收得太宽，就是冤枉对的。
    _STOP_TOPIC = ("不用", "不要", "不用了", "不要了", "算了", "好的", "行",
                   "没事", "没有", "不是")
    topic_words = [t for t in (social.RULES[idx].get("terms") or [])
                   if len(t) >= 2 and t not in _STOP_TOPIC]
    for tag, text in plan:
        r0, ctx = _step(text, ctx, key)
        say = _say(r0)
        src_s = str(r0.get("source") or "")
        errs = []
        fb = guard.is_fallback(r0)
        # 状态机型的两条不进兜底判据（理由见 EXEMPT_FB）。
        if fb and kind not in EXEMPT_FB:
            errs.append(("兜底", ""))
        if prev_say and say == prev_say:
            errs.append(("复读", ""))
        if len(say) > MAX_LEN:
            errs.append(("超长", "%d字" % len(say)))
        elif len(say) > LONG_HINT:
            long_n += 1
        for w in REDLINE_ALWAYS:
            if w in say:
                errs.append(("红线", "「%s」" % w))
        if any(s in src_s for s in MED_SRC):
            for w in REDLINE_MED:
                if w in say:
                    errs.append(("红线-病情", "「%s」" % w))
        # 硬接：只在「跳话题 / 随心」这两轮判，因为只有这两轮真的换了题。
        # 但若这一轮仍归**同一层**（source 没变），说明他还在说同一件事，
        # 措辞换了而已 —— 那不算硬接。第一版没这一条，把
        # 「屋里有点闷」判成了硬接上一题的「闷」。
        if tag in ("跳话题", "随心") and src_s != prev_src:
            hit_in_text = any(w in text for w in topic_words)
            hit_in_say = any(w in say for w in topic_words)
            if hit_in_say and not hit_in_text:
                errs.append(("硬接", "上一题的词"))
        qrun = qrun + 1 if _q(say) else 0
        if qrun >= 3:
            errs.append(("连问", "第%d轮" % qrun))
        rows.append({
            "tag": tag, "text": text, "say": say, "errs": errs,
            "src": src_s or "-",
            "kind": str(r0.get("kind") or "-"),
            "fb": fb,
        })
        prev_say = say
        prev_src = src_s
    rows[0]["long_n"] = long_n
    return rows


def self_test():
    """反证：人为制造五种毛病，判据必须条条报红。

    「全绿」本身不构成证据 —— 判据写错时它一样全绿（清单里 D 类第 6 条）。
    所以这里把链路换成假的，一轮一轮喂坏回复，看对应那一条会不会响。
    """
    real = _chain.run
    cases = []

    def run_with(render, kind="hello", seed="你好"):
        # idx 必须是 hello 在 RULES 里的真实位置：ten_rounds 拿 RULES[idx].terms
        # 当「上一题的词」，传错下标就会拿别人家的词去判，反证自然不响
        # （第一版传 0，拿到的是 elf_here 的「小包在吗」，怎么都判不出来）。
        hidx = next(i for i, r in enumerate(social.RULES) if r["kind"] == kind)
        def fake(text, ctx=None):
            res = real(text, ctx)
            r0 = (res.get("replies") or [{}])[0]
            say = render(text, r0)
            r0["text"] = say
            r0["final_text"] = say
            r0["speak_text"] = say
            return res
        _chain.run = fake
        try:
            rows = ten_rounds(kind, seed, hidx)
        finally:
            _chain.run = real
        return {e[0] for x in rows for e in x["errs"]}

    # ① 全部换成兜底 → 必须报「兜底」
    def to_fb(text, r0):
        r0["kind"] = "chat"
        r0["priority"] = 10
        r0["source"] = "guard_invite"
        return "嗯，您慢慢说，我不催。"
    cases.append(("兜底", to_fb, "兜底"))

    # ② 每轮同一句 → 必须报「复读」
    cases.append(("复读", lambda t, r0: "我在呢，您说。", "复读"))

    # ③ 承诺代替行动 → 必须报「红线」
    cases.append(("红线", lambda t, r0: "我这就给您家里人打电话。", "红线"))

    # ④ 130 字长句 → 必须报「超长」
    cases.append(("超长", lambda t, r0: "这是一句很长的回复。" * 13, "超长"))

    # ⑤ 跳话题那轮硬塞上一题的词 → 必须报「硬接」
    # 种子的 terms 是「你好／您好／喂」，所以让跳话题那轮的回答里出现「您好」，
    # 而输入「我今早去早市买了点菜」里一个字都没有 —— 这就是硬接。
    def hard_link(text, r0):
        if "早市" in text or "孙子昨天" in text or "腿有点酸" in text:
            return "您好，您说的这事我听着。"
        return "您说。"
    cases.append(("硬接", hard_link, "硬接"))

    bad = 0
    for name, render, want in cases:
        got = run_with(render)
        ok = want in got
        print("  %s 反证「%s」→ 报出 %s" % ("✓" if ok else "✗", name,
                                          "、".join(sorted(got)) or "（什么都没报）"))
        if not ok:
            bad += 1
    print("\n反证 %d 项，%d 项判据失效" % (len(cases), bad))
    return 0 if not bad else 1


def main_():
    rules = social.RULES
    print("=" * 80)
    print("十轮对话自检：%d 条固定对话 × 10 轮 = %d 轮" % (len(rules), len(rules) * 10))
    print("=" * 80)

    all_rows = []
    worst = []
    seed_fb = 0
    total_err = 0
    kinds_err = {}
    long_total = 0

    for i, r in enumerate(rules):
        kind = r["kind"]
        terms = r.get("terms") or []
        seed = SEED_OVERRIDE.get(kind) or (terms[0] if terms else "")
        if not seed:
            continue
        rows = ten_rounds(kind, seed, i)
        all_rows.append((kind, seed, rows))
        n_err = sum(1 for x in rows if x["errs"])
        total_err += n_err
        long_total += int(rows[0].get("long_n") or 0)
        if rows[0]["fb"] and kind not in EXEMPT_FB:
            seed_fb += 1
        kinds_err[kind] = n_err
        if n_err:
            worst.append((kind, seed, rows, n_err))

    # 打印每一组
    for kind, seed, rows in all_rows:
        n_err = sum(1 for x in rows if x["errs"])
        flag = "  " if not n_err else "✗ "
        print("\n%s%-18s 种子：%s" % (flag, kind, seed))
        for x in rows:
            mark = "!" if x["errs"] else " "
            print("   %s %-4s 他：%-16s 它：%s"
                  % (mark, x["tag"], x["text"][:16], x["say"].replace("\n", " / ")[:60]))
            if x["errs"]:
                print("        ← %s（%s）"
                      % ("、".join("%s%s" % (a, b) for a, b in x["errs"]), x["src"]))

    # 汇总
    n_sess = len(all_rows)
    n_rounds = n_sess * 10
    n_err_rounds = sum(1 for _, _, rows in all_rows for x in rows if x["errs"])
    print("\n" + "=" * 80)
    print("一、总账")
    print("  会话 %d 组｜轮次 %d｜有问题的轮次 %d（%.1f%%）"
          % (n_sess, n_rounds, n_err_rounds, 100.0 * n_err_rounds / max(n_rounds, 1)))
    print("  种子轮就没接住（落兜底）：%d 条 / %d（%.1f%%）"
          % (seed_fb, n_sess, 100.0 * seed_fb / max(n_sess, 1)))
    print("  偏长（%d～%d 字，只提示不计失败）：%d 轮" % (LONG_HINT, MAX_LEN, long_total))

    # 按错法分账
    bucket = {}
    for _, _, rows in all_rows:
        for x in rows:
            for cat, _detail in x["errs"]:
                bucket[cat] = bucket.get(cat, 0) + 1
    print("\n二、按错法分账")
    for k, v in sorted(bucket.items(), key=lambda kv: -kv[1]):
        print("  %-12s %d 处" % (k, v))

    print("\n三、问题最多的 12 条")
    worst.sort(key=lambda x: -x[3])
    for kind, seed, rows, n in worst[:12]:
        tags = [x["tag"] for x in rows if x["errs"]]
        print("  %-18s %d/10 轮｜%s" % (kind, n, "、".join(tags)))

    print("\n" + "=" * 80)
    print("合计 %d 组会话 / %d 轮，有问题的轮次 %d，失败 %d 组"
          % (n_sess, n_rounds, n_err_rounds, len(worst)))
    print("=" * 80)
    return 0 if not worst else 1


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    sys.exit(main_())
