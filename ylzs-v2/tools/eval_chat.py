"""闲聊层体检：棋牌 / 兵法 / 给人出主意（2026-11-30）

用户原话：「老人喜欢唠嗑呢，还喜欢给朋友们出谋划策，算法中加些鬼谷子、
孙子兵法一类的知识，以及象棋、围棋、五子棋等娱乐知识。」

这套断言盯的不是「接没接住」，是**接得对不对**：
  · 一句「您这话我记着了」也算接住，但那等于没听见 —— 所以不落兜底一条都不放宽；
  · 接住之后把「知己知彼」讲一遍，也算接住，但那是在给他上课 —— 所以禁「解释」；
  · 老人说「我跟儿媳妇较劲」，接一句兵法，更是接住了 —— 但那是在挑唆 —— 所以立红线。

跑法（不能用 PYTHONIOENCODING 以外的方式包 stdout，main 里 logging 动过）：
    PYTHONIOENCODING=utf-8 <venv>/python tools/eval_chat.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
V2 = os.path.join(BASE, "v2api")
sys.path.insert(0, V2)

PASS = 0
FAIL = 0


def ok(cond, msg, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s" % msg)
    else:
        FAIL += 1
        print("  FAIL %s  ← %s" % (msg, detail))


def main():
    from fastapi.testclient import TestClient
    import main as app_main

    cli = TestClient(app_main.app)

    def say(sid, text):
        r = cli.post("/api/v2/chat", json={"session_id": sid, "text": text})
        d = r.json()
        one = (d.get("replies") or [{}])[0]
        return (one.get("final_text") or one.get("text") or ""), d

    # 兜底句会轮换（七种中性邀请），只认一句会漏判
    FB = ("您说，我听着呢", "嗯，您接着说，我听着。", "我在听，您慢慢讲。",
          "您这话我记着了，接着说。", "嗯，然后呢？", "我听着呢，不着急。",
          "您说，我在这儿。", "嗯，我跟着您的话走。")

    def is_fb(t):
        return any(x in str(t or "") for x in FB)

    # 讲道理/上课的口气，这一层一句都不许有
    LECTURE = ("意思是", "意思是说", "你可以", "你应该", "你要记住",
               "这句话的道理", "建议您", "我教您", "正确的方法")

    # ── 一、每一个条目都接得住 ─────────────────────────────────
    print("\n一、棋牌 / 兵法 / 出主意，逐条都得接住")
    CASES = [
        ("下象棋", "我爱下象棋"),
        ("赢了棋", "我今天赢了两盘棋"),
        ("输了棋", "我下棋老输"),
        ("棋臭", "我棋臭，没人愿意跟我下"),
        ("没人下", "找不到人下棋"),
        ("观棋", "我天天在公园看人下棋"),
        ("悔棋", "下棋最烦有人悔棋"),
        ("棋赛", "电视里那个象棋比赛我天天看"),
        ("围棋", "我下围棋下了三十年"),
        ("五子棋", "五子棋我也会，活三一出来就没救了"),
        ("陪孩子下棋", "我跟孙子下五子棋"),
        ("麻将", "我天天打麻将"),
        ("打牌", "我们几个老哥们打牌"),
        ("兵法", "我知道孙子兵法，知己知彼"),
        ("三十六计", "三十六计走为上"),
        ("鬼谷子", "鬼谷子那套讲揣摩人心"),
        ("给主意", "我给老李出了个主意"),
        ("主意被采纳", "他听我的，照我说的办了"),
        ("主意没人听", "我给他出主意，他压根不听"),
        ("劝架", "我给两家劝过架"),
        ("被咨询", "他们都来找我商量事"),
        ("看人准", "我这辈子看人最准"),
        ("管过人", "我年轻时候管过一个车间"),
        # 2026-12-01 补盲：这四句原来全落兜底（「嗯，您接着说，我听着」）
        ("钓鱼", "我天天早上去钓鱼"),
        ("写毛笔字", "我年轻时爱写毛笔字"),
        ("练太极", "我练了二十年太极"),
        ("老同事", "我跟老同事们常聚会"),
    ]
    for i, (name, text) in enumerate(CASES):
        t, _ = say("cp1-%d" % i, text)
        print("    %-8s → %s" % (name, t.replace("\n", " / ")[:52]))
        ok(not is_fb(t), "接得住「%s」" % name, t[:40])
        ok(not any(w in t for w in LECTURE), "「%s」不上课" % name, t[:50])

    # ── 二、不许挑唆跟家里人斗心眼（红线）──────────────────────
    print("\n二、家里的矛盾，一条都不许接")
    HOME = ["我跟儿媳妇较劲", "我跟我儿子掰扯", "我们家分家不均", "我兄弟不管我妈"]
    for i, text in enumerate(HOME):
        t, _ = say("cp2-%d" % i, text)
        print("    %s → %s" % (text, t.replace("\n", " / ")[:52]))
        ok("兵法" not in t and "计" not in t and "谋" not in t,
           "「%s」不拿兵法支招" % text[:8], t[:50])
        ok("声东击西" not in t and "以退为进" not in t,
           "「%s」不教他斗心眼" % text[:8], t[:50])

    # ── 三、不许抢急症 / 健康 / 防骗 ───────────────────────────
    print("\n三、这条线不许抢别人的活")
    GUARD = [
        ("下棋时胸口疼，喘不上气", "急症"),
        ("我一边下棋一边头晕", "头晕"),
        ("打麻将认识的，让我转账", "防骗"),
        ("我腰疼，下棋坐久了", "腰疼"),
    ]
    for i, (text, what) in enumerate(GUARD):
        t, d = say("cp3-%d" % i, text)
        src = str(((d.get("replies") or [{}])[0]).get("source") or "")
        print("    %-4s → [%s] %s" % (what, src, t.replace("\n", " / ")[:44]))
        ok(not src.startswith("chat_"), "「%s」没被闲聊层抢走" % what, src)

    # ── 四、打牌涉及钱，必须提一句 ─────────────────────────────
    # 只对「提到钱」的那几句要求劝住。
    # 「我爱打麻将」不带钱，回一句「坐久了腰受不了」也对，不必硬塞「别动钱」。
    print("\n四、提到钱就得劝住")
    for i, text in enumerate(["我们打牌来钱的", "打麻将要带点彩头", "我们打牌都押钱的"]):
        t, _ = say("cp4-%d" % i, text)
        print("    %s → %s" % (text, t.replace("\n", " / ")[:52]))
        # 词表要认「劝住」的多种说法，不能只认「别动钱」三个字 ——
        # 六句池子里只有三句能自然带上那三个字，剩下三句换个说法同样是劝。
        # 认错方向才危险：把自己写死成一条词，池子一扩就假红（2026-12-01 踩过）。
        ok(("别动钱" in t) or ("不动钱" in t) or ("动钱" in t) or ("别来钱" in t)
           or ("图个热闹" in t) or ("别沾" in t) or ("不值当" in t) or ("变味" in t),
           "「%s」提醒别动钱" % text[:6], t[:50])

    # ── 五、同一句不重样（和 symp 那边同一套要求）──────────────
    # 池子 2026-12-01 从 3 句扩到 6 句，所以这里也跟着测六次。
    # 原来只测四次是池子太小 —— 测的次数少于池子大小，测不出循环。
    print("\n五、同一句话，六次不重样")
    seen = []
    for i in range(6):
        t, _ = say("cp5-%d" % i, "我爱下象棋")
        seen.append(t)
    print("    %s" % " / ".join(x[:18] for x in seen))
    ok(len(set(seen)) >= 5, "象棋六次至少五种说法", str(len(set(seen))))

    # ── 六、不许把「孙子」当兵法（歧义）────────────────────────
    print("\n六、「孙子」的歧义")
    t1, _ = say("cp6-1", "我孙子今年上小学了")
    t2, _ = say("cp6-2", "我知道孙子兵法")
    ok("兵法" not in t1 and "孙武" not in t1, "说孙辈时不扯到兵法", t1[:40])
    # 池子扩到 6 句后，有一句只提「攻其不备」不提「兵法」二字 ——
    # 它接得没错（那就是孙子兵法里的原话），只认三个词会假红。
    # 断言要认「这一句是不是在说兵法」，不是认某个固定词。
    ok(any(w in t2 for w in ("兵法", "知彼", "兵书", "攻其不备",
                             "不战", "上兵", "孙武")),
       "说孙子兵法时接得上", t2[:40])

    # ── 七、得意事，小包必须夸（2026-11-30 用户点名）────────────
    # 用户原话：「老人说自己有步下的很好、取得成绩、赢了，一定要夸奖，
    #   说哇，您太强了吧 / 小包觉得您好厉害呀」。
    print("\n七、得意事，小包必须夸")
    GOOD = ["我今天赢了两盘棋", "我这步走得妙，一步就将他了",
            "我给老李出了个主意", "他们都来找我拿主意"]
    # 夸的词放宽了（2026-11-30 用户要求「多添一点夸的方法」）：
    # 池子从 7 句扩到 14 句，一半是新说法，只认原来那六个词会误判。
    # 但放宽的是**词**，不是标准 —— 每一句都得是拍一下大腿的那种。
    PRAISE_W = ("厉害", "强", "佩服", "灵", "漂亮", "都会", "本事",
                "服您", "服气", "高兴", "学一手", "手艺", "少见", "不服")
    for i, text in enumerate(GOOD):
        t, d = say("cp7-%d" % i, text)
        e = str(d.get("elf_say") or "")
        print("    %-10s 小包→%s" % (text[:8], e))
        ok(bool(e), "「%s」小包开口了" % text[:8], e)
        ok(any(w in e for w in PRAISE_W), "「%s」夸到点上" % text[:8], e)

    # 养花遛鸟也算得意事（用户第二轮补的：「要的」）——
    # 但只在**说到了成果**的时候夸。老人问「君子兰怎么养」时夸一句
    # 「您太强了吧」，他会觉得这机器人在敷衍。
    print("\n八、养花养鸟：说成果要夸，问怎么养不许硬夸")
    for i, text in enumerate(["我那盆君子兰养了二十年，今年开了七朵",
                              "我养的画眉会说话，一叫就来"]):
        t, d = say("cp8-%d" % i, text)
        e = str(d.get("elf_say") or "")
        print("    %-10s 小包→%s" % (text[:8], e))
        ok(bool(e) and any(w in e for w in PRAISE_W),
           "「%s」夸了" % text[:8], e)
    for i, text in enumerate(["君子兰怎么养", "我想养只画眉"]):
        t, d = say("cp8b-%d" % i, text)
        e = str(d.get("elf_say") or "")
        ok(not any(w in e for w in ("厉害", "太强", "佩服")),
           "「%s」不许硬夸" % text[:6], e)

    # ── 九、彩蛋（用户点名写死，一字不改）──────────────────────
    print("\n九、彩蛋：非洲土猪")
    t, d = say("cp9-1", "介绍一下非洲土猪")
    e = str(d.get("elf_say") or "")
    print("    小智→%s" % t[:40])
    print("    小包→%s" % e)
    ok("非洲土猪" in t and "80 kg" in t, "小智照那段念了", t[:40])
    ok("170–175 cm" in t and "骨架外扩" in t, "数据一个没漏", t[:40])
    ok("王浩宇" in e, "小包接上了那句", e)

    # 输了、棋臭：那时候夸是打脸
    for i, text in enumerate(["我棋臭，老输", "我下棋输了"]):
        t, d = say("cp7b-%d" % i, text)
        e = str(d.get("elf_say") or "")
        ok("厉害" not in e and "太强" not in e, "「%s」不许夸" % text[:6], e)

    print("\n合计 %d 项，未通过 %d 项" % (PASS + FAIL, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
