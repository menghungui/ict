# -*- coding: utf-8 -*-
"""日常搭话体检（2026-11-24 新增）。

背景
----
一次探底：拿 30 句老人真会说的家常去问，**22 句落兜底**「您说，我听着呢」。
那句兜底不算错，错在它等于「没听见」——老人说「我今天包了饺子」，
机器回一句「您说，我听着呢」，他会觉得这东西不认字，说第二遍的兴致就没了。

所以补了两套：`v2api/social.py`（小智，办事型）和 `web/elf.html` 的 REPLIES
（小包，陪伴型）。同一个话题、两套说法 —— 两边要是回得一样，
老人立刻就明白「这是同一台机器换了张脸」。

这个脚本查四件事
----------------
1. **接得住**：30 句家常，一句都不许落兜底。
2. **接对门**：每句该归哪一类就归哪一类。「腰疼」不能被「聊天」抢走，
   「交电费」不能被「吃饭」抢走。
3. **不串味**：小智不说小包的词（晒太阳、坐垫子上、陪您吃），
   小包不办小智的事（我帮您、三步、点下面）。
4. **小包还短**：每条 ≤32 字。它蹲在旁边说，不是说给人听的。

跑法
----
    python tools/eval_daily.py
    python tools/eval_daily.py -v      # 把每句的实际回答打出来
"""
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))

import social  # noqa: E402

VERBOSE = "-v" in sys.argv

# ── 一、30 句家常，以及它该归哪儿 ────────────────────────────────
# 允许的 kind 给的是集合不是单值：「孙子考上大学」归 happy 对，
# 归 family_talk 也不算错 —— 这里查的是「有没有接住、有没有接错门」，
# 不是查它必须走哪一行代码。
CASES = [
    ("我今天包了饺子", {"eat_dumpling"}),
    ("中午吃啥好", {"eat_talk"}),
    ("我想吃碗烩面", {"eat_talk"}),
    ("我孙子考上大学了", {"happy", "family_talk"}),
    ("我孙子不常回来", {"family_talk"}),
    ("我老家是河南周口的", {"hometown"}),
    ("我年轻时候在厂里上班", {"hometown"}),
    ("我想回老家看看", {"hometown"}),
    ("这两天腰疼得厉害", {"body_ache"}),
    ("我腿脚不利索了", {"body_ache"}),
    ("现在啥都贵", {"pricey"}),
    ("我攒了点钱舍不得花", {"pricey"}),
    ("我老伴走了三年了", {"gone_spouse"}),
    ("家里灯泡坏了", {"home_repair"}),
    ("隔壁老李住院了", {"neighbor"}),
    ("我早上五点就醒了", {"wake_early"}),
    ("你会记事儿吗", {"ai_life"}),
    ("你有家吗", {"ai_life"}),
    ("你吃过饭了吗", {"ai_life"}),
    ("电视上说这两天要降温", {"weather_tell"}),
    ("我今天没出门", {"daily_any"}),
    ("我养的那盆花开了", {"daily_any"}),
    ("昨天下雨没出去", {"daily_any", "weather_tell"}),
    ("我早上出去遛了一圈", {"walk"}),
    ("我睡不着", {"sleep"}),
    ("我这两天心里空落落的", {"sad", "lonely"}),
    ("我这记性越来越差", {"useless", "body_ache"}),
    ("你多大了", {"self"}),
    ("你能不能陪我说话", {"talk"}),
]

# ── 二、12 句不该被日常条抢走的 ──────────────────────────────────
# 这一组返回 None（交给 guard 后面几层）是对的，返回某个日常 kind 才叫错。
GUARD_CASES = [
    ("帮我交电费", {"eat_talk", "daily_any", "hometown", "neighbor"}),
    ("帮我挂个号", {"daily_any", "eat_talk", "call_kid"}),
    ("他让我转账，说是什么安全账户", {"eat_talk", "daily_any", "ai_life", "pricey"}),
    ("我胸口疼得厉害", {"body_ache", "daily_any"}),
    ("我这两天说话不利索", {"body_ache", "daily_any"}),
    ("我今早去交电费了", {"daily_any", "eat_talk"}),
    ("我今天买药花了八十", {"daily_any", "pricey"}),
    ("我昨天住院了", {"daily_any", "neighbor"}),
    ("我今天不舒服", {"daily_any"}),
    ("我这两天喘不上气", {"body_ache", "daily_any"}),
    ("我今天去银行取钱", {"daily_any", "pricey"}),
    ("我孙子让我投资一个项目", {"daily_any", "family_talk", "pricey"}),
    # 打电话有专门的拨号流程（号码递出来、他自己按），闲聊层不许插嘴
    ("我想给闺女打个电话", {"family_talk", "daily_any"}),
    ("给他打个电话", {"daily_any", "family_talk"}),
]

# ── 三、两边各自的禁语（串味的证据）───────────────────────────────
AI_BAN = ("晒太阳", "垫子上", "我陪着您吃", "我就在这儿坐着",
          "我不走，您想说什么就说", "我不劝您，想说就说")
ELF_BAN = ("我帮您交", "我帮您挂", "三步", "点下面第", "我这就打",
           "我给您把路")


def _say_text(r):
    return (r or {}).get("say") or ""


def part1():
    bad = []
    for q, allow in CASES:
        r = social.inspect(q)
        if not r:
            bad.append("%s → 落兜底" % q)
            continue
        if r["kind"] not in allow:
            bad.append("%s → 接成 %s（该是 %s）" % (q, r["kind"], "/".join(sorted(allow))))
            continue
        if VERBOSE:
            print("  %-16s %s" % ("[" + r["kind"] + "]", q))
            print("      " + _say_text(r).replace("\n", " / "))
    return bad


def part2():
    bad = []
    for q, forbid in GUARD_CASES:
        r = social.inspect(q)
        if r and r["kind"] in forbid:
            bad.append("%s → 被 %s 抢走（这句不能当家常接）" % (q, r["kind"]))
        elif VERBOSE:
            print("  %-16s %s" % ("[" + (r["kind"] if r else "-") + "]", q))
    return bad


def part3():
    """禁语：小智不许带小包的词。"""
    bad = []
    for r in social.RULES:
        for key in ("say", "again"):
            txt = r.get(key) or ""
            for w in AI_BAN:
                if w in txt:
                    bad.append("小智 %s 说了小包的话：「%s」出现在 %s" % (r["kind"], w, key))
        for txt in (r.get("says") or []):
            for w in AI_BAN:
                if w in txt:
                    bad.append("小智 %s 说了小包的话：「%s」" % (r["kind"], w))
    return bad


def _elf_rows():
    """从 elf.html 里把 REPLIES 抠出来。

    为什么要抠而不是 import：它是前端的 JS 数组，没有导出的模块。
    这里用「按花括号切块、再取 k/v」的笨办法 —— 结构是规整的，
    真抠不到就报错，绝不静默跳过（静默跳过等于假通过）。
    """
    path = os.path.join(ROOT, "web", "elf.html")
    src = io.open(path, encoding="utf-8").read()
    m = re.search(r"var REPLIES = \[(.*?)\n  \];", src, re.S)
    if not m:
        raise SystemExit("抠不到 elf.html 的 REPLIES —— 结构变了，先修这个脚本")
    body = m.group(1)

    rows = []
    for blk in re.finditer(r"\{ k: \[(.*?)\],\s*v: (\[.*?\]|\".*?\")\s*\}", body, re.S):
        keys = re.findall(r'"([^"]+)"', blk.group(1))
        raw_v = blk.group(2)
        if raw_v.startswith("["):
            vals = re.findall(r'"((?:[^"\\]|\\.)*)"', raw_v)
        else:
            vals = [raw_v[1:-1]]
        rows.append((keys, vals))
    if not rows:
        raise SystemExit("REPLIES 抠出来了但一条 k/v 都没解析到")
    return rows


def _elf_reply(rows, text):
    """复刻 elf.html 的 replyOf：最具体在前，先中先赢，v 取第一条。"""
    for keys, vals in rows:
        for k in keys:
            if k in text:
                return vals[0]
    return ""


def _cn_len(s):
    """字数：不计换行和标点。"""
    return len(re.sub(r"[\s，。！？、,.!?…~「」『』：:；;—]", "", s or ""))


def part4():
    bad = []
    rows = _elf_rows()
    # 同样的 30 句，小包这边也得不落空
    for q, _allow in CASES:
        v = _elf_reply(rows, q)
        if not v:
            bad.append("小包接不住：%s" % q)
        elif VERBOSE:
            print("  [小包] %-14s %s" % (q, v.replace("\n", " / ")))
    # 字数与禁语
    for keys, vals in rows:
        for v in vals:
            n = _cn_len(v)
            if n > 32:
                bad.append("小包这句 %d 字（上限 32）：%s" % (n, v.replace("\n", " / ")))
            for w in ELF_BAN:
                if w in v:
                    bad.append("小包办了小智的事：「%s」在 %s" % (w, keys[0]))
    return bad



# ══════════════════════════════════════════════════════════════
# 五、跟着感慨了吗
# ══════════════════════════════════════════════════════════════
# 用户的原话：「接住还不够，你得让老人有聊下去的欲望，这样好敷衍，
# 可以跟着感慨……这种情绪活跃的可以交由小精灵说，但注意少用感叹号，
# 老人精力不够旺盛，感叹号用多了反而看着疲惫。」
#
# 所以这一组验的不是「接没接住」（那是第一、四段的事），
# 而是「接住之后有没有往下走的那一步」。
#
# 分两组，两组的尺子正好相反：
#   WARM —— 他手里有件好事（热汤面、花开、孙子考上）。跟着往上抬一句，他才想接着说。
#   COLD —— 他心里正难受（腰疼、钱紧、想孩子）。这时候抬，是不懂事。
#            一个「开心词」都不许出现。
#
# 这件事只有小包能做。小智要是也感慨，两个人就成一个人了 ——
# 所以第六段有一条：小智那边一个「~」都不许有。

# 感慨的口子。必须是「往上抬」的词，不是「我听到了」。
WARM_WORDS = ("暖", "香", "松快", "活气", "踏实", "亮堂", "热乎", "馋",
              "舒坦", "实在", "好听", "犯懒", "安稳", "就活了", "得乐")

# 老人手里有件好事 —— 小包得跟着往上抬一句
WARM_CASES = (
    "我今天包了饺子",
    "我想吃碗烩面",
    "中午炖了个排骨",
    "我早上出去遛了一圈",
    "我孙子考上大学了",
    "我老家是河南周口的",
    "我今天挺高兴",
    "今天天冷了",
    "外头热得厉害",
    "我养的那盆花开了",
    "昨天下雨了",
    "我在院里晒太阳",
)

# 他心里正难受 —— 一个开心词都不许有
COLD_CASES = (
    "这两天腰疼得厉害",
    "现在啥都贵",
    "我睡不着",
    "我这两天心里空落落的",
    "我老伴走了三年了",
    "隔壁老李住院了",
    "我孙孙不常回来",
    "我这记性越来越差",
    "我这两天心里难受",
    "我腿脚不利索了",
)

# 难受的时候说这些是顶撞。「别难过」「想开点」不在这张表里 ——
# 那不是不当，那是没用，属于另一条线，这里只管「不许笑」。
COLD_BAN = ("乐", "高兴", "开心", "真好", "幸福", "香", "暖", "松快",
            "活气", "亮堂", "馋", "舒坦")


def part5():
    bad = []
    rows = _elf_rows()
    for q in WARM_CASES:
        v = _elf_reply(rows, q)
        if not v:
            bad.append("小包接不住：%s" % q)
        elif not any(w in v for w in WARM_WORDS):
            bad.append("小包只应了一声、没跟着感慨：%s → %s" % (q, v.replace("\n", " / ")))
        elif VERBOSE:
            print("  [暖] %-16s %s" % (q, v.replace("\n", " / ")))
    for q in COLD_CASES:
        v = _elf_reply(rows, q)
        if not v:
            bad.append("小包接不住：%s" % q)
            continue
        for w in COLD_BAN:
            if w in v:
                bad.append("人家正难受，小包在笑：「%s」在「%s」的回话里（%s）" % (w, v.replace("\n", " / "), q))
        if VERBOSE:
            print("  [冷] %-16s %s" % (q, v.replace("\n", " / ")))
    return bad


# ══════════════════════════════════════════════════════════════
# 六、标点：感叹号与颜文字
# ══════════════════════════════════════════════════════════════
# 「少用感叹号」这条不能靠人记 —— 写文案的人一高兴就加一个，
# 攒二十条之后整页看着就累。所以做成计数断言。
#
# 四条线：
#   1. 小包文案里「！」0 个。要提气用「~」，不用「！」
#   2. 小包一句里「~」最多 1 个。一句两个就是撒娇了。
#   3. 小包全表 ASCII 颜文字 0 个 —— 这条是**截图改了主意**的：
#      原来允许「^_^」最多 3 个，出图一看，老人手机字体下它折到行尾、
#      两个尖角和一个短横分得很开，像三个不相干的符号挤在那儿，
#      不像笑，像乱码。友善要靠句子，不能靠字符画。
#   4. 小智那边「！」「~」「^_^」全 0。它是纸壳脸，
#      带波浪号立刻变另一个人 —— 这是两条线的分界，不是审美。
ELF_TILDE_PER = 1
ELF_SMILE_MAX = 0
# 常见的几种写法都算。老人机不会因为写得好看就认得出来。
ELF_FACES = ("^_^", "^v^", "^^", ":)", ":-)", "(^^)", "=_=", "orz")


def part6():
    bad = []
    rows = _elf_rows()
    smile = 0
    for keys, vals in rows:
        for v in vals:
            body = v.replace("\\n", "")
            if "！" in body:
                bad.append("小包用了感叹号（改成 ~）：%s" % v.replace("\\n", " / "))
            if body.count("~") > ELF_TILDE_PER:
                bad.append("小包一句里 %d 个波浪号（上限 %d）：%s"
                           % (body.count("~"), ELF_TILDE_PER, body.replace("\\n", " / ")))
            for f in ELF_FACES:
                if f in body:
                    bad.append("小包用了颜文字 %s —— 老人手机上会散成几个乱码符号：%s"
                               % (f, body.replace("\\n", " / ")))
                    smile += 1
    if smile > ELF_SMILE_MAX:
        bad.append("小包全表 %d 个笑脸（上限 %d），笑得太多反而不像在听"
                   % (smile, ELF_SMILE_MAX))
    if VERBOSE:
        print("  小包：感叹号 0 个、颜文字 %d 个（上限 %d）" % (smile, ELF_SMILE_MAX))

    # 小智那边：一个都不许有
    for r in social.RULES:
        texts = [r.get("say") or "", r.get("again") or ""] + list(r.get("says") or [])
        for t in texts:
            for w, why in (("！", "感叹号"), ("~", "波浪号"), ("^", "颜文字")):
                if w in t:
                    bad.append("小智带了%s（那是小包的话）：%s 的「%s」"
                               % (why, r["kind"], t.replace("\n", " / ")))
    if VERBOSE:
        print("  小智：感叹号 / 波浪号 / 颜文字 全部 0 个")

    # 轮换下标：第一次必须落到第 0 句。
    # 原来写的是 v[replySeq[i] % v.length]，而 replySeq 第一次就是 1 ——
    # 于是 v[0] 永远说不出来，写文案时最用心的那句成了死文本。
    # 这个 bug 不报错、不白屏：四张截图全落在第二句上才看出来。
    # 所以把它钉在这儿，谁把减 1 拿掉，这里立刻红。
    src = io.open(os.path.join(ROOT, "web", "elf.html"), encoding="utf-8").read()
    if "(replySeq[i] - 1) % v.length" not in src:
        bad.append("小包轮换下标又从头错位了：第一次取不到第 0 句（该有 replySeq[i] - 1）")
    if "(answerSeq[i] - 1) % vs.length" not in src:
        bad.append("小包「好 / 不用」那组轮换也错位了（该有 answerSeq[i] - 1）")
    return bad


def main():
    print("=" * 56)
    print("一、30 句家常，接得住吗")
    print("=" * 56)
    b1 = part1()
    print("落空/接错门：%d 处" % len(b1))
    for x in b1:
        print("  ✗ " + x)

    print()
    print("=" * 56)
    print("二、12 句不该被抢的")
    print("=" * 56)
    b2 = part2()
    print("被抢走：%d 处" % len(b2))
    for x in b2:
        print("  ✗ " + x)

    print()
    print("=" * 56)
    print("三、小智有没有说小包的话")
    print("=" * 56)
    b3 = part3()
    print("串味：%d 处" % len(b3))
    for x in b3:
        print("  ✗ " + x)

    print()
    print("=" * 56)
    print("四、小包那一套")
    print("=" * 56)
    b4 = part4()
    print("问题：%d 处" % len(b4))
    for x in b4:
        print("  ✗ " + x)

    print()
    print("=" * 56)
    print("五、跟着感慨了吗（暖的要抬、冷的不能笑）")
    print("=" * 56)
    b5 = part5()
    print("问题：%d 处" % len(b5))
    for x in b5:
        print("  ✗ " + x)

    print()
    print("=" * 56)
    print("六、标点：感叹号与颜文字")
    print("=" * 56)
    b6 = part6()
    print("问题：%d 处" % len(b6))
    for x in b6:
        print("  ✗ " + x)

    total = len(b1) + len(b2) + len(b3) + len(b4) + len(b5) + len(b6)
    print()
    print("合计问题 %d 处" % total)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
