#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""改写鲁棒性探针（2026-12-02）。

测什么
------
用户反馈：同一句话，加个「很」「有点」「啊」，或者换个说法，就落兜底了；
而且小智和小包一起犯，看起来像同一个毛病。

本脚本不改任何被测代码，只做一件事：给每族语料一个**标准说法**，
再给 4–6 个**同义改写**（加程度副词、加语气助词、换口语说法），
同一批跑过去，看有多少条落进兜底。

判据（三层，从窄到宽）
    exact   = 最终说出口的就是 guard._PLAIN_FALLBACK 原文
    invite  = source == "guard_invite"（七句轮换那批）
    都算 fallback。

用法
    PYTHONPATH=tools/_fakestack python tools/probe_paraphrase.py
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ALGO = os.environ.get("YLZS_ALGO") or r"D:/ylzs/backend/algo"

sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, ALGO)

import guard          # noqa: E402
import _chain        # noqa: E402  完整链路（与 main.py 同序）
import orchestrator   # noqa: E402
import hospital       # noqa: E402
import symp           # noqa: E402
import easter         # noqa: E402
import chatplay       # noqa: E402
import healthlog      # noqa: E402
import elfsay         # noqa: E402

FB_EXACT = "您说，我听着呢"


def fresh_ctx():
    return {"session_id": "probe-para", "turn_index": 0, "user_id": "probe"}


def _ft(res):
    reps = res.get("replies") or []
    if reps and isinstance(reps[0], dict):
        one = reps[0]
        return str(one.get("final_text") or one.get("text") or "").strip()
    return str(res.get("final_text") or "").strip()


def run(text):
    """跑一轮完整链路。**链路本身在 `tools/_chain.py`**，此处不再自己复刻。

    第一版探针只跑「主线 + guard」，于是「我腰不太舒服」「我会不会是大病」
    全被算成兜底 —— 其实它们在 symp / hospital 那两层有正经答案。
    后来又发现 `collect_fallback.py` 犯了同一个错：两处各写一份链路，
    改一处忘另一处。所以抽成一份，两个工具都用它。
    """
    try:
        res = _chain.run(text, fresh_ctx())
    except Exception as e:                    # noqa: BLE001
        return "ERROR:%s" % type(e).__name__, str(e)[:60]
    r0 = (res.get("replies") or [{}])[0]
    say = str(r0.get("final_text") or r0.get("text") or "")
    src = str(r0.get("source") or "-")
    return src, say


def is_fallback(src, say):
    if src == "guard_invite":
        return True
    if FB_EXACT in say:
        return True
    # 兜底七句原文之一也算（source 可能被其它层覆写成 chat）
    for s in guard._FALL_INVITE:
        if say.strip() == s:
            return True
    return False


# ── 语料：每族第一条是「标准说法」，后面是改写 ─────────────────────
FAMILIES = [
    ("打招呼", [
        "你好",
        "你好呀",
        "小智你好啊",
        "您好，在吗",
        "喂，你好你好",
    ]),
    ("问身份", [
        "你是谁",
        "你叫什么名字",
        "你是个啥东西啊",
        "你是机器人吗",
    ]),
    ("饿", [
        "我饿了",
        "我很饿",
        "我有点饿了",
        "我肚子好饿啊",
        "我饿得不行了",
        "这会儿特别想吃口热的",
    ]),
    ("睡不着", [
        "我睡不着",
        "我昨晚一夜没睡着",
        "我怎么也睡不着啊",
        "我翻来覆去就是睡不着",
        "我睡觉特别费劲",
    ]),
    ("一个人", [
        "我一个人在家",
        "我一个人住挺没意思的",
        "家里就我一个人，闷得慌",
        "孩子都不在身边，就我一个",
        "一天到晚连个说话的人都没有",
    ]),
    ("腰疼", [
        "我腰疼",
        "我这腰疼得厉害",
        "我腰老是疼",
        "腰这一块疼了好些天了",
        "我腰不太舒服",
    ]),
    ("无聊", [
        "我没事干",
        "我天天闲着没事干",
        "我一个人在家怪无聊的",
        "闲得慌",
        "一天到晚没事做，熬时间",
    ]),
    ("想孩子", [
        "我想我儿子了",
        "我挺想孩子的",
        "好久没见着孩子了，想得慌",
        "孩子在外地，我心里惦记",
    ]),
    ("害怕", [
        "我有点害怕",
        "我一个人住着，心里怕",
        "晚上就我一个人，挺怕的",
        "我就怕出点事没人知道",
    ]),
    ("受气", [
        "儿媳妇气我",
        "我让儿媳妇给气着了",
        "今天被儿媳妇说了几句，心里堵得慌",
        "我在这个家里就是个外人",
    ]),
    ("天气", [
        "今天天气怎么样",
        "今天冷不冷啊",
        "外面下雨了吗",
        "明天要不要带伞",
    ]),
    ("打电话", [
        "怎么打电话",
        "我想给我儿子打个电话",
        "这个电话怎么拨啊",
        "我想跟孩子说说话，怎么弄",
    ]),
    ("吃药", [
        "我该吃药了吗",
        "这个药一天吃几回",
        "我忘了吃药咋办",
        "这个药饭前吃还是饭后吃",
    ]),
    ("看病", [
        "我看病挂哪个科",
        "我该去哪个医院",
        "这病要不要紧",
        "我会不会是大病",
    ]),
    ("饿了谁做饭", [
        "今天中午吃什么",
        "我一个人懒得做饭",
        "做饭太麻烦了，一个人不值当",
    ]),
]


def main():
    total = fb = 0
    fam_rows = []
    detail = []
    for name, cases in FAMILIES:
        n = len(cases)
        k = 0
        for c in cases:
            src, say = run(c)
            f = is_fallback(src, say)
            total += 1
            if f:
                fb += 1
                k += 1
            detail.append((name, c, src, say, f))
        fam_rows.append((name, n, k, n - k))

    print("=" * 74)
    print("改写鲁棒性探针 · %d 族 %d 句" % (len(FAMILIES), total))
    print("=" * 74)
    print("%-12s %4s %6s %6s %8s" % ("族", "句数", "兜底", "命中", "命中率"))
    print("-" * 74)
    for name, n, k, ok in fam_rows:
        flag = "  <<<" if ok == 0 else ("  <" if ok * 2 <= n else "")
        print("%-12s %4d %6d %6d %7.0f%%%s"
              % (name, n, k, ok, 100.0 * ok / n, flag))
    print("-" * 74)
    print("%-12s %4d %6d %6d %7.1f%%"
          % ("合计", total, fb, total - fb, 100.0 * (total - fb) / total))
    print("\n各句明细（只列落兜底的）：")
    for name, c, src, say, f in detail:
        if f:
            print("  [%s] %-22s → %s" % (name, c, src))
    return 0


if __name__ == "__main__":
    sys.exit(main())
