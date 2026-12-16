#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""隔代育儿层体检（childcare.py）。

跑法：
    python tools/eval_child.py            # 结构与命中
    python tools/eval_child.py --urls     # 顺带把 6 个依据网址真访问一遍（要外网）

七段：
  一、24 条，每条至少一句能命中，且命中到对的那一条
  二、14 句大人自己的话，一句都不许被这一层抢走
  三、发育类必须先问月龄（没有月龄就不许给结论）
  四、皮疹三轮推进（第一问 → 出门/花草猫狗 → 说不出来就别瞎说）
  五、禁语：贴标签、吓人、编条号
  六、官方那条表的关键条目必须抄对（3 岁不会说名字 / 18 月不会独走）
  七、--urls：依据网址实测

态度：扣不到就报错退出，绝不静默通过 —— 静默通过比不测更坏。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(BASE, "v2api"))

import guard        # noqa: E402
import childcare   # noqa: E402

FAIL = []


def ok(name, cond, detail=""):
    if cond:
        return True
    FAIL.append("%s %s" % (name, detail))
    print("  ✗ %s %s" % (name, detail))
    return False


# ══ 一、每条都要接得住，且接到对的那一条 ═══════════════════════
CASES = [
    ("孩子烫着了", "kid_scald"),
    ("孙子把电池吞下去了", "kid_battery"),
    ("我孙子噎住了，脸都红了", "kid_choke"),
    ("孩子从床上摔下来了", "kid_fall"),
    ("孩子掉水桶里了", "kid_drown"),
    ("孩子抽风了", "kid_seizure"),
    ("孩子喝了84消毒液", "kid_poison"),
    ("给孙子买了个学步车，能用吗", "kid_walker"),
    ("我孙孙三岁还不会说话", "dev_talk"),
    ("孙子十八个月还不会走", "dev_walk"),
    ("人家孩子一岁半就会喊人，我家的还不会", "dev_compare"),
    ("孙子叫他不理，也不看我眼睛", "dev_eye"),
    ("怎么教孩子说话", "dev_teach"),
    ("孩子身上起红疹子了", "rash"),
    ("我打了孙子一巴掌，心里难受", "talk_hit"),
    ("再哭警察就来抓你", "talk_scare"),
    ("孩子躺地上打滚要东西", "talk_cry"),
    ("怎么夸孩子才好", "talk_praise"),
    ("我孙子天天看手机", "talk_screen"),
    ("孩子不吃饭，得追着喂", "talk_feed"),
    ("我儿媳说我没带好", "talk_blame"),
    ("要不要给孙子报早教班", "raise_play"),
    ("孙子什么都让我帮他穿", "raise_self"),
    ("孩子说什么都不听，没法管", "raise_rule"),
]

print("一、24 条命中（每条一句真话）")
for q, want in CASES:
    h = guard.inspect(q, {})
    if not h:
        ok("命中", False, "「%s」没接住" % q)
        continue
    got = str(h.get("id") or "")
    if want == "rash":
        ok("命中", got.startswith("rash"), "「%s」→ %s（应走皮疹）" % (q, got))
    else:
        ok("命中", got.startswith(want), "「%s」→ %s（应 %s）" % (q, got, want))
print("  24 条已跑\n")

# ══ 二、大人自己的话，不许被抢 ═══════════════════════════════
ADULT = [
    "我抽过去了",
    "我烫着了",
    "我胸口疼，串到胳膊",
    "我头晕得厉害",
    "我身上起疹子了",
    "我孙子考上大学了",
    "我儿子在外地打工，说今年不回来",
    "我孙女给我买了件棉袄",
    "我孩子下个月结婚",
    "我孙子让我给他转点钱",
    "我今天包了饺子",
    "我老伴走了三年了",
    "欠我工钱两年了",
    "血压高，药能不能停",
]
print("二、14 句大人的话，不许被育儿层抢走")
for q in ADULT:
    h = guard.inspect(q, {})
    got = str((h or {}).get("id") or "")
    # 只有「我身上起疹子了」可以走成人过敏，别的都不该落进育儿层
    if got.startswith(("kid_", "dev_", "rash", "talk_", "raise_")):
        ok("不抢", False, "「%s」被育儿层抢成 %s" % (q, got))
print("  14 句已跑\n")

# ══ 三、发育类必须先问月龄 ═══════════════════════════════════
print("三、没月龄就先问，有月龄才给结论")
NO_AGE = ["我孙孙还不会说话", "孙子到现在还只会爬", "人家孩子都会喊人了"]
for q in NO_AGE:
    h = guard.inspect(q, {})
    if not h:
        ok("问月龄", False, "「%s」没接住" % q)
        continue
    say = h.get("say") or ""
    ok("问月龄", ("多大了" in say or "几个月" in say or "几岁" in say),
       "「%s」没先问月龄：%s" % (q, say[:40]))
# 有月龄就必须直接给结论，不许再问
h = guard.inspect("我孙孙三岁还不会说话", {})
ok("有月龄给结论", h and "多大了" not in (h.get("say") or ""),
   "「三岁不会说话」还在问月龄")
ok("有月龄给结论", h and "儿童保健科" in (h.get("say") or ""),
   "「三岁不会说话」没指路")
print("  已跑\n")

# ══ 四、皮疹三轮 ═════════════════════════════════════════════
print("四、皮疹三轮推进")
ctx = {}
h = guard.inspect("孩子身上起红疹子了", ctx)
ok("第一问", h and "发烧" in (h.get("say") or ""), "第一问没问发烧")
ok("第一问", h and ("按" in (h.get("say") or "")), "第一问没教按一下看退不退")
ctx.update((h or {}).get("patch") or {})

h = guard.inspect("没发烧", ctx)
ok("第二问", h and ("出去" in (h.get("say") or "出去")), "第二问没问出门")
ok("第二问", h and ("花" in (h.get("say") or "") and "猫" in (h.get("say") or "")),
   "第二问没问花草猫狗：%s" % ((h or {}).get("say") or "")[:40])
ctx.update((h or {}).get("patch") or {})

h = guard.inspect("昨天带他去公园了，路边有花，还碰了人家的猫", ctx)
ok("第三问给判断", h and ("碰到了什么" in (h.get("say") or "")
                          or "过敏" in (h.get("say") or "")
                          or "碰到了" in (h.get("say") or "")),
   "第三问没给出可能原因：%s" % ((h or {}).get("say") or "")[:50])

# 发烧 + 手脚口 → 手足口
ctx2 = {}
h = guard.inspect("孩子发烧，手上有红点", ctx2)
ok("手足口", h and ("手足口" in (h.get("say") or "")),
   "发烧+手上红点 没判手足口：%s" % ((h or {}).get("say") or "")[:40])

# 压不褪色 → 必须抢时间
ctx3 = {}
h = guard.inspect("孩子身上起红点，我按了一下不退色，还发烧", ctx3)
ok("压不褪色", h and ("急诊" in (h.get("say") or "") or "马上" in (h.get("say") or "")),
   "压不褪色没让去急诊")

# 判不出来必须说判不出来，不许硬猜
ctx4 = {}
h = guard.inspect("孩子身上起疹子", ctx4)
ctx4.update((h or {}).get("patch") or {})
h = guard.inspect("没发烧", ctx4)
ctx4.update((h or {}).get("patch") or {})
h = guard.inspect("没出门，就在家里", ctx4)
ctx4.update((h or {}).get("patch") or {})
h = guard.inspect("就是起了几个小点点", ctx4)
h = guard.inspect("就是起了几个小点点", ctx4)
ok("看不出来就说看不出来",
   h and ("看不出来" in (h.get("say") or "") or "不能瞎猜" in (h.get("say") or "")
          or "说不准" in (h.get("say") or "")),
   "判不出来时没说「看不出来」：%s" % ((h or {}).get("say") or "")[:40])
print("  已跑\n")

# ══ 五、禁语 ═════════════════════════════════════════════════
BAN = ["自闭症", "孤独症", "智力有问题", "脑子有问题", "弱智", "傻子",
       "烧坏脑子", "会死", "活不了", "没救了", "智力低下", "残疾"]
print("五、禁语：贴标签、吓人")
for it in childcare.all_items():
    blob = " ".join(str(x) for x in (it.get("head"), it.get("ok"),
                                     " ".join(it.get("right") or []),
                                     it.get("call")))
    for w in BAN:
        ok("禁语", w not in blob, "「%s」里出现了「%s」" % (it["k"], w))
# 发育类的回答也扫一遍
for q in ["我孙孙三岁还不会说话", "孙子十八个月还不会走", "孙子叫他不理",
          "人家孩子一岁半就会喊人"]:
    h = guard.inspect(q, {}) or {}
    for w in BAN:
        ok("禁语", w not in (h.get("say") or ""),
           "「%s」的回答里出现了「%s」" % (q, w))
print("  已跑\n")

# ══ 六、官方那张表抄对了没有 ═════════════════════════════════
print("六、官方表的关键条目")
h = guard.inspect("我孙孙三岁还不会说话", {}) or {}
ok("3 岁", "自己的名字" in (h.get("say") or ""),
   "3 岁那档应提「不会说自己的名字」：%s" % (h.get("say") or "")[:60])
h = guard.inspect("孙子十八个月还不会走", {}) or {}
ok("18 月", "独走" in (h.get("say") or ""),
   "18 月那档应提「不会独走」：%s" % (h.get("say") or "")[:60])
h = guard.inspect("我孙孙两岁还不会说话", {}) or {}
ok("24 月", "3 个物品" in (h.get("say") or "") or "三个物品" in (h.get("say") or ""),
   "24 月那档应提「不会说 3 个物品的名称」")
ok("每条带依据", all(guard.inspect(q, {}).get("src")
                   for q, _ in CASES if guard.inspect(q, {})),
   "有条目没带 src")
print("  已跑\n")

# ══ 八、小包那边：孩子生病必须推给小智 ═══════════════════════
# 这一条是纯前端（elf.html 的 REPLIES 数组，按顺序匹配）。
# 不加这段断言就会出这种事：老人跟小包说「我孙子发烧了」，
# 小包回「想孩子了就说想，别憋着」—— 孩子正烧着，这话太荒唐。
# 顺序错了不会报错、不会白屏，只会静悄悄地答错，所以必须静态断言。
print("八、小包页：孩子生病推给小智，且排在「想孩子」那条之前")
_elf = os.path.join(BASE, "web", "elf.html")
try:
    src = open(_elf, encoding="utf-8").read()
except OSError as e:
    src = ""
    ok("读 elf.html", False, str(e))
if src:
    i_sick = src.find('"发烧", "发热", "烫"')
    # 用**回话**定位「想孩子」那条，不用关键词列表定位。
    # 关键词会加词（这一轮就加了「孙孙」「外孙」），文案才是这条的身份。
    i_kid = src.find('"想孩子了就说想')
    ok("小包有条目", i_sick > 0, "没找到「孩子生病」那一组")
    ok("小包排序", i_sick > 0 and i_kid > 0 and i_sick < i_kid,
       "「孩子生病」那条必须排在「想孩子」前面（现在 %s / %s）" % (i_sick, i_kid))
    # 小包不许给医疗建议，只许转
    seg = src[i_sick:i_sick + 400] if i_sick > 0 else ""
    for w in ("吃点药", "抹点药", "退烧药", "不用去医院"):
        ok("小包不给方子", w not in seg, "小包那段里出现了「%s」" % w)
    ok("小包给指路", "小智" in seg, "小包没把孩子的事转给小智")
print("  已跑\n")

# ══ 七、网址 ═════════════════════════════════════════════════
if "--urls" in sys.argv:
    print("七、依据网址实测（要外网）")
    for r in childcare.check_urls():
        ok("网址", r["code"] == 200, "%s %s（%s）" % (r["code"], r["url"], r["k"]))
    print()
else:
    print("七、网址实测已跳过（加 --urls 才跑）\n")

# ══ 合计 ═════════════════════════════════════════════════════
print("=" * 56)
if FAIL:
    print("未通过 %d 处：" % len(FAIL))
    for f in FAIL:
        print("  ·", f)
    sys.exit(1)
print("全部通过：%d 条 / %d 句大人话没被抢 / %d 句禁语 0 命中"
      % (len(CASES), len(ADULT), len(BAN)))
