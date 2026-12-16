#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""兜底分域的断言（2026-12-05 晚）

测什么
------
老人说了一句我们没预料到的话，最后那一句兜底**必须跟他说的那件事有关**。

为什么单开一个脚本
------------------
`eval_social.py` 测的是「哪条规则接住了」，测的是命中率；
这里测的是「谁都没接住时，那句话是不是还在说人话」——两件事，两种判据。
混在一起，兜底这层的缺陷会被 259 条命中用例的绿色盖住。

判据为什么盯结构不盯文案
------------------------
不写「这句必须等于『那家开了不少年了吧？』」——改一个字就红，红几次人就麻木了。
改成「这句必须出自它那一类的句池」，池子改了断言自动跟着走，
而「接错了域」照样会红，因为它出不了别的池子。

用法：
    python tools/eval_fall.py
"""

import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import guard  # noqa: E402

ROWS = []


def ok(cond, what, detail=""):
    ROWS.append({"ok": bool(cond), "what": what, "detail": detail})


PLAIN = "您说，我听着呢"


def res_of(kind="chat", priority=10, say=PLAIN):
    return {"replies": [{"kind": kind, "priority": priority,
                         "text": say, "final_text": say}]}


def pick(text):
    """走一遍真实入口，返回它换上的那一句。"""
    r = res_of()
    guard.soft_fallback(r, text)
    return str(r["replies"][0]["final_text"] or "")


# ── 一、每一句兜底必须落在它那一类里 ────────────────────────────────
# 左边是老人原话（取自 39 句实测语料里真正落兜底的那 17 句），
# 右边是它该进的那一类。判据：换上来的句子必须出自这一类的池子。
DOMAIN_CASES = [
    ("我闺女有半个月没来了", "kin"),
    ("他们过年才回来一趟", "kin"),
    ("孩子说要接我去城里，我不想去", "kin"),
    ("我给他们打电话，他们总说忙", "kin"),
    ("她走了以后，这屋里就没声了", "spouse"),
    ("我做梦还梦见她", "spouse"),
    ("我们那时候吃窝头，哪像现在", "past"),
    ("以前这条街上全是平房", "past"),
    ("现在这菜价涨得没边了", "price"),
    ("楼下那家小卖部关门了", "street"),
    ("听说咱们这儿要修地铁了", "street"),
    ("这几天新闻里老说那个事", "news"),
    ("我现在什么也干不了", "useless"),
    ("我这把年纪了，还有啥用", "useless"),
    ("你说这人老了是不是都这样", "age"),
    # 「该不该」这一族单独一类：他是在请人拿主意，不是报步数
    ("你说我该不该去跳广场舞", "advice"),
    ("要不要给孩子打个电话", "advice"),
]

def _inpool(s, pool):
    """这句是不是池子里的某一句（容忍前面多垫的那一声）。

    池子本身有几句就是以「嗯，」开头的，剥垫字会把它们剥坏 ——
    所以两种都认：原句在池里，或者剥掉垫字之后在池里。
    """
    return str(s) in pool or _nopad(s) in pool


def _nopad(s):
    """去掉兜底句前面那声「哎／哟／唉／嗯」。

    2026-12-05 晚加了语气垫，这一组断言判的是「进的是哪个池」，
    不该因为前面多了一个字就判错 —— 垫字不属于池子内容。
    """
    t = str(s or "")
    for p in ("哎，", "哟，", "唉，", "嗯，"):
        if t.startswith(p):
            return t[len(p):]
    return t


for text, dom in DOMAIN_CASES:
    pool = guard._FALL_BY_TOPIC[dom]
    got = pick(text)
    ok(_inpool(got, pool), "「%s」→ 进「%s」那一类" % (text[:12], dom),
       "实际拿到「%s」，不在那句池里" % got)

# ── 二、认不出来就回通用池，不许硬套一个错域 ──────────────────────
# 硬套比通用更假：他说明天去看病，你接一句「那时候您是怎么过来的」。
GENERAL_CASES = ["嗯", "那个", "啊这", "我跟你说个事儿", "你说呢"]
for text in GENERAL_CASES:
    got = pick(text)
    ok(_inpool(got, guard._FALL_INVITE), "「%s」认不出域 → 回通用池" % text,
       "实际「%s」" % got)

# ── 三、同一类连着问，不许连出同一句 ────────────────────────────
# 老人连着说三句「孩子」的事，听到三遍一样的话，比兜底本身更伤人。
seen = [pick("我闺女有半个月没来了") for _ in range(3)]
ok(len(set(seen)) == 3, "同一类连问三次 → 三句都不一样", str(seen))

# ── 四、所有句子自己得站得住 ────────────────────────────────────
ALL = []
for dom, pool in guard._FALL_BY_TOPIC.items():
    ok(len(pool) >= 3, "「%s」至少三句（连着问不至于重）" % dom, "实际 %d 句" % len(pool))
    ALL.extend([(dom, s) for s in pool])
ALL.extend([("general", s) for s in guard._FALL_INVITE])

# 一屏放得下：32 字是老的规矩，超了在最大字号档要滚屏
long_ones = [s for _, s in ALL if len(s) > 32]
ok(not long_ones, "每一句都不超过 32 字", "超了：" + "；".join(long_ones))

# 红线五条里有三条直接管着这里：
#   不许否定（「不会的」「想开点」是堵嘴）、不许劝、不许许诺记住。
BAD_WORDS = ("想开点", "别难过", "不要紧", "没事的", "不会的", "我记下了",
             "我记住了", "我给您办", "我这就打", "已经通知")
bad = [(d, s) for d, s in ALL if any(w in s for w in BAD_WORDS)]
ok(not bad, "没有劝人／否定／假承诺的说法",
   "；".join("%s：%s" % (d, s) for d, s in bad))

# 不许出现病名药名剂量：这一层的职责是陪他说话，不是看病（红线五）
# 「片」原来单用，结果把「谁家搬了您都知道」判成药片 —— 判据过宽会误报，
# 误报几次人就学会无视它了。改成只认带「药」的说法。
MED = ("高血压", "糖尿病", "吃药", "剂量", "毫克", "药片", "一片药",
       "诊断", "心梗", "中风")
med = [(d, s) for d, s in ALL if any(w in s for w in MED)]
ok(not med, "兜底句里不提病名、药名、剂量",
   "；".join("%s：%s" % (d, s) for d, s in med))

# 分域只回答「这是哪一类事」，不回答「他这件事的细节」。
# 第一版栽在这儿：「我闺女有半个月没来了」配了「半个月没见，心里惦记着吧？」——
# 老人下一句就会问「我没说半个月啊」。他没说过的时长、地点，一律不许替他补。
FACT_WORDS = ("半个月", "这几年", "那些年", "三年", "上个月", "去年",
              "昨天", "今天", "早上", "厂里", "单位", "老家", "当兵", "上班")
made_up = [(d, s) for d, s in ALL if any(w in s for w in FACT_WORDS)]
ok(not made_up, "句子里没有替他编出来的时长／地点",
   "；".join("%s：%s" % (d, s) for d, s in made_up))

# 跨池不许有重复句：同一句挂两个域，改文案时只改一处，另一处就成了孤儿
flat = [s for _, s in ALL]
dup = [s for s in set(flat) if flat.count(s) > 1]
ok(not dup, "两张池子之间没有重复句", "；".join(dup))

# ── 五、这一层只许管兜底，别的路子一步都不许踩 ──────────────────
# 急症、防骗、轻生、健康都有自己的 kind/priority，进不来才是对的。
for kind, pri in (("health", 90), ("security", 80), ("chat", 60), ("crisis", 100)):
    r = res_of(kind=kind, priority=pri, say=PLAIN)
    changed = guard.soft_fallback(r, "我现在什么也干不了")
    ok(changed is False and r["replies"][0]["final_text"] == PLAIN,
       "kind=%s／priority=%s 不进兜底这条路" % (kind, pri),
       "实际被改成了「%s」" % r["replies"][0]["final_text"])

# 话术不是那句「您说，我听着呢」也不许动（那是别的层已经写好的一句）
r = res_of(say="先别急，咱们慢慢来。")
ok(guard.soft_fallback(r, "我闺女有半个月没来了") is False,
   "别层已经写好的一句不许覆盖")

# ── 六、三处调用都得把原话传进来（漏一处，分域就静默失效）────────
# 这条是给以后的自己钉的：soft_fallback 的第二参是可选，
# 漏传不报错、只是永远走通用池 —— 分域做了等于没做，而断言全绿。
for fn, why in (
    ("v2api/main.py", "主接口"),
    ("v2api/guard.py", "guard 内部那条早退分支"),
    ("tools/_chain.py", "本地链路对照"),
):
    src = io.open(os.path.join(ROOT, fn), encoding="utf-8").read()
    # 2026-12-05 晚：兜底多了第三个参数（上一轮那句），这里不能写死两参的形式，
    # 但「原话必须传进来」这一条不许松 —— 少传了，兜底就只剩通用池。
    ok(re.search(r"soft_fallback\(res, text[,)]", src) is not None,
       "%s 把原话传进兜底（%s）" % (fn, why))
    ok(re.search(r"soft_fallback\(res, text, [^)]+\)", src) is not None,
       "%s 把上一轮那句也传进兜底（不传就不知道刚问过）" % fn)

# 不传也能跑（向后兼容）：有些老测试只造 res、不给原话
r = res_of()
try:
    guard.soft_fallback(r)
    # 现在兜底句前会垫一声「哎／哟」，所以判「结尾落在通用池某一句上」，
    # 不再判整句相等 —— 判整句相等会让这条断言在加语气垫那天莫名变红。
    ok(any(r["replies"][0]["final_text"].endswith(x) for x in guard._FALL_INVITE),
       "不传原话 → 回通用池，不抛异常")
except Exception as e:  # noqa: BLE001
    ok(False, "不传原话 → 回通用池，不抛异常", str(e))

# ── 输出 ────────────────────────────────────────────────────────
badrows = [x for x in ROWS if not x["ok"]]
for x in ROWS:
    print(("  OK  " if x["ok"] else "  FAIL") + "  " + x["what"]
          + (("  ← " + x["detail"]) if (x["detail"] and not x["ok"]) else ""))
print("\n共 %d 项，没通过 %d 项" % (len(ROWS), len(badrows)))
sys.exit(0 if not badrows else 1)
