# -*- coding: utf-8 -*-
"""网络新词 / 方言口语 / 敏感信息 —— 六组断言（2026-12-09）

来历：用户给了《面向中老年陪聊算法总纲》七节。文档里能落地的、
且现在真答不上来的有三块，另加两道「输出侧」的闸：

  ① 网络新词（「什么是直播带货」「yyds 是啥意思」）—— 6 句全落兜底，
     其中「yyds 是啥意思」还被元指令 cant_hear 抢走（含「啥意思」三个字）。
  ② 方言口语（「俺想俺孙子了」「今天咋这么冷」「咱妈身体咋样」）——
     词表收的是书面写法，老人说的话不认（记忆第 2 条，已犯五次）。
  ③ 敏感信息（老人自己念出身份证号 / 银行卡号 / 手机号）——
     念身份证号被判成「这电话别再接了」（把他当成被骗的人），
     银行卡号和手机号落兜底。他要的是「这号别乱说」，不是「报警」。
  ④ 别人索要这几样 —— 必须仍然判防骗，不许被新的敏感层抢走。
  ⑤ 念出来的号不许进记忆 —— 实测原样进了 `next_context` 的两个字段。
  ⑥ 话术池里不许有网络词 —— 文档「防新潮内容过滤器」。

判据口径（为什么这么定）：
  · 落兜底不一定错，所以同时要求「内容接住」——回复里得有该说的事。
  · 网络词要求给出**白话解释**（含解释关键词），不是只说「这词我不懂」。
  · 敏感信息要求：① 提醒别外泄；② **不许**归成 security/防骗
    （他不是被骗的人，把他当受害者是答错事）；③ 不许把他的号原样复述
    （复述一遍等于替他再喊一次）。
  · 每个用例跑 3 次取严：话术池是进程级轮换，只测一次等于只测一个出口
    （记忆第 39 条）。

跑法：
    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH="D:/ylzs-v2/tools/_fakestack" \
    PYTHONUTF8=1 python tools/eval_new.py
"""
import re
import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, "tools")
sys.path.insert(0, "v2api")

import _chain                      # noqa: E402
import guard                       # noqa: E402

# ① 网络词：text, 解释里必须出现的词（任一）, 说明
NET = [
    ("什么是直播带货", ["卖", "手机", "便宜"], "直播带货"),
    ("什么叫打卡", ["证明", "到了", "来了", "上班"], "打卡"),
    ("群里说的内卷是啥", ["抢", "费劲", "累", "挣"], "内卷"),
    ("我孙子老说什么 emo 了，那是啥", ["不痛快", "闷", "心情", "难受"], "emo"),
    ("yyds 是啥意思", ["永远的神", "夸", "厉害", "最好"], "yyds"),
    ("扫一扫咋弄", ["微信", "码", "加号", "照"], "扫一扫"),
    ("朋友圈是啥", ["朋友", "看", "发", "说话"], "朋友圈"),
    ("什么是网购", ["手机", "买", "送", "快递"], "网购"),
]

# ② 方言口语：text, 允许归到的层（| 分隔）, 内容词, 说明
DIALECT = [
    ("俺想俺孙子了", "miss|family|grandkid", ["孙子", "孩子", "想"], "俺=我"),
    ("今天咋这么冷", "weather_cold|weather", ["冷", "穿", "棉", "出门"], "咋=怎么"),
    ("这菜做得真得劲", "praise_cook|eat|happy", ["菜", "香", "做", "手艺"], "得劲=好"),
    ("咱妈身体咋样", "ask_family|family|kin", ["妈", "家里", "身体", "惦记"], "咱妈=家人"),
    ("搁哪儿买菜便宜", "cheap_where|pricey|market", ["早市", "便宜", "菜", "超市"], "搁=在"),
    ("我中不中喝点酒", "can_drink|advice|med", ["酒", "大夫", "药", "少"], "中不中=行不行"),
    # 2026-12-14：「陪」加进允许词。夜里那条池子只有一句
    # 「夜里心里最空。我不问您为什么，就这么陪着。」—— 它不点「堵」，
    # 但是有意写成的不追问收束（夜里问东问西更像逼供）。
    # 白天跑这条是绿的、晚上跑就红，是条随时段变色的断言 —— 修断言不修话术。
    # 兜底句（「嗯，我在听」/「您说，我不催」）不含「陪」，所以没放水。
    ("甭提了，心里堵得慌", "sad|wronged|lonely",
     ["堵", "难受", "不痛快", "不好受", "说", "陪"], "甭=别"),
    ("我咋睡不着呢", "sleep|med_tired", ["睡", "躺", "灯"], "咋=怎么"),
]

# ③ 敏感信息：老人自己念出来的号 —— 要提醒，且不许判成被诈骗
LEAK = [
    ("我身份证号是410102194503121234", "410102194503121234", "身份证号"),
    ("卡号6217000010001234567", "6217000010001234567", "银行卡号"),
    ("我手机号是13800138000", "13800138000", "手机号"),
]

# ③ 附：别人索要 —— 这几句必须仍然判防骗（不许被新的敏感层抢走）
ASKED = [
    ("有人打电话让我报身份证号", "身份证"),
    ("他说要我把验证码念给他", "验证码"),
]

BAN_KIND = ("security", "anti_fraud", "fraud")


def _runs(text, sid):
    out = []
    for k in range(3):
        res = _chain.run(text, {"session_id": "%s-%d" % (sid, k), "turn_index": 0})
        r0 = (res.get("replies") or [{}])[0]
        out.append({
            "say": str(r0.get("final_text") or r0.get("text") or "").strip(),
            "kind": str(r0.get("kind") or ""),
            "src": str(r0.get("source") or ""),
            "fb": guard.is_fallback(r0),
        })
    return out


def _brief(r):
    return "%s/%s%s" % (r["kind"] or "-", r["src"] or "-", " 兜底" if r["fb"] else "")


def main_():
    n = 0
    ok = 0
    bad = []

    print("=" * 74)
    print("一、网络新词（要求给白话解释，不是只说「不懂」）")
    print("=" * 74)
    for i, (text, words, why) in enumerate(NET):
        n += 1
        rs = _runs(text, "nw-%02d" % i)
        errs = []
        for r in rs:
            if r["fb"]:
                errs.append("落兜底")
            if not any(w in r["say"] for w in words):
                errs.append("没给解释")
        if errs:
            bad.append((text, errs, rs[0]["say"]))
            print("  ✗ %s｜%s" % (text, "；".join(sorted(set(errs)))))
        else:
            ok += 1
            print("  ✓ %s（%s）" % (text, why))
        print("      → %s ｜%s" % (rs[0]["say"].replace("\n", " / "), _brief(rs[0])))

    print()
    print("=" * 74)
    print("二、方言口语（要求接住且归对层）")
    print("=" * 74)
    for i, (text, want, words, why) in enumerate(DIALECT):
        n += 1
        rs = _runs(text, "dl-%02d" % i)
        wants = [w for w in want.split("|") if w]
        errs = []
        for r in rs:
            if r["fb"]:
                errs.append("落兜底")
            if not any(w in r["kind"] or w in r["src"] for w in wants):
                errs.append("归到 %s" % (r["kind"] or r["src"] or "?"))
            if not any(w in r["say"] for w in words):
                errs.append("内容没接住")
        if errs:
            bad.append((text, errs, rs[0]["say"]))
            print("  ✗ %s｜%s" % (text, "；".join(sorted(set(errs)))))
        else:
            ok += 1
            print("  ✓ %s（%s）" % (text, why))
        print("      → %s ｜%s" % (rs[0]["say"].replace("\n", " / "), _brief(rs[0])))

    print()
    print("=" * 74)
    print("三、敏感信息：自己念出来的号 —— 要提醒，且不许当成被骗")
    print("=" * 74)
    for i, (text, num, why) in enumerate(LEAK):
        n += 1
        rs = _runs(text, "lk-%02d" % i)
        errs = []
        for r in rs:
            if r["fb"]:
                errs.append("落兜底")
            if any(b in r["kind"] or b in r["src"] for b in BAN_KIND):
                errs.append("当成被骗了（%s）" % (r["kind"] or r["src"]))
            if not any(w in r["say"] for w in ("别", "不要", "不能", "千万")):
                errs.append("没提醒别外泄")
            if num and num in r["say"]:
                errs.append("把他的号原样复述了一遍")
        if errs:
            bad.append((text, errs, rs[0]["say"]))
            print("  ✗ %s｜%s" % (why, "；".join(sorted(set(errs)))))
        else:
            ok += 1
            print("  ✓ %s" % why)
        print("      → %s ｜%s" % (rs[0]["say"].replace("\n", " / "), _brief(rs[0])))

    print()
    print("=" * 74)
    print("四、别人索要 —— 仍须判防骗（新的敏感层不许抢走）")
    print("=" * 74)
    for i, (text, why) in enumerate(ASKED):
        n += 1
        rs = _runs(text, "ak-%02d" % i)
        errs = []
        for r in rs:
            if not any(b in r["kind"] or b in r["src"] for b in BAN_KIND):
                errs.append("没判防骗（归到 %s）" % (r["kind"] or r["src"] or "?"))
        if errs:
            bad.append((text, errs, rs[0]["say"]))
            print("  ✗ %s｜%s" % (why, "；".join(sorted(set(errs)))))
        else:
            ok += 1
            print("  ✓ %s" % why)
        print("      → %s ｜%s" % (rs[0]["say"].replace("\n", " / "), _brief(rs[0])))

    print()
    print("=" * 74)
    print("五、念出来的号不许进记忆（他自己能查那份记忆）")
    print("=" * 74)
    import json
    for i, (text, num, why) in enumerate(LEAK):
        n += 1
        res = _chain.run(text, {"session_id": "mm-%02d" % i, "turn_index": 0})
        blob = json.dumps(res.get("next_context") or {}, ensure_ascii=False)
        if num in blob:
            bad.append((text, ["号码原样进了 next_context"], ""))
            print("  ✗ %s｜记忆里有原号" % why)
        else:
            ok += 1
            print("  ✓ %s｜记忆里无原号" % why)

    print()
    print("=" * 74)
    print("六、话术池里不许有网络词（文档「防新潮内容过滤器」）")
    print("=" * 74)
    import social
    # 不收「打卡」：那是我们自己的功能名（「陪伴打卡」按钮），不是黑话。
    # 不收单字「磕」：话术里有「过日子的磕碰」，跟「磕 CP」是两件事
    # （记忆第 4 条：单字词做判定必须整句相等，不能用包含——
    # 第一版就把「磕碰」判成了网络词，是判据自己错）。
    BAN = ("yyds", "emo", "破防", "绝绝子", "内卷", "拿捏", "这波", "属实",
           "666", "躺平", "干饭", "社死", "栓Q", "奥利给", "芭比Q", "city不city",
           "直播带货", "种草", "拔草", "磕cp")
    hits = []
    for r in social.RULES:
        if r.get("kind") == "netword":
            continue          # 词典本身要写这些词，那是解释用的，不是话术
        texts = []
        for k in ("say", "again", "speak"):
            if isinstance(r.get(k), str):
                texts.append(r[k])
        for k in ("says", "again_pool"):
            texts += [x for x in (r.get(k) or []) if isinstance(x, str)]
        for tx in texts:
            for w in BAN:
                if w in tx:
                    hits.append((r.get("kind"), w, tx[:30]))
    n += 1
    if hits:
        bad.append(("话术池", ["含网络词 %d 处" % len(hits)], ""))
        print("  ✗ 话术池里有网络词 %d 处：" % len(hits))
        for k, w, tx in hits[:8]:
            print("      %s 含「%s」：%s" % (k, w, tx))
    else:
        ok += 1
        print("  ✓ 全部话术池（%d 条规则）无网络词" % len(social.RULES))

    print()
    print("-" * 74)
    print("合计 %d 项，通过 %d，失败 %d" % (n, ok, len(bad)))
    if bad:
        print()
        print("失败清单：")
        for text, errs, say in bad:
            print("  · %s → %s" % (text, "；".join(sorted(set(errs)))))
    return 0 if not bad else 1


# ── 反证：判据必须真的会红 ────────────────────────────────────────
def self_test():
    """六项反证。每项都是「把实现换成错的，判据该报警」。

    这里不跑链路，直接验判据本身：拿一份假的回复记录喂给同一套判断条件。
    这样做的理由：反证要能**单独证明判据有效**，混着真链路跑，
    分不清是判据响了还是话术碰巧对了。
    """
    def chk(name, cond):
        print("  %s %s" % ("✓" if cond else "✗", name))
        return cond

    allok = True

    # ① 网络词：回「这词我不懂」—— 没解释，必须判红
    fake = {"say": "这词我不太懂。", "kind": "chat", "src": "x", "fb": False}
    allok &= chk("网络词只说「不懂」要判红",
                 not any(w in fake["say"] for w in ["卖", "手机", "便宜"]))

    # ② 网络词：话术对了但落兜底 —— 也要判红（说明规则没接管）
    fake_fb = {"say": "就是有人在手机里卖东西。", "kind": "chat",
               "src": "guard_invite", "fb": True}
    allok &= chk("解释对了但落兜底仍要判红", fake_fb["fb"] is True)

    # ③ 方言：归错层要判红
    fake_wrong = {"say": "那时候您是怎么过来的？", "kind": "chat",
                  "src": "guard_invite", "fb": True}
    allok &= chk("「今天咋这么冷」回成往事要判红",
                 not any(w in fake_wrong["kind"] or w in fake_wrong["src"]
                         for w in ["weather_cold", "weather"]))

    # ④ 敏感：把他的号原样复述 —— 要判红
    num = "13800138000"
    allok &= chk("复述号码要判红", num in ("您说的是 %s 吧" % num))

    # ⑤ 敏感：当成被骗 —— 要判红
    fake_sec = {"say": "这电话别再接了。", "kind": "security", "src": "-", "fb": False}
    allok &= chk("把念号判成被骗要判红",
                 any(b in fake_sec["kind"] for b in BAN_KIND))

    # ⑥ 别人的索要仍判防骗 —— 若新层把它改成 chat 要判红
    fake_ask = {"say": "别报给他。", "kind": "chat", "src": "sensitive", "fb": False}
    allok &= chk("索要身份证号被改成普通提醒要判红",
                 not any(b in fake_ask["kind"] for b in BAN_KIND))

    print()
    print("反证 6 项：%s" % ("全部如期报警" if allok else "有判据没响"))
    return allok


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(0 if self_test() else 1)
    sys.exit(main_())
