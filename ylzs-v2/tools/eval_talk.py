#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""可聊性断言（2026-12-05 晚）

管的是「像不像个人在陪你说话」，不是「答得对不对」。前者以前一条断言都没有：
分域、兜底、问诊各自都有测试，但「连着问两句」「一句语气垫都没有」
「上一轮的病隔了三个话题还挂在身上」这三件事，没有任何脚本会喊。

六组：
  ① 行为配方 —— 兜底每个域两陈述一提问，且上一句问过就不再问；
  ② 语气垫 —— 兜底要开口先出声，且不连着用同一个垫字；
  ③ 串话 —— 换了话题就不许再被拉回问诊（本轮真抓到的缺陷）；
  ④ 词表 —— 「半个月」「有一阵」这类口语说法必须认，「睡不着」不许判情绪；
  ⑤ 人格卡 —— 小包的口头禅与禁语闸真的落在输出上，不是写在注释里；
  ⑥ 总账 —— 39 句真话跑完整链路，家常问句占比与最长连问。

用法：
    YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH=D:/ylzs-v2/tools/_fakestack \
        PYTHONUTF8=1 python tools/eval_talk.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "v2api"))

import guard      # noqa: E402
import main       # noqa: E402
import social     # noqa: E402
import elfsay     # noqa: E402
import symp       # noqa: E402
import symp_ext   # noqa: E402

N = [0]
BAD = []


def ok(cond, name, detail=""):
    N[0] += 1
    if cond:
        print("  OK   %s" % name)
    else:
        print("  FAIL %s%s" % (name, ("：" + str(detail)) if detail else ""))
        BAD.append(name)


def ends_q(s):
    return str(s or "").strip().rstrip().endswith(("？", "?"))


def chat(sid, text):
    q = main.ChatIn()
    q.session_id = sid
    q.text = text
    r = main.chat(q)
    rep = (r.get("replies") or [{}])[0]
    return (rep.get("final_text") or rep.get("text") or "").strip(), rep, r


def last_line(s):
    ls = [x for x in str(s).split("\n") if x.strip()]
    return ls[-1] if ls else ""


# ══════════════════════════════════════════════════════════════
# ① 行为配方
# ══════════════════════════════════════════════════════════════
print("=" * 78)
print("① 行为配方：兜底要「先表态、再问一句」，不连问")
for dom, pool in guard._FALL_BY_TOPIC.items():
    n_stmt = sum(1 for x in pool if not ends_q(x))
    n_ask = sum(1 for x in pool if ends_q(x))
    ok(n_stmt >= 2 and n_ask <= 1,
       "「%s」池两陈述一提问（实 %d 述 / %d 问）" % (dom, n_stmt, n_ask))

fall = [x for x in guard._FALL_INVITE]
ok(sum(1 for x in fall if not ends_q(x)) >= 3,
   "通用池至少有 3 句陈述可用（上一句问过时只从这几句里挑）",
   "实 %d 句" % sum(1 for x in fall if not ends_q(x)))

# 上一句是问句 → 这一句必须是陈述。**每个域要多挑几次**：
# 池子是轮换的，只挑第一下永远落到第一句（第一句恰好是陈述），
# 那样的断言改坏了也不会红 —— 反证时真踩过这一脚。
prev_q = "遛了多久？"
for dom, pool in guard._FALL_BY_TOPIC.items():
    keys = next((k for d, k in guard._FALL_KEYS if d == dom), ())
    kw = keys[0] if keys else ""
    outs = [guard._pick_fall(kw, prev_q) for _ in range(len(pool) + 2)]
    bad = [x for x in outs if ends_q(x)]
    ok(not bad, "「%s」连着挑 %d 次，一句问句都不出" % (dom, len(pool) + 2),
       "；".join(bad))
inv = [guard._pick_fall("今天天气不错啊", prev_q) for _ in range(len(guard._FALL_INVITE) + 2)]
ok(not [x for x in inv if ends_q(x)], "通用池也全是陈述（上一句问过时）",
   "；".join([x for x in inv if ends_q(x)]))

# 规则变体也要守同一条：上一句问过，就只在**陈述变体**里挑（social._pick 的契约）。
# 这一条直接调 _pick，不走全链路 —— 全链路里轮换位置会漂，测不稳。
_rule = {"says": ["屋里静。", "您说呢？"]}
o1 = [social._pick(_rule, {"last_ask": "遛了多久？", "turn_index": i}, "t")
      for i in range(4)]
ok(all(not ends_q(x) for x in o1), "_pick：上一句问过 → 只挑陈述变体", "；".join(o1))
o2 = [social._pick(_rule, {"last_ask": "屋里静。", "turn_index": i}, "t")
      for i in range(4)]
ok(any(ends_q(x) for x in o2), "_pick：上一句是陈述 → 问句变体照旧可用", "；".join(o2))

# 「答上一问」的收尾：上一句问过，就把最后那句问话摘掉
_tq = {"last_ask": "遛了多久？"}
_ts = {"last_ask": "出去一趟好。"}
ok(not ends_q(social._trim_ask("这话听着心里沉。\n这一趟下来，身子松快不松快？", _tq)),
   "_trim_ask：上一句问过 → 摘掉最后那句问话")
ok(social._trim_ask("这话听着心里沉。\n这一趟下来，身子松快不松快？", _ts)
   == "这话听着心里沉。\n这一趟下来，身子松快不松快？",
   "_trim_ask：上一句是陈述 → 一个字不动")
ok(social._trim_ask("就这两天吧？", _tq) == "就这两天吧？",
   "_trim_ask：整句都是问话时留着（不换成一声「嗯」了事）")

# 端到端再验一次：真的走 soft_fallback，而不是只看挑句函数
def _fake_fall():
    return {"replies": [{"kind": "chat", "priority": 10,
                         "final_text": "您说，我听着呢。", "text": "您说，我听着呢。"}]}

for _ in range(3):
    r = _fake_fall()
    guard.soft_fallback(r, "今天天气不错啊", prev_q)
    say = r["replies"][0]["final_text"]
    ok(not ends_q(say), "soft_fallback 实跑：上一句问过，收尾不是问号（%s）" % say[:12], say)

# 上一句是陈述 → 问句照旧可用（不能一刀切成只剩陈述）
# 反过来也要验：上一句是陈述时，问句不许被一刀切掉 ——
# 全变成陈述就成了播报，同样不像聊天。
picked2 = []
for t in ("我闺女有半个月没来了", "现在这菜价涨得没边了", "我现在什么也干不了",
          "楼下那家小卖部关门了", "这几天新闻里老说那个事"):
    picked2 += [guard._pick_fall(t, "老了这事儿，谁也躲不过。") for _ in range(3)]
ok(any(ends_q(x) for x in picked2),
   "上一句是陈述时，问句仍然出得来（没被一刀切成只剩陈述）")

# ══════════════════════════════════════════════════════════════
# ② 语气垫
# ══════════════════════════════════════════════════════════════
print()
print("② 语气垫：兜底开口先出一声")
# 端到端：真的走 soft_fallback，看最终那句有没有垫
PADWORD = ("哎", "哟", "唉", "嗯", "哦")
e2e = []
for _ in range(4):
    r = _fake_fall()
    guard.soft_fallback(r, "今天天气不错啊", "")
    e2e.append(r["replies"][0]["final_text"])
ok(all(any(p.startswith(x) for x in PADWORD) for p in e2e),
   "兜底四句都带语气垫（走的是 soft_fallback 本体）", "；".join(e2e))
same = [guard._pad_of("屋里更静。", "哎，上一句") for _ in range(4)]
ok(all(not x.startswith("哎") for x in same),
   "上一句用过「哎」，这一句不再用「哎」（不「哎、哎」连着）", "；".join(same))
ok(guard._pad_of("哎，本来就带垫的话。", "") == "哎，本来就带垫的话。",
   "已经带垫的句子不重复垫")
short = guard._pad_of("嗯，您慢慢说，我不催。", "")
ok(short.startswith("嗯"), "以「嗯」开头的句子不被再垫一层")

# ══════════════════════════════════════════════════════════════
# ③ 串话：换话题不许被拉回问诊（本轮真抓到的）
# ══════════════════════════════════════════════════════════════
print()
print("③ 串话：换了话题，问诊就不许再挂在身上")

# 3-1 说身体 → 两个别的话题 → 再问完全无关的事
seq = ["我胃口不好，吃不下", "今天天气不错啊", "夜里翻来覆去睡不着"]
for t in seq:
    chat("talk-a", t)
say, rep, _ = chat("talk-a", "你说我该不该去跳广场舞")
ok("没胃口" not in say and "胃口" not in say,
   "三个话题之后不许再问「没胃口多久了」", say[:40])

# 3-2 说身体 → 说睡不着：睡不着是另一件事，不是「没胃口」的答案
chat("talk-b", "我胃口不好，吃不下")
say, rep, _ = chat("talk-b", "夜里翻来覆去睡不着")
ok("胃口" not in say, "「睡不着」不该被当成「没胃口」的回答", say[:40])
ok(str(rep.get("source") or "").startswith(("guard_sleep", "social", "chat")),
   "「睡不着」交给睡眠那条路", rep.get("source"))

# 3-2b 这里原来写过一条「家常插一句，问诊时间戳不许往前推」的断言 ——
# 反证时发现它改坏了也全绿（那条路径根本没被走到），说明它测的不是它说的东西。
# 按规矩删掉：**反证不会红的断言比没有更坏**，它让人以为这块有覆盖。
# 真正的覆盖在 3-2：那一轮问诊必须收手。

# 3-3 问诊还得照常走：答话必须认，不能被这条修坏
chat("talk-c", "我肚子疼")
say, _, _ = chat("talk-c", "就这两天")
ok("肚脐" not in say and "哪儿" not in say,
   "答了「就这两天」，不再问一遍「多久了」", say[:40])
say, rep, _ = chat("talk-c", "肚脐周围")
ok("想吐" in say or "拉肚子" in say or "发热" in say,
   "接着问下一项（伴随症状），问诊没有被我修断", say[:44])

# 3-4 隔一轮补一句，仍然接得回去
chat("talk-d", "我肚子疼")
chat("talk-d", "今天天气不错啊")
say, rep, _ = chat("talk-d", "就肚脐周围")
ok(str(rep.get("source") or "").startswith("symp"),
   "隔一轮补一句「就肚脐周围」，问诊接得回去", rep.get("source"))

# ══════════════════════════════════════════════════════════════
# ④ 词表：口语说法必须认
# ══════════════════════════════════════════════════════════════
print()
print("④ 词表：老人嘴里的说法")
# 只判「非空」不够：「半个月」同时也在词表里，正则坏了照样非空。
# 这里判**抠出来的到底是哪四个字** —— 分诊后面要用这个值说「拖了这么些天」。
for t, want in [("半个月了", "半个月"), ("半个多月", "半个多月"),
                ("有一阵了", "多"), ("好些日子了", "多"), ("三四天了", "三四天")]:
    got = symp._long_of(t)
    ok(got == want, "时长认得出「%s」→ %s" % (t, want), "抠到 %r" % got)

ok("parox" != symp._PROFILES["腹痛"]["extract"]("有一阵了").get("when"),
   "「有一阵了」不再被判成「一阵阵疼」")
ok("mood" not in (symp_ext.PROFILES["胃口不好"]["extract"]("夜里翻来覆去睡不着")
                  .get("with") or []),
   "「睡不着」不算情绪低落（原来会引出「跟家里人说一声」）")
ok("mood" in (symp_ext.PROFILES["胃口不好"]["extract"]("吃不下，也不想活")
              .get("with") or []),
   "真说了「不想活」，仍然算情绪低落（收窄不等于关掉）")

# ══════════════════════════════════════════════════════════════
# ⑤ 人格卡
# ══════════════════════════════════════════════════════════════
print()
print("⑤ 人格卡：口头禅与禁语闸要落在输出上")

src = open(os.path.join(HERE, "..", "v2api", "elfsay.py"), encoding="utf-8").read()
ok('PERSONA["tic"]' in src, "口头禅在代码里被读（不是只写在注释）")
ok('PERSONA["not_say"]' in src, "禁语表在出口被读")
leak = [w for w in elfsay.PERSONA["not_say"] if elfsay._persona_ok("您说，" + w)]
ok(not leak, "十条禁语逐条过出口，全部拦掉", "漏过：" + "、".join(leak))
ok(elfsay._persona_ok("别难过，慢慢来") == "", "「别难过」被出口拦掉")
ok(elfsay._persona_ok("这段我记着呢") != "", "正常句子照旧放行")

daily = ["今天太阳挺好", "早上起来泡了杯茶", "楼下的树发芽了", "看了会儿电视",
         "下午睡了一觉", "把窗户擦了擦", "听了一出戏", "今天天气不错啊",
         "中午吃的面条", "我养的这盆花开了", "刚把药盒摆好了", "窗外有鸟叫"]
tic = 0
for i, t in enumerate(daily):
    _, _, r = chat("elf-%d" % (i % 3), t)
    e = str(r.get("elf_say") or "")
    if any(e.startswith(x) for x in elfsay.PERSONA["tic"]):
        tic += 1
ok(1 <= tic <= 6, "12 轮日常里口头禅出现 1~6 次（实 %d）" % tic)

# 小包日常池里不许有「您接着说」「后来呢」这类把话头推回去的句子
_pool_all = "".join(elfsay._DAILY)
ok("您接着说" not in _pool_all, "小包日常池没有「您接着说」（关门话）")
ok("后来呢" not in _pool_all, "小包日常池没有「后来呢」（听着像催）")

# 口头禅不许垫在把话头推回去的句子上（「您说您的」前面垫一句就成了结巴）
bad_tic = [t for t in daily if False]
ok(elfsay._with_tic("您说您的，我不催~", 3, "") == "您说您的，我不催~",
   "「您说您的」这类句子不垫口头禅")
ok(elfsay._with_tic("听得出来，您挺在意的", 3, "") == "听得出来，您挺在意的",
   "以「听得出来」开头的句子不垫口头禅（会变成两个我）")

# ══════════════════════════════════════════════════════════════
# ⑥ 总账
# ══════════════════════════════════════════════════════════════
print()
print("⑥ 总账：39 句真话跑完整链路")
from probe_domain import CASES  # noqa: E402

# 轮换游标是进程内的：前面几组断言已经把它推走了，不归零这一组每次数都不一样。
# 评测要的是「同一份代码两次跑出同一个数」，所以先把游标复位。
social._ROT[0] = 0
guard._FALL_ROT[0] = 0
guard._FALL_TOPIC_ROT.clear()
elfsay._ROT[0] = 0

rows = []
for i, (dom, t) in enumerate(CASES):
    say, rep, _ = chat("talk-single-%02d" % i, t)
    rows.append((say, str(rep.get("source") or ""), rep))


def is_med(src):
    return src.startswith(("symp", "hospital", "guard_emergency", "guard_bp"))


home = [(s, src) for s, src, _ in rows if not is_med(src)]
q_home = sum(1 for s, _ in home if ends_q(s))
pct = 100.0 * q_home / len(home)
ok(pct <= 35, "家常问句占比 ≤35%%（实 %.0f%%；改前 51%%）" % pct)
ok(sum(1 for s, src, _ in rows if len(s) > 40 and not is_med(src)) <= 8,
   "40 字以上的家常回复不超过 8 条（实 %d）"
   % sum(1 for s, src, _r in rows if len(s) > 40 and not is_med(src)))

seq2 = []
for dom, t in CASES:
    say, rep, _ = chat("talk-seq", t)
    seq2.append((say, str(rep.get("source") or "")))
run = mx = 0
for s, src in seq2:
    if is_med(src):
        run = 0
        continue
    run = run + 1 if ends_q(s) else 0
    mx = max(mx, run)
ok(mx <= 2, "家常最长连问 ≤2（实 %d；改前 4）" % mx)

print()
print("=" * 78)
print("合计 %d 项，未通过 %d 项" % (N[0], len(BAD)))
if BAD:
    print("未通过：")
    for x in BAD:
        print("  -", x)
sys.exit(1 if BAD else 0)
