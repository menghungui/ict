# -*- coding: utf-8 -*-
"""反证：方言这一层关掉之后，方言句必须掉回「这儿能办」（2026-12-12）

与 `proof_service.py` / `proof_netinfo.py` 同一套做法：**先把结论反过来试一次**。
只报「现在能答上」不算证据 —— 那可能本来就能答上，与这次改动无关。

一个走过弯路的地方，记在这儿免得下次再走：
第一版只 patch 了 `social._dia_text`，然后拿「标准说法」当输入跑链路，
看到 health 就以为方言层生效了 —— 其实那测的是「老人本来就那么说会怎样」，
跟这一层没关系。**判据必须是「同一句方言输入」在开关两态下的归属层**
（`_chain.run` 的 kind/source），不能拿翻好的句子当输入。
症状层的方言副本在 `symp.apply` 里（`probe = _dia_text(raw) or raw`），
所以要 patch 的是 `symp._dia_text`。

判据（全部按预期报红，反证才算成立）：
  A 关掉方言层，至少 4 条方言句从 health/symp_* 掉回 chat/guard_invite；
  B 它们的标准说法在两态下归属层一致 —— 这层不许改坏本来能答的句子；
  C `dialect()` 对普通话返回空串、对方言返回预期说法；
  D 急症句两态都必须还是 guard_emergency（不许被翻译降级）；
  E 倒装第 5 条没留下（实测零收益，见 norm.py 的说明）。

跑法：python tools/proof_dialect.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, os.path.join(ROOT, "v2api"), os.path.join(HERE, "_fakestack")):
    if p not in sys.path:
        sys.path.insert(0, p)

import _chain                      # noqa: E402
import norm                        # noqa: E402
import symp                        # noqa: E402

# 方言句 / 它的标准说法。选句标准：原句落「这儿能办」，翻了才归症状层。
# 实测有效的全部列出（不挑好看的报）。
PAIRS = [
    ("我脖梗子发僵", "我脖子发僵"),
    ("我脊梁疼", "我后背疼"),
    ("我肚皮疼", "我肚子疼"),
    ("我闹肚子", "我拉肚子"),
    ("我脑瓜疼", "我头疼"),
    ("我脖根子疼", "我脖子疼"),
]

_red = 0
_ok = 0


def red(name):
    global _red
    _red += 1
    print("  红(预期) ", name)


def green(name):
    global _ok
    _ok += 1
    print("  绿(意外) ", name)


def where(res):
    """归属层：kind/source。比文案稳 —— 话术池是进程级轮换，文案每次可能不同。"""
    r0 = (res.get("replies") or [{}])[0]
    return "%s/%s" % (r0.get("kind") or "-", r0.get("source") or "-")


def main():
    real = symp._dia_text

    on = {a: where(_chain.run(a)) for a, _b in PAIRS}
    std_on = {b: where(_chain.run(b)) for _a, b in PAIRS}
    emg_on = where(_chain.run("我心口窝堵得慌"))

    symp._dia_text = lambda t: ""        # 假装没有方言这一层
    try:
        off = {a: where(_chain.run(a)) for a, _b in PAIRS}
        std_off = {b: where(_chain.run(b)) for _a, b in PAIRS}
        emg_off = where(_chain.run("我心口窝堵得慌"))
    finally:
        symp._dia_text = real

    # ── A ────────────────────────────────────────────────────
    print("\nA 关掉方言这一层之后（同一句方言输入）：")
    dropped = []
    for a, _b in PAIRS:
        hit = on[a].startswith("health")
        lost = hit and not off[a].startswith("health")
        if lost:
            dropped.append(a)
        print("    %-12s 有：%-22s 无：%-22s %s" % (a, on[a], off[a], "掉了" if lost else ""))
    if len(dropped) >= 4:
        red("A 关掉后 %d 条从症状层掉回泛答：%s" % (len(dropped), "、".join(dropped)))
    else:
        green("A 只有 %d 条掉回，这层可能是装饰" % len(dropped))

    # ── B ────────────────────────────────────────────────────
    print("\nB 标准说法不受影响：")
    bad = [b for _a, b in PAIRS if std_on[b] != std_off[b]]
    if not bad:
        red("B %d 条标准说法两态一致（没误伤本来能答的句子）" % len(PAIRS))
    else:
        green("B 这些标准说法被改坏了：%s" % "、".join(bad))

    # ── C ────────────────────────────────────────────────────
    print("\nC dialect() 的返回约定：")
    plain = ["明天我去交电费", "我睡不着", "今天天气不错"]
    leak = [t for t in plain if norm.dialect(t) != ""]
    if not leak:
        red("C %d 句普通话都返回空串（不会把原句当副本再匹配一遍）" % len(plain))
    else:
        green("C 这些普通话被误翻了：%s" % "、".join(leak))
    must = {"明头晚九点要吃补剂": "明天晚上九点要吃补剂",
            "这事儿中不中": "这事儿行不行",
            "我不得劲儿": "我不舒服",
            "我脖梗子发僵": "我脖子发僵"}
    wrong = [k for k, v in must.items() if norm.dialect(k) != v]
    if not wrong:
        red("C %d 句方言都翻成了预期说法" % len(must))
    else:
        green("C 这些没翻对：%s" % "、".join(wrong))

    # ── D 急症两个方向都要保住 ─────────────────────────────────
    print("\nD 急症不许被翻译降级：")
    if "emergency" in emg_on:
        red("D 有方言层时「心口窝堵得慌」仍是急症（%s）" % emg_on)
    else:
        green("D 有方言层时它掉出了急症：%s" % emg_on)
    if "emergency" in emg_off:
        red("D 没有方言层时它也是急症（%s）—— 说明这句本来就不靠翻译" % emg_off)
    else:
        green("D 没有方言层时它就不是急症了：%s" % emg_off)

    # ── E ────────────────────────────────────────────────────
    print("\nE 试过但没留的：")
    if not hasattr(norm, "_FLIP_V5"):
        red("E 倒装第 5 条没留下（实测零收益，见 norm.py 的说明）")
    else:
        green("E _FLIP_V5 又出现了 —— 加回来之前先证明它有收益")

    print("\n反证：%d 条按预期报红，%d 条意外" % (_red, _ok))
    return 1 if _ok else 0


if __name__ == "__main__":
    sys.exit(main())
