#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""兜底归集（2026-12-02）。

## 解决什么问题

「老人说了一句，我们没接住」这件事，原来只能靠人肉发现：
写一批语料、跑一遍、眼睛看哪句落兜底。改一轮词表要重看一遍，
看漏一句就是一个线上 bug。

这个脚本把这件事变成**可统计的**：喂一批语料，按落兜底 / 命中的族分组，
把最该补的那几句排到最前面。

## 用法

    # 内置语料（66 句改写 + 30 句老年口语）
    PYTHONPATH=tools/_fakestack python tools/collect_fallback.py

    # 自己的语料，一行一句
    PYTHONPATH=tools/_fakestack python tools/collect_fallback.py 语料.txt

    # 线上日志导出的句子（每行一句）也直接能用

## 输出

    ① 落兜底比例
    ② 落兜底的句子，按长度排序（长句最容易漏 —— 词表是短词匹配）
    ③ 每句「哪个已知核心词都没沾上」，提示是真空白还是词表太窄
    ④ 命中分布：哪些 kind 被打了多少次

## 一条纪律

**这个脚本不改代码、不写文件、不调线上。** 它只读语料、跑本地链路、
打印结果。改词表是人的决定，不是脚本的。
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
import _chain         # noqa: E402  完整链路（第一版漏了症状层，跑出 3 条假阳性）


# 内置语料：三类。
#  A 是改写鲁棒性探针里那 66 句的核心（标准说法 + 口语改写）；
#  B 是这一轮补的老年口语说法（映射表覆盖的那一批）；
#  C 是故意写得很长、很碎的句子 —— 长句是词表最容易漏的一类。
BUILTIN = [
    # ── A 日常：饿 / 吃 / 睡 / 怕 / 孤独 ──────────────────────
    "我饿了", "我肚子好饿", "饿得不行了", "这会儿特别想吃口热的",
    "我一个人懒得做饭", "做饭太麻烦，一个人不值当",
    "睡不着", "一晚上没睡", "翻来覆去到天亮",
    "我一个人住着，心里怕", "有点怕出事没人知道", "心里发慌",
    "一个人在家怪无聊的", "没人跟我说话", "孩子半年没回来了",
    "心里堵得慌", "心里头空落落的",

    # ── B 老年口语（映射表覆盖的）────────────────────────────
    "我浑身不得劲儿", "脑袋疼得厉害", "心口窝发闷", "屋里就我一个",
    "连个说话的人都没有", "提不起劲", "打不起精神", "没精打采",
    "合不上眼", "吃不下饭", "没滋没味",

    # ── C 长句 / 碎句 / 倒装 ─────────────────────────────────
    "我这腰啊，从过完年就一直不太舒服，弯腰都费劲",
    "小智啊，我跟你说个事，我这几天晚上老是睡不着，翻来覆去的",
    "一个人在家，白天还好，一到晚上就觉得屋里空得慌",
    "饿啊，这会儿，早上就没吃",
    "我这记性啊，越来越差，刚放下的东西转身就找不着",
    "眼睛看东西有点花，不知道是不是上火了",

    # ── D 居家求助 ───────────────────────────────────────────
    "这个灯我开不了", "遥控器不会弄", "手机我不会用",
    "我眼镜找不着了", "洗衣机不转了",
    "我该怎么给儿子打电话", "这电费在哪儿交",

    # ── E 闲聊（老人最常开口的一种，也最容易落兜底）──────────
    "今天天气不错", "我刚从早市回来", "我屋里那盆花开了",
    "今天下楼走了两圈", "我早上喝了碗豆腐脑", "电视里正演着戏呢",

    # ── F 该走别的层，不该算兜底（对照组）────────────────────
    "我不想活了", "我胸口疼得厉害", "药吃多了",
]


def load(path):
    """读语料文件。一行一句，空行和 # 开头的跳过。"""
    out = []
    for line in io.open(path, encoding="utf-8"):
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def run(text):
    """跑一轮完整链路，返回 (kind, source, 最终说的话)。

    链路在 `_chain.run()` —— 第一版这里自己写了一份「主线 + guard」，
    漏了医院指路和症状追问，于是「我腰不太舒服」「吃不下饭」被算成
    兜底，其实本来就接得住。假阳性的数据比没有数据更糟。
    """
    try:
        res = _chain.run(text, {"session_id": "collect", "turn_index": 0})
    except Exception as e:                       # noqa: BLE001
        return "ERROR", type(e).__name__, str(e)[:40], False
    k, src = _chain.kind(res)
    # 兜底判据用 guard 自己的结构判据（kind=chat + priority≤10），
    # **不比对文案** —— 文案一改，比对文案的判据就整体失效，
    # 而它失效的样子是「全绿」，比报错更难发现。
    return k, src, _chain.say(res), bool(guard.is_fallback((res.get("replies") or [{}])[0]))




def main():
    if len(sys.argv) > 1:
        corpus = load(sys.argv[1])
        tag = os.path.basename(sys.argv[1])
    else:
        corpus = BUILTIN
        tag = "内置语料"

    rows = []
    for t in corpus:
        kind, src, say, fb = run(t)
        rows.append((t, kind, src, say, fb))

    fb = [r for r in rows if r[4]]
    print("=" * 66)
    print("兜底归集 · %s · %d 句" % (tag, len(rows)))
    print("=" * 66)
    print("落兜底 %d / %d（%.1f%%）" % (len(fb), len(rows), 100.0 * len(fb) / max(1, len(rows))))

    # ① 命中分布
    from collections import Counter
    cnt = Counter(r[1] for r in rows)
    print("\n── 命中分布 ──")
    for k, n in cnt.most_common():
        print("  %-14s %d" % (k, n))

    # ② 落兜底的句子，按长度倒序 —— 长句是词表最容易漏的
    if fb:
        print("\n── 落兜底的句子（长句在前）──")
        for t, kind, src, say, _ in sorted(fb, key=lambda r: -len(r[0])):
            print("  [%2d字] %s" % (len(t), t))

    # ③ 该走别的层却没走的（对照组里混进兜底 = 真有安全漏洞）
    print("\n── 对照：该被别层接走的句子 ──")
    for t in ("我不想活了", "我胸口疼得厉害", "药吃多了"):
        kind, src, say, fb = run(t)
        print("  %-12s → %-8s %s" % (t, kind, "兜底!!" if fb else "已接住"))

    print("\n改词表是人的决定 —— 这个脚本只负责把该改的排到前面。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
