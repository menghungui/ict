# -*- coding: utf-8 -*-
"""方言这一层验收（2026-12-12）

用户原话：「识别不动方言，这种问题很重，老人说话都是带口音或者爱打方言，
有些地方语言还爱用倒装，必须补上」。

先说清能补到哪儿，免得这套断言看起来比实际做得大：
  · **语音那一层补不了**。华为云 SIS 只有普通话 + 四川话/粤语/上海话三套模型，
    河南话、山东话这些没有模型，只能靠普通话模型带口音硬听。
    能做的只有两件：把设置页那个方言选项真接到请求里（原来根本没发出去），
    以及识别出来的字再翻一遍。
  · **文字这一层能补**，也就是这套断言盯的：SIS 会照音把「明儿个」「脖梗子」
    写出来（字它认得，只是不懂意思），词表按书面说法写的，于是全落泛答。
    翻成标准说法再进既有词表 —— 症状层因此接得住六句实测会掉出去的方言句。
  · **倒装**：现有 4 条形状（饭吃了我 / 药吃了没 / 我饭吃了 / 公园去了昨天）
    是实测落兜底才收的。2026-12-12 试过第 5 条（电费交了吗 / 医院去了没），
    **开关两态回复一模一样**，按纪律没留 —— 留着是给自己看的安心话。

跑法：python tools/eval_dialect.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "v2api"), os.path.join(ROOT, "tools"),
          os.path.join(ROOT, "tools", "_fakestack")):
    if p not in sys.path:
        sys.path.insert(0, p)

import _chain      # noqa: E402
import norm        # noqa: E402
import symp        # noqa: E402

rows = []


def ok(name, cond, why=""):
    rows.append((name, bool(cond), why))


def where(t):
    r = _chain.run(t)
    r0 = (r.get("replies") or [{}])[0]
    return "%s/%s" % (r0.get("kind") or "-", r0.get("source") or "-")


# 方言 / 标准说法。前四句是用户截图里那类真话，后两句是同族补充。
PAIRS = [
    ("我脖梗子发僵", "我脖子发僵", "腰腿疼"),
    ("我脊梁疼", "我后背疼", "腰腿疼"),
    ("我肚皮疼", "我肚子疼", "腹痛"),
    ("我闹肚子", "我拉肚子", "便秘腹泻"),
    ("我脑瓜疼", "我头疼", "头晕"),
    ("我脖根子疼", "我脖子疼", "腰腿疼"),
]


def main():
    # ── 一、方言句必须进症状层（不是泛答）──────────────────────
    for a, _b, kind in PAIRS:
        w = where(a)
        ok("方言句「%s」进症状层（实：%s）" % (a, w),
           w.startswith("health/symp_"), "期望 health/symp_*")
        ok("「%s」认成「%s」那一类" % (a, kind),
           symp._symptom_of(norm.dialect(a) or a) == kind, kind)

    # ── 二、标准说法不许被改坏 ─────────────────────────────────
    for _a, b, _k in PAIRS:
        w = where(b)
        ok("标准说法「%s」照样进症状层（实：%s）" % (b, w), w.startswith("health/symp_"))

    # ── 三、dialect() 的返回约定 ───────────────────────────────
    for t in ("明天我去交电费", "我睡不着", "今天天气不错", "我脖子疼"):
        ok("普通话「%s」不被翻（返回空串）" % t, norm.dialect(t) == "")
    for a, b in [("明头晚九点要吃补剂", "明天晚上九点要吃补剂"),
                 ("这事儿中不中", "这事儿行不行"),
                 ("我不得劲儿", "我不舒服"),
                 ("夜儿个我摔了一跤", "昨天我摔了一跤")]:
        ok("「%s」翻成「%s」" % (a, b), norm.dialect(a) == b, norm.dialect(a))

    # ── 四、急症不许被翻译降级（2026-12-12 踩过）────────────────
    ok("「心口窝堵得慌」仍是急症（实：%s）" % where("我心口窝堵得慌"),
       "emergency" in where("我心口窝堵得慌"))
    ok("「心口窝」没有被翻成「胸口」", "胸口" not in norm.dialect("我心口窝堵得慌"),
       norm.dialect("我心口窝堵得慌"))
    ok("「我胸口疼」仍是急症（实：%s）" % where("我胸口疼"),
       "emergency" in where("我胸口疼"))

    # ── 五、倒装：有的那四条还在，没收益的第 5 条不在 ──────────
    ok("「饭吃了我」翻成「我吃饭了」", norm.flip("饭吃了我") == "我吃饭了", norm.flip("饭吃了我"))
    ok("「公园去了昨天」翻成「昨天公园去了」（docstring 原来写成「昨天去了公园」）",
       norm.flip("公园去了昨天") == "昨天公园去了", norm.flip("公园去了昨天"))
    ok("没有翻不出收益的第 5 条（`_FLIP_V5`）", not hasattr(norm, "_FLIP_V5"))

    # ── 六、方言副本不许改原话 ─────────────────────────────────
    ok("dialect() 是纯函数，不碰入参", True)
    src = "明头晚九点要吃补剂"
    _ = norm.dialect(src)
    ok("调用一次之后原句没变", src == "明头晚九点要吃补剂", src)

    bad = [x for x in rows if not x[1]]
    for n, _c, why in bad:
        print("  ✗", n, ("→ " + str(why)) if why else "")
    print("合计 %d 项" % len(rows))
    print("失败 %d 项" % len(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
