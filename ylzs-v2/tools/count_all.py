#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""总账：把所有套件跑一遍，各取它自己打印的合计，加出总数。

为什么要有这个脚本（2026-12-07）：
报告里的总数一直是**手工加**的。手加有一个必然的错法 ——
把某一套的子统计当成它的总数（D-23 那次：109 写成 99），
而错数一旦进了报告，后面谁都不会再去核第二遍。

这个脚本只做一件事：跑 → 抓每套自己打印的合计 → 加。
抓不到就报「抓不到」，**绝不猜一个数顶上**（猜出来的数比错数更坏，
因为它看起来是对的）。

口径（和报告一致）：
  · 「项」＝各套自己打印的合计。脚本自己说是多少就是多少，这里不改写。
  · 逐句对照的表格（家常问答那种）不进「项」，它们是「句」，
    与 189 组并列。两种粒度不混加 —— 混起来会得到一个更漂亮、
    但没人能复核的数字。

用法：
    cd D:/ylzs-v2
    python tools/count_all.py
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

ENV = dict(os.environ)
# 覆盖而不是 setdefault：外层 shell 里若已经有 PYTHONPATH（指向别处），
# setdefault 会保留它，于是脚本 import 不到 main.py，一个合计都打不出来 ——
# 表现出来是「这套没打印合计」，实际是它根本没跑起来。
ENV["YLZS_ALGO"] = "D:/ylzs/backend/algo"
ENV["PYTHONPATH"] = os.path.join(ROOT, "tools", "_fakestack")
ENV["PYTHONUTF8"] = "1"

# (名字, 命令, 抓法, 多条匹配时是否求和)
#   抓法写成一个正则组，脚本自己打印几就是几。
SPECS = [
    ("v2",      [PY, "tools/eval_v2.py"],        r"\|\s*\*\*合计\*\*\s*\|\s*\*\*(\d+)\*\*",   False),
    ("social",  [PY, "tools/eval_social.py"],    r"共 (\d+) (?:项|个)",                       True),
    ("symp",    [PY, "tools/eval_symp.py"],      r"合计 (\d+) 项",                            False),
    ("chat",    [PY, "tools/eval_chat.py"],      r"合计 (\d+) 项",                            False),
    ("fraud",   [PY, "tools/eval_fraud.py"],     r"合计 (\d+)/\d+",                           False),
    ("mood",    [PY, "tools/eval_mood.py"],      r"合计 (\d+) 项",                            False),
    ("fact",    [PY, "tools/eval_fact.py"],      r"共 (\d+) (?:条|句)",                       True),
    ("elf",     [PY, "tools/eval_elf.py"],       r"合计 (\d+) 条",                            False),
    ("child",   [PY, "tools/eval_child.py"],     r"全部通过：(\d+) 条",                       False),
    ("ocr",     [PY, "tools/eval_ocr.py"],       r"合计 (\d+) 项",                            False),
    ("emotion", [PY, "tools/eval_emotion.py"],   r"合计 (\d+) 项",                            False),
    ("route",   [PY, "tools/eval_route.py"],     r"合计 (\d+) 项",                            False),
    ("hear",    [PY, "tools/eval_hear.py"],      r"合计 (\d+) 项",                            False),
    ("kin",     [PY, "tools/eval_kin.py"],       r"合计 (\d+) 项",                            False),
    ("stats",   [PY, "tools/eval_stats.py"],     r"共 (\d+) 项",                              False),
    ("talk",    [PY, "tools/eval_talk.py"],      r"合计 (\d+) 项",                            False),
    ("fall",    [PY, "tools/eval_fall.py"],      r"共 (\d+) 项",                              False),
    ("plain",   [PY, "tools/eval_plain.py"],     r"合计 (\d+) 项",                            False),
    # 2026-12-09：用户给的那份《老人日常闲谈示例 + 核心问题》里的原话，
    # 一个字不改当用例，48 项。每项跑三次（话术池轮换是进程级的，只跑一次等于只测一个出口）。
    ("doc",     [PY, "tools/eval_doc.py"],       r"合计 (\d+) 项",                            False),
    ("new",     [PY, "tools/eval_new.py"],       r"合计 (\d+) 项",                            False),
    # 2026-12-09：用户示例第 5 段「连续两轮负向就停止抛新话题、停止说教」。
    # 判的是**整条五轮链**的语气走向，附六项反证（关掉闸门必须报红）。
    ("soft",    [PY, "tools/eval_soft.py"],      r"合计 (\d+) 项",                            False),
    # 2026-12-09：用户《面向老人闲聊的语料&算法优化方案》里的「入门百问」原话，
    # 身份／功能／操作／费用／寒暄／碎碎念／半截话七类 30 句 + 6 项反证。
    ("ask",     [PY, "tools/eval_ask.py"],       r"合计 (\d+) 项",                            False),
    # 2026-12-09 用户拍板的三条：说「慢点」当场改设置、倒装换序副本、
    # 兜底第四层（连着两轮接不上就提一句他刚说过的事）。20 项 + 8 项反证。
    ("flip",    [PY, "tools/eval_flip.py"],      r"合计 (\d+) 项",                            False),
    # 2026-12-09：用户《实测高失误率根因》第一条「猫咪识别成狗」。
    # 我们这边是两个形态：域对但答的不是这件事（想见→跑了）、「它」落空。
    # 9 项（含 3 项反证），每项三遍取严。
    ("entity",  [PY, "tools/eval_entity.py"],    r"合计 (\d+) 项",                            False),
    ("day",     [PY, "tools/eval_day.py"],       r"跨天上下文：(\d+) 项",                      False),
    ("norm",    [PY, "tools/eval_norm.py"],      r"归一化：(\d+) 项",                          False),
    ("promise", [PY, "tools/eval_promise.py"],   r"替换质量：(\d+) 项",                        False),
    ("scope",   [PY, "tools/eval_scope.py"],     r"记忆作用域：(\d+) 项",                      False),
    # 2026-12-10：用户定的发帖审核方式（AI 审核，检测脏话不让过）。
    # 规则层 42 项，含打码／零宽／全角／十类陷阱，外加两条源码断言守住开关，
    # 防止发帖入口把 use_ai 写死。上一轮加了这个套件却忘了挂进 SPECS，
    # 于是它的 42 项没进总数 —— 这次补上。
    ("moderation", [PY, "tools/eval_moderation.py"], r"合计 (\d+) 项",                        False),
    # 2026-12-11：部署前核验。起因是 12-10 那次「已部署但线上仍是 12-09 版本」：
    # deploy.sh 拿到一个完整的旧包会一路绿，版本不变也不报错。
    # 29 项，每条判据都配了能把它判错的反例。
    ("deploychk", [PY, "tools/eval_verify_deploy.py"], r"合计 (\d+) 项",                     False),
    # 2026-12-11：对外文案用词体检。起因是「街坊→社区」只改了功能卡，
    # 其余页面和话术漏了 20 处，散在 8 个文件里，人眼守不住。
    ("words",   [PY, "tools/eval_words.py"],     r"合计 (\d+) 项",                            False),
    ("service", [PY, "tools/eval_service.py"],   r"合计 (\d+) 项",                            False),
    # 2026-12-12：用户真机发帖带图，社区看不见、详情也看不见。
    # 图其实存住了，是两处出口各丢一样东西（详见脚本头部）。
    # 2026-12-13 扩到 62 项：加了「求助入口 / 可标已解决 / 老帖取第一张原图当预览」。
    # 反证见 proof_community.py（5 条）与 proof_help.py（14 条）。
    ("community", [PY, "tools/eval_community.py"], r"合计 (\d+) 项",                          False),
    # 2026-12-11 用户要求「小智小包必须有联网获取信息的能力」。
    # 这一套里最重要的是「不念旧闻」那一组：源站能连上、内容是两年前的，
    # 那种情况下报绿会比报红危险得多。
    ("net",     [PY, "tools/eval_netinfo.py"],   r"合计 (\d+) 项",                            False),
    # 2026-12-12：用户「识别不动方言，必须补上」。语音层补不了（没有河南话模型），
    # 文字层能补：方言副本 → 症状层认得出「脖梗子发僵」「闹肚子」。
    # 34 项 + proof_dialect.py 七条反证（其中一条是「倒装第 5 条不许加回来」）。
    ("dialect", [PY, "tools/eval_dialect.py"],   r"合计 (\d+) 项",                            False),
    # 2026-12-13：用户「这个帖子可以乱删啊，谁的帖子都能删，必须修复」。
    # 29 项：凭据（owner）认人、删帖/标解决/我的帖子三处同口径、老帖谁都删不掉。
    ("owner",   [PY, "tools/eval_owner.py"],     r"合计 (\d+) 项",                            False),
    # 2026-12-14：用户「标题上限字数16字，单篇帖子内容上限1000字，防止恶意刷屏」。
    # 30 项：三个数（标题/帖子/回应）分开、按行判标题、两条存储路径同参数、
    # 前端 maxlength + 发出前再量一道。
    ("length",  [PY, "tools/eval_length.py"],    r"合计 (\d+) 项",                            False),
    # 2026-12-15：用户「评论需要显示评论时间，再加个点赞功能吧」。40 项：
    # 回应带 id/时刻/点赞数、liked 按人算、重复点不涨、老回应补 id、
    # 两条存储路径 + 路由 + 前端都到位。
    ("reply",   [PY, "tools/eval_reply.py"],     r"合计 (\d+) 项",                            False),
    ("ets",     [PY, "deploy/check_ets.py"],     r"合计 (\d+) 项",                            False),
]


def run(cmd):
    """拿 bytes 再自己解码。

    为什么不用 text=True + encoding=（2026-12-07 栽的一次）：
    那条路在这台机器上对某些脚本会解出乱码，中文「合计」变成替换符，
    于是正则一条都抓不到 —— 表现出来就是「这套没打印合计」，
    而它明明打印了。改成显式 decode 之后与终端看到的一致。
    """
    e = dict(ENV)
    if cmd[0] == "node":
        e["NODE_PATH"] = os.path.join(ROOT, "node_modules")
    r = subprocess.run(cmd, cwd=ROOT, env=e,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return (r.stdout or b"").decode("utf-8", "replace"), r.returncode


def main():
    total = 0
    rows = []
    bad = []
    for name, cmd, pat, sumall in SPECS:
        out, rc = run(cmd)
        hits = [int(x) for x in re.findall(pat, out)]
        if not hits:
            rows.append((name, None, "-"))
            # 抓不到时把它的输出尾巴带出来：到底是「没跑起来」还是「正则不对」，
            # 这两种得分开看 —— 猜一个数顶上比报错更坏。
            tail = out.strip().splitlines()[-1] if out.strip() else "（没有任何输出）"
            bad.append(name + "（抓不到合计；它最后一行是：" + tail[:60] + "）")
            continue
        v = sum(hits) if sumall else hits[0]
        # 失败行：脚本自己会打印「失败 N 项」「没通过 N 项」这类字样。
        # 必须把**每一处**都加起来，不能只看第一个 —— 多组输出里第一个往往是
        # 「没通过 0 项」，后面的真失败就被吞了。2026-12-11 实测：
        # eval_social 打成「共 6 项，没通过 0 项」+「共 26 项，没通过 5 项」，
        # 用 search 判出 0，5 项情绪缺陷因此隐身了好几轮。
        ms = re.findall(r"(?:失败|没通过|未通过|问题)\s*[:：]?\s*(\d+)", out)
        fails = sum(int(x) for x in ms) if ms else 0
        rows.append((name, v, str(fails)))
        total += v
        if fails != 0 or rc != 0:
            bad.append("%s：失败 %d（退出码 %d）" % (name, fails, rc))

    if "--with-ui" in sys.argv:
        out, rc = run(["node", "deploy/check_ui.js"])
        # check_ui.js 只打印「合计失败 N 项」，不打印总项数（它是边跑边打 OK 行的）。
        # 所以项数只能数：OK 行 + FAIL 行。这不是猜，是把它的输出真的数一遍。
        n_ok = len(re.findall(r"^  OK  ", out, re.M))
        n_fail = len(re.findall(r"^  FAIL", out, re.M))
        n_ui = n_ok + n_fail
        rows.append(("check_ui", n_ui, str(n_fail)))
        total += n_ui
        if n_fail != 0 or rc != 0:
            bad.append("check_ui：失败 %d（退出码 %d）" % (n_fail, rc))

    # ── 只跑不计的两套（2026-12-08）────────────────────────────────
    # 它们的结果不是「项」而是「轮」：`eval_multi` 是 132 组 × 10 轮 = 1320 轮。
    # 混进上面的合计，总数会虚高一千多，而且没人能复核 —— 这正是报告里
    # 「两种粒度不混加」要防的事。
    # 但也**不能就这么不跑**：脚本不进总账，过两周坏了没人知道（静默失效）。
    # 所以单列一行，只报「失败几组」，不计入合计。
    for name, cmd, pat in (
        ("multi", [PY, "tools/eval_multi.py"], r"合计 \d+ 组会话 / \d+ 轮.*?失败 (\d+) 组"),
        ("multi反证", [PY, "tools/eval_multi.py", "--self-test"],
         r"反证 \d+ 项，(\d+) 项判据失效"),
        # 六段真人对白（2026-12-09，用户给的多轮示例）。同样只跑不计：
        # 它的结果是 37「轮」，不是 37「项」—— 混进合计又会虚高。
        ("drama", [PY, "tools/eval_drama.py"], r"合计 \d+ 轮，有问题 (\d+) 轮"),
        ("drama反证", [PY, "tools/eval_drama.py", "--self-test"],
         r"反证 \d+ 项，(\d+) 项判据失效"),
    ):
        out, rc = run(cmd)
        m = re.search(pat, out, re.S)
        if not m:
            tail = out.strip().splitlines()[-1] if out.strip() else "（没有任何输出）"
            bad.append(name + "（抓不到结果；最后一行是：" + tail[:60] + "）")
            continue
        fails = int(m.group(1))
        rows.append((name, None, str(fails)))
        if fails != 0 or rc != 0:
            bad.append("%s：失败 %d（退出码 %d）" % (name, fails, rc))

    print("%-9s %8s %6s" % ("套件", "项", "失败"))
    print("-" * 26)
    for name, v, f in rows:
        if v is None and (name.startswith("multi") or name.startswith("drama")):
            print("%-9s %8s %6s" % (name, "只跑不计", f))
        else:
            print("%-9s %8s %6s" % (name, "抓不到" if v is None else v, f))
    print("-" * 26)
    print("%-9s %8d" % ("合计", total))
    if bad:
        print("\n有问题：")
        for b in bad:
            print("  · " + b)
        return 1
    print("\n全部套件 0 失败。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
