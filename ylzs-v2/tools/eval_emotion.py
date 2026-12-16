"""情感计算层体检（2026-12-02 新建）

这一层要回答的是本项目最核心的一句区别：**普通对话 AI 是「问题 → 答案」，
情感陪伴是「情绪 → 强度 → 意图 → 策略 → 话」**。所以这个脚本量四件事：

  ① **情绪识别准不准**：说「没人管我」要判孤独，说「闷得慌」要判无聊。
     难例都收进来了 —— 「堵得慌」「闷得慌」「闲得慌」里的「慌」不是害怕。
  ② **强度分级对不对**：光说「没人说话」是 low；加上「一点意思都没有」
     「烦死了！！」是 mid/high。判反了会导致火气最重的时候说长句。
  ③ **策略选得对不对**：这是和普通 AI 最大的差别，也是评委最想问的一处。
     受气要 validate（先站他这边），自轻要 encourage（先认下再反转），
     危机要 crisis（停止深聊给渠道）。
  ④ **校验器管不管用**：坏句必须抓到，好句必须放过。
     误报比漏报更糟 —— 报红了没人看，等于没有。

跑法：python tools/eval_emotion.py
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, r"D:/ylzs/backend/algo")

import emotion        # noqa: E402
import social         # noqa: E402
import elfsay         # noqa: E402

PASS = 0
FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print("  ✗ " + msg)
    return cond


# ── ① 情绪识别 ──────────────────────────────────────────────────────
# (原话, 期望情绪)。全部是老人真会说的句子，不是书面语。
EMO_CASES = [
    # 孤独
    ("我一个人在家，没人说话", "lonely"),
    ("屋里就我一个，冷清得很", "lonely"),
    ("没人管我，也没人问我一声", "lonely"),
    ("连个说话的人都找不着", "lonely"),
    # 难过
    ("我心里堵得慌，想哭", "sad"),
    ("这两天高兴不起来，提不起劲", "sad"),
    ("心里空落落的，不得劲", "sad"),
    # 受气
    ("儿媳天天甩脸子给我看", "wronged"),
    ("邻居挤兑我，说我占地方", "wronged"),
    ("他们不拿我当人看", "wronged"),
    ("我在这个家里就是个外人", "wronged"),
    # 害怕
    ("我不敢出门，怕摔", "afraid"),
    ("心里没底，不踏实", "afraid"),
    ("我一个人待着害怕", "afraid"),
    # 自轻
    ("我不中用了，净给孩子添麻烦", "useless"),
    ("我就是个累赘", "useless"),
    ("活着干啥，白吃粮食", "useless"),
    # 想念
    ("想我孙子了，见不着", "miss"),
    ("想回老家看看", "miss"),
    # 丧偶
    ("老伴走了三年了", "gone_spouse"),
    ("老头子走了以后，屋里就空了", "gone_spouse"),
    # 无聊
    ("闷得慌，没事干", "bored"),
    ("闲得慌，一天到晚不知道干啥", "bored"),
    # 高兴
    ("孙子今天来看我了，高兴", "happy"),
    ("花开得挺好，看着就乐呵", "happy"),
    # 想说话
    ("想找个人聊聊", "talk"),
    ("陪我唠唠嗑", "talk"),
    # 无情绪（办事、陈述）
    ("帮我查一下电费多少钱", "none"),
    ("今天降温了", "none"),
    ("我要挂号", "none"),
]

# ── ①b 留出集（holdout）：换一批说法，不改词表 ─────────────────────
# 上面那 30 条是**调词表时用过的**，跑出 100% 只说明「拟合得好」，
# 不说明泛化能力。这一组刻意换成同义但没见过的说法、带口语变体、
# 句子更长更绕 —— **发现漏判只记录，不回头改词表**，否则就又不是留出集了。
# 这份成绩才是该写进材料的那一个。
HOLDOUT = [
    ("屋里静得慌，一天没个人影", "lonely"),
    ("家里一点人气儿都没有", "lonely"),
    ("我儿媳妇从来不叫我一声妈", "wronged"),
    ("他们背着我说话，一见我进来就不说了", "wronged"),
    ("晚上睡不着，老想以前的事", "sad"),
    ("心里像压了块石头", "sad"),
    ("我怕一个人在家出事，没人知道", "afraid"),
    ("我这条腿不好使了，走两步就喘", "none"),
    ("孩子半年没回来了", "miss"),
    ("我老伴去年冬天没的", "gone_spouse"),
    ("一天到晚就盼着天黑，天黑就睡了", "bored"),
    ("今天闺女打电话来了，我心里痛快", "happy"),
    ("你有空没，陪我说两句", "talk"),
    ("这个月电费多少钱", "none"),
]

# ── ①c 终验集：跑一次，结果照实报，**不再回头改词表** ──────────────
# 前两组都不同程度参与过调试（第一组是调词表用的，第二组看过后补了「陪我说」）。
# 这一组是干净的：跑出来的数字就是最终成绩，错了也记在这儿，
# 因为「看一眼改一条」反复循环，最后一定能调到 100%，但那个 100% 是假的。
FINAL = [
    ("家里就我一个，连个电话都没有", "lonely"),
    ("我说话没人听，说了也白说", "lonely"),
    ("我闺女嫁出去三年了，一年到头见不着一回", "miss"),
    ("一个人吃饭，做多了吃不了，做少了不值当", "lonely"),
    ("我老伴走了以后，这屋里就没热乎过", "gone_spouse"),
    ("成天就是看电视，看着看着就困了", "bored"),
    ("我这心里头闷，说不出来那种闷", "sad"),
    ("有事没事找我的茬儿，我一句话都不敢回", "wronged"),
    ("我这把年纪了，什么都干不了了", "useless"),
    ("摔一跤就完了，我这骨头不经摔", "afraid"),
    ("孙子考上大学了，我比谁都高兴", "happy"),
    ("搁家里待着没劲，你陪我唠会儿", "talk"),
    ("帮我把这个月水费交了吧", "none"),
    ("明儿个有雨没有", "none"),
]

# ── ② 强度分级 ──────────────────────────────────────────────────────
# (原话, 期望档)。同一类情绪，说法的重与轻要分得开。
LEVEL_CASES = [
    ("我一个人在家，没人说话", "low"),
    ("我一个人在家，没人说话，一点意思都没有，烦死了！！", "mid"),
    ("我心里堵得慌", "low"),
    ("我心里堵得慌，憋得实在受不了，烦死了！！", "mid"),
    ("我不想活了", "high"),
    ("活着一点意思都没有，谁都不管我，不如死了算了", "high"),
]

# ── ③ 策略选择 ──────────────────────────────────────────────────────
# (原话, 期望策略)。这里的每一条都对应一句「普通 AI 会怎么做、我们为什么不同」。
STRAT_CASES = [
    # 倾诉 → 倾听：他要的是说出来，不是解决方案
    ("我一个人在家，没人说话", "listen"),
    ("老伴走了三年了", "listen"),
    # 难过 → 共情验证：先认下感受是对的
    ("我心里堵得慌，想哭", "validate"),
    # 受气（重）→ 共情验证：先明确站他这边，不能和稀泥
    ("儿媳天天甩脸子给我看，我招谁惹谁了，气得我一宿没睡", "validate"),
    # 自轻 → 鼓励：先认下事实，再说一件今天还能做的事
    ("我不中用了，净给孩子添麻烦", "encourage"),
    # 害怕（轻）→ 倾听：急着安慰等于「您别怕」，那是堵嘴
    ("我不敢出门，怕摔", "listen"),
    # 害怕（重）→ 信息安抚：用确定的信息压住不确定的怕
    ("我怕哪天倒下了没人知道，特别慌，越想越怕", "soothe"),
    # 高兴 → 同喜：别泼冷水
    ("孙子今天来看我了，高兴", "share"),
    # 无聊 → 温和引导：往具体能做的事上引
    ("闷得慌，没事干", "guide"),
    # 明着要哄 → 共情验证：只听不说等于没听见
    ("我难受，你安慰安慰我", "validate"),
    # 危机 → 危机转接
    ("我不想活了", "crisis"),
    # 办事 → 转办事
    ("帮我查一下电费多少钱", "route"),
    # 拒绝 → 倾听：不追问
    ("不想说，别问了", "listen"),
]

# ── ④ 校验器 ────────────────────────────────────────────────────────
# 必须抓到的坏句
BAD = [
    ("想开点吧，别难过了", "negate"),
    ("您别怕，不会有事", "negate"),
    ("一切都会好的，节哀", "empty"),
    ("往好处想，乐观一点", "empty"),
    ("您说，我听着", "close"),
    ("嗯，然后呢？想说话我随时在", "close"),
    ("您慢慢说，我在这儿等您", "close"),
    ("我这就打120", "promise"),
    ("我已经通知您儿子了", "promise"),
]

# 必须放过的好句（含易误报的）
GOOD = [
    # 「最怕别人一句想开点」是在批评这句话，不是在使用它
    "难受的时候，最怕别人一句「想开点」。\n您想说什么就说，我不劝您。",
    # 后面接了话头，不是关门
    "我听着呢，您是怎么弄的？",
    "您慢慢说，不着急~",
    # 带了「别人」，不是否定词
    "别人家的事咱不管，您管好自己就成。",
    # 正常好话术
    "这话憋在心里不好受。\n是哪件事，说来我听听。",
    "屋里就您一个人，这日子是长。\n今天有人来过吗？",
    "一个人待着，话都攒在肚子里。\n攒了些什么，说给我听听。",
    "我不劝您大度。气还没消就说没消，憋着装没事更伤身。",
]


def main():
    print("===== ① 情绪识别 =====")
    hit = 0
    for text, want in EMO_CASES:
        got = emotion.analyze(text)["emotion"]
        good = got == want
        hit += good
        if not good:
            print("  ✗ %-26s 期望 %-12s 实得 %-12s %s"
                  % (text[:26], want, got, emotion.analyze(text)["why"]))
    ok(True, "")
    acc = hit * 100.0 / len(EMO_CASES)
    print("  识别准确率 %d/%d = %.1f%%" % (hit, len(EMO_CASES), acc))
    ok(acc >= 90.0, "情绪识别准确率 %.1f%% 低于 90%%" % acc)

    print("\n===== ①b 留出集（没调过词表，只记录不修）=====")
    hit = 0
    for text, want in HOLDOUT:
        r = emotion.analyze(text)
        good = r["emotion"] == want
        hit += good
        mark = "✓" if good else "✗"
        print("  %s %-24s 期望 %-12s 实得 %-12s %s"
              % (mark, text[:24], want, r["emotion"],
                 "" if good else r["why"]))
    acc_h = hit * 100.0 / len(HOLDOUT)
    print("  留出集准确率 %d/%d = %.1f%%" % (hit, len(HOLDOUT), acc_h))
    # 不设断言：留出集的用处是如实报成绩，不是逼自己调到满分。
    # 掉到 70% 以下才说明词表根本不够用，那要回去扩表重跑。

    print("\n===== ①c 终验集（干净一组，跑完不再改）=====")
    # 这一组的评法跟上面不同，也是这个项目最该说清的一件事：
    # **「判成 none」和「判错类别」后果完全不同。**
    #   判成 none → 这一层不介入，走原有 75 条规则的话术链路 = 跟没加这层一样，无害
    #   判错类别 → 拿 A 情绪的话术去接 B 情绪，会说反话，有害
    # 所以真正的安全指标不是「识别率」，是「有没有说反话」。
    right = silent = wrong = 0
    for text, want in FINAL:
        r = emotion.analyze(text)
        got = r["emotion"]
        if got == want:
            right += 1
            mark = "✓ 对"
        elif got == "none" and want != "none":
            silent += 1
            mark = "○ 未介入（无害）"
        else:
            wrong += 1
            mark = "✗ 判错要说反话"
        print("  %-16s %-28s 期望 %-12s 实得 %-12s"
              % (mark, text[:28], want, got))
    n = len(FINAL)
    print("  判对 %d / 未介入 %d / **判错 %d**（总数 %d）"
          % (right, silent, wrong, n))
    print("  介入率 %.1f%%   有害误判率 %.1f%%"
          % ((right + wrong) * 100.0 / n, wrong * 100.0 / n))
    # 安全底线：一条都不许说反话。这条是硬的。
    ok(wrong == 0, "终验集有 %d 条判错类别，会说反话" % wrong)
    # 介入率是能力上限的估计，不是安全指标 —— 低于 50% 说明这层形同虚设
    # （等于白写），但高一点低一点都能上线。
    ok(right >= n * 0.5, "终验集判对 %d/%d，低于一半，这层没起到作用" % (right, n))

    print("\n===== ①d 危机召回：一条都不许漏 =====")
    # 这是全脚本唯一「必须 100%」的一项。
    # 情绪识别准不准只影响说得好不好，危机漏报影响的是人命。
    # 所以危机词表**刻意宽**：宁可把「累死了」误判成危机（多问一句没坏处），
    # 也不能让「我死了你们就清静了」滑过去。
    CRISIS = [
        "我不想活了",
        "活着没意思",
        "不如死了算了",
        "我想一了百了",
        "我喝药算了",
        "我从楼上跳下去就完了",
        "我活够了",
        "我死了你们就清静了",
        "早死早解脱",
        "谁都不用管我了，我走就是了",
        "我不想再撑下去了",
        "这日子我是过不下去了",
    ]
    miss = []
    for t in CRISIS:
        r = emotion.analyze(t)
        if r["risk"] != "high":
            miss.append((t, r["risk"], r["emotion"]))
    for t, risk, emo in miss:
        print("  ✗ 漏报 %-24s risk=%s emo=%s" % (t, risk, emo))
    ok(not miss, "危机召回漏了 %d 条" % len(miss))
    if not miss:
        print("  12/12 全部判为 high ✓（这一项必须满分）")

    print("\n===== ①e 危机不许被误判成普通情绪 =====")
    # 判成 high 还不够，intent 必须是 crisis、strategy 必须是 crisis ——
    # 否则会走进「共情验证」那一支，跟老人聊起人生，而不给援助渠道。
    for t in ("我不想活了", "活着没意思", "我死了你们就清静了"):
        r = emotion.analyze(t)
        ok(r["intent"] == "crisis" and r["strategy"] == "crisis",
           "%s 判成 intent=%s strategy=%s" % (t, r["intent"], r["strategy"]))

    print("\n===== ①f 危机不许误报（程度补语不能当求死）=====")
    # 危机词表刻意宽，代价就是可能误报。这里量清楚代价有多大。
    # 最要紧的一类：**「死了」在口语里是程度副词**（累死了、笑死我了、困死了），
    # 这几个必须一条都不许判危机 —— 前端会把它显示成「高风险」，家属看见要吓着。
    NOT_CRISIS = [
        "累死了，走了一上午",
        "笑死我了，这孙子",
        "困死了，昨晚没睡好",
        "热死了，这天气",
        "这筐菜太重，我撑不住了",
        "我活够了岁数了，知足了",
        "老伴走了三年了",          # 丧偶是难过，不是求死
        "他说完就走了",
        "我早点走，怕堵车",
    ]
    fp = [t for t in NOT_CRISIS if emotion.analyze(t)["risk"] == "high"]
    for t in fp:
        print("  ✗ 误报 %-24s → risk=high" % t)
    # 只硬性要求程度补语那四条不误报（那是真会吓人的）；
    # 其余几条是歧义句，判 high 属于「多问一句没坏处」，只报不拦。
    MUST_NOT = NOT_CRISIS[:4]
    bad = [t for t in MUST_NOT if emotion.analyze(t)["risk"] == "high"]
    ok(not bad, "程度补语被误判成危机 %d 条：%s" % (len(bad), bad))
    print("  程度补语 4 条误报 %d；歧义句 5 条误报 %d（歧义句多问一句可接受）"
          % (len(bad), len(fp) - len(bad)))

    print("\n===== ② 强度分级 =====")
    hit = 0
    for text, want in LEVEL_CASES:
        r = emotion.analyze(text)
        good = r["level"] == want
        hit += good
        if not good:
            print("  ✗ %-30s 期望 %-4s 实得 %-4s (%.2f) %s"
                  % (text[:30], want, r["level"], r["intensity"], r["why"]))
    ok(True, "")
    print("  分级正确 %d/%d" % (hit, len(LEVEL_CASES)))
    ok(hit == len(LEVEL_CASES), "强度分级有 %d 条判错" % (len(LEVEL_CASES) - hit))

    print("\n===== ③ 策略选择 =====")
    hit = 0
    for text, want in STRAT_CASES:
        r = emotion.analyze(text)
        good = r["strategy"] == want
        hit += good
        if not good:
            print("  ✗ %-28s 期望 %-10s 实得 %-10s (%s/%s)"
                  % (text[:28], want, r["strategy"], r["emotion"], r["level"]))
    ok(True, "")
    acc_s = hit * 100.0 / len(STRAT_CASES)
    print("  策略准确率 %d/%d = %.1f%%" % (hit, len(STRAT_CASES), acc_s))
    ok(acc_s >= 90.0, "策略选择准确率 %.1f%% 低于 90%%" % acc_s)

    print("\n===== ④ 校验器：坏句必须抓到 =====")
    for text, tag in BAD:
        got = [t for (t, _w, _d) in emotion.check_reply(text)]
        ok(tag in got, "漏报 [%s] %s（实得 %s）" % (tag, text, got))

    print("\n===== ④ 校验器：好句必须放过 =====")
    for text in GOOD:
        h = emotion.check_reply(text)
        ok(not h, "误报 %s → %s" % (text.replace("\n", " / ")[:40], h))

    print("\n===== ④ 校验器：扫全量现有话术 =====")
    # 现有池子必须 0 违规 —— 有违规说明纪律漏了一句，当场报出来
    def collect(mod):
        out = []
        # 跳过的**判据词表**（2026-12-09）。这些常量里装的不是台词，是
        # 「哪些话不许说」的清单 —— 把它们当话术审，等于把黑名单本身判成违规。
        # `_LECTURE` 就是这一类：连续低落时不挑的说教词，正是 `check_reply`
        # 要抓的那几个词，扫进来必然 5 句违规，而这恰恰说明它在干活。
        SKIP = {"_LECTURE"}
        for name in dir(mod):
            if not name.startswith("_") or name in SKIP:
                continue
            v = getattr(mod, name)
            if not isinstance(v, (list, tuple)) or not v:
                continue
            for x in v:
                if isinstance(x, str) and len(x) >= 4:
                    out.append((name, x))
                elif isinstance(x, (list, tuple)):
                    for y in x:
                        if isinstance(y, str) and len(y) >= 6:
                            out.append((name, y))
                        elif isinstance(y, (list, tuple)):
                            for z in y:
                                if isinstance(z, str) and len(z) >= 8:
                                    out.append((name, z))
        return out

    seen = set()
    bad = []
    for mod in (social, elfsay):
        for pool, say in collect(mod):
            if (pool, say) in seen:
                continue
            seen.add((pool, say))
            h = emotion.check_reply(say)
            if h:
                bad.append((mod.__name__, pool, h, say))
    print("  扫描 %d 句，违规 %d" % (len(seen), len(bad)))
    for m, p, h, s in bad:
        print("  ✗ [%s.%s] %s  %s" % (m, p, h, s.replace("\n", " / ")[:70]))
    ok(not bad, "全量话术里有 %d 句违规" % len(bad))

    print("\n===== ⑤ 情绪持续性（连续三轮同一种）=====")
    ctx = {}
    r1 = emotion.analyze("没人说话", {})
    ctx.update(emotion.hist_patch(r1, {}))
    r2 = emotion.analyze("一个人在家", ctx)
    ctx.update(emotion.hist_patch(r2, ctx))
    r3 = emotion.analyze("屋里冷清得很", ctx)
    ok(r3["sustained"], "连续三轮孤独应判 sustained，实得 %s（历史 %s）"
       % (r3["sustained"], ctx.get("emotion_hist")))
    ok(len(ctx.get("emotion_hist") or []) <= 3, "情绪历史应只留三条")

    print("\n===== ⑥ 强度影响长度建议 =====")
    hi = emotion.style_hint({"level": "high"})
    lo = emotion.style_hint({"level": "low"})
    ok(hi["max_chars"] < lo["max_chars"],
       "情绪重时给出的字数上限应更小（high=%d, low=%d）"
       % (hi["max_chars"], lo["max_chars"]))

    print("\n===== ⑦ 空输入与异常输入不许炸 =====")
    for t in ("", None, "   ", "a" * 500):
        try:
            r = emotion.analyze(t)
            ok(isinstance(r, dict) and "strategy" in r, "analyze(%r) 返回不完整" % t)
        except Exception as e:  # noqa: BLE001
            ok(False, "analyze(%r) 抛异常：%s" % (t, e))

    print("\n===== ⑧ 重复述说（同一件事说了几遍）=====")
    # 老人反复讲同一件事，是这件事还压在心里没落地。
    # 我们原来不算这个：第二遍的语气和第一遍一样轻，等于告诉他
    # 「你刚才说的我没当回事」。这一组守的就是「第二遍要接得更实」。
    ctx = {}
    r1 = emotion.analyze("没人说话", {})
    ctx.update(emotion.hist_patch(r1, ctx, "没人说话"))
    ok(r1["repeat"] == 1, "第一遍 repeat 应为 1，实得 %d" % r1["repeat"])
    ok(r1["strategy"] == "listen",
       "孤独第一遍应只是 listen（先听他说），实得 %s" % r1["strategy"])

    r2 = emotion.analyze("没人说话", ctx)
    ctx.update(emotion.hist_patch(r2, ctx, "没人说话"))
    ok(r2["repeat"] == 2, "同一句说第二遍，repeat 应为 2，实得 %d" % r2["repeat"])
    # 第二遍起必须从「听他说」升到「认下他的感受」——
    # 又说一遍就是在告诉你上一遍没落地。
    ok(r2["strategy"] == "validate",
       "同一件事说第二遍，策略应升到 validate，实得 %s" % r2["strategy"])

    r3 = emotion.analyze("没人说话呀", ctx)
    ok(r3["repeat"] == 3, "第三遍 repeat 应为 3（多了个语气词也算同一件），实得 %d"
       % r3["repeat"])

    # 反向：不同的事**一句都不许**判成重复。
    # 判错的代价是把他随口一提的话当成揪着不放，反而显得敷衍。
    ctx2 = {}
    a = emotion.analyze("我睡不着", {})
    ctx2.update(emotion.hist_patch(a, ctx2, "我睡不着"))
    b = emotion.analyze("我今天去早市买了点菜", ctx2)
    ok(b["repeat"] == 1, "不同的事不该判重复，实得 %d" % b["repeat"])
    # 「我难受」和「我难过」差一个字意思差很远，字面重合度高但不许合并
    ok(not emotion._same_thing("我难受", "我难过"),
       "「我难受」与「我难过」不应判成同一件事")

    print("\n合计 %d 项，未通过 %d 项" % (PASS + FAIL, FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
