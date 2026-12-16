# -*- coding: utf-8 -*-
"""陪您办（service.py）验收：一问一答的流程，逐句盯住。

为什么单独一套（2026-12-11）：用户把流程重讲了一遍 ——
「老人说要做的事 → 小智问真实意图 → 确认要不要帮 → 问用什么软件 →
有就按软件给步骤，没有就推荐 → 小包帮着理思路 → 看不懂时**小智主动**问开不开小窗」
并明确说「三格全不要，具体软件一换就直接全没用了」。

所以这套断言的判据不是「回复通顺」，而是四件事：
  ① 顺序对不对（先问意图，再问软件，问到软件之前不许给步骤）
  ② 换软件是不是真换了入口（支付宝 vs 微信，第 1 步不一样）
  ③ 看不懂时是否**主动**提议开小窗，老人答应才开（pip=ask → pip=yes）
  ④ 不能编（陌生软件、缴费价格、热门榜单，一律说实话）

还有一条**安全**判据，最重要：会话进行中说「我胸口疼」，
必须让路给症状层，不能被状态机当成「没装软件」吞掉。

跑法：python tools/eval_service.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import service  # noqa: E402


def say_of(r):
    return (r or {}).get("say") or ""


def talk(turns):
    """跑一串对话，返回每一轮 (老人说的, 结果 dict, 状态 dict)。"""
    ctx = {}
    out = []
    for t in turns:
        r, st = service.turn(t, ctx)
        if st is not None:
            ctx = dict(ctx)
            if st.get("stage") == "done":
                ctx.pop("svc", None)
            else:
                ctx["svc"] = st
        out.append((t, r or {}, st or {}))
    return out


def main():
    rows = []

    def ok(name, cond, why=""):
        rows.append((name, bool(cond), why))

    # ── 一、顺序：先问哪一件，不许一上来给步骤 ──────────────────
    seq = talk(["我要办事"])
    r0 = seq[0][1]
    ok("「我要办事」先问办哪一件", "哪一件" in say_of(r0), say_of(r0)[:40])
    ok("问哪一件时不带任何步骤",
       not re.search(r"第[一二三四五]步|户号|目的地", say_of(r0)), say_of(r0)[:60])
    ok("不带三格业务（交水电费/挂号/叫车三选一那套）",
       not (set(["交水电费"]) & set(r0.get("options") or [])), str(r0.get("options")))

    seq = talk(["我要办事", "交电费"])
    ok("说了哪一件以后问「要不要陪着办」",
       "陪着您" in say_of(seq[1][1]), say_of(seq[1][1])[:50])
    ok("这一步还没给软件、也没给步骤",
       "户号" not in say_of(seq[1][1]), say_of(seq[1][1])[:60])

    seq = talk(["我要办事", "交电费", "要"])
    ok("答应了才问软件",
       "有没有能办" in say_of(seq[2][1]) and "软件" in say_of(seq[2][1]),
       say_of(seq[2][1])[:40])
    ok("问软件时小包跟着帮他想在意什么",
       ("在意" in (seq[2][1].get("elf_say") or "")
        or "图它页面简单" in (seq[2][1].get("elf_say") or "")),
       seq[2][1].get("elf_say") or "")

    # ── 二、换软件要真换入口 ────────────────────────────────────
    a = talk(["我要办事", "交电费", "要", "支付宝"])
    b = talk(["我要办事", "交电费", "要", "微信"])
    ok("说支付宝，第一步指到「生活缴费」",
       "生活缴费" in say_of(a[3][1]), say_of(a[3][1])[:60])
    ok("说微信，第一步指到「服务」里",
       "服务" in say_of(b[3][1]), say_of(b[3][1])[:60])
    ok("两种软件的第一步不是同一句（换了软件就换入口）",
       say_of(a[3][1]) != say_of(b[3][1]))

    car = talk(["我要打车", "要", "高德地图"])
    ok("打车说高德，第一步指到「打车」",
       "打车" in say_of(car[2][1]), say_of(car[2][1])[:60])
    ok("打车第 1 步不再出现交费的词",
       "生活缴费" not in say_of(car[2][1]), say_of(car[2][1])[:60])

    # ── 三、看不懂 → 主动问开小窗；答应才开 ─────────────────────
    st = talk(["我要办事", "交电费", "要", "支付宝", "好了"])
    ok("说「好了」走到第 2 步", "第二步" in say_of(st[4][1]), say_of(st[4][1])[:40])

    st = talk(["我要办事", "交电费", "要", "支付宝", "好了", "我不会弄"])
    ask = st[5][1]
    ok("老人说不会，小智主动问要不要开小窗（不是等他提）",
       "小窗" in say_of(ask), say_of(ask)[:60])
    ok("这一轮带 pip=ask（端侧据此知道在问，不自己猜词）",
       ask.get("pip") == "ask", str(ask.get("pip")))

    st = talk(["我要办事", "交电费", "要", "支付宝", "好了", "我不会弄", "要"])
    yes = st[6][1]
    ok("老人答应了，这一轮带 pip=yes（端侧据此真开窗）",
       yes.get("pip") == "yes", str(yes.get("pip")))
    ok("答应了不说「已经开好了」（窗成不成由端侧回话）",
       "已经开" not in say_of(yes) and "开好了" not in say_of(yes), say_of(yes)[:50])

    st = talk(["我要办事", "交电费", "要", "支付宝", "好了", "我不会弄", "不用"])
    no = st[6][1]
    ok("老人不要小窗，就不开（pip 不是 yes）", no.get("pip") != "yes", str(no.get("pip")))
    ok("不要小窗，也把当前这一步再说一遍（不让他自己回想）",
       "第二步" in say_of(no) or "进去以后" in say_of(no) or "电费" in say_of(no),
       say_of(no)[:50])

    # 小窗里的话要短：老人眼睛正盯着别的 App
    st = talk(["我要办事", "交电费", "要", "支付宝", "不会弄", "要", "好了"])
    win = say_of(st[6][1])
    ok("小窗里推进不再报「第几步」（那儿没地方摆进度）",
       "第三步" not in win and len(win) <= 80, win[:60])

    # ── 四、没有软件 → 推荐，且不说「最热门」 ────────────────────
    st = talk(["我要打车", "要", "没有"])
    rec = say_of(st[2][1])
    ok("没装软件就给推荐", "几个常见" in rec, rec[:40])
    ok("推荐里明说「不是排行榜」（我们没有榜单，不能装成有）",
       "不是排行榜" in rec, rec[:60])
    ok("推荐以后问在意什么，让老人自己排",
       "在意" in rec, rec[:60])
    ok("推荐这一轮小包也说话，帮他把选择拆开",
       bool(st[2][1].get("elf_say")), st[2][1].get("elf_say") or "")

    # 缴费说「便宜」：必须说实话
    st = talk(["我要办事", "交电费", "要", "没有", "哪个便宜"])
    cheap = say_of(st[4][1])
    ok("交费问便宜，说清「换软件也一样价」（不能编某家便宜）",
       "一个价" in cheap, cheap[:60])
    ok("说便宜时不许出现「更便宜」「省几块」这类承诺",
       "更便宜" not in cheap and "省几块" not in cheap, cheap[:50])

    # ── 五、不编：陌生软件 ──────────────────────────────────────
    st = talk(["我要打车", "要", "美团"])
    unk = say_of(st[2][1])
    ok("陌生软件不硬指路（不编「美团首页点打车」）",
       "美团首页" not in unk and "点打车" not in unk, unk[:60])
    ok("陌生软件承认没走过，并请老人念屏上的字",
       "没在它里头走过" in unk or "没走过" in unk, unk[:60])
    ok("但大方向仍给（不能只说不会）",
       "打车" in unk, unk[:60])

    # ── 六、安全：会话进行中，身体的事必须让路 ──────────────────
    st = talk(["我要办事", "挂号看病", "要", "我胸口疼"])
    hurt = st[3][1]
    ok("办事问到一半说「我胸口疼」，办事会话不许吞它",
       not hurt or "胸口" not in say_of(hurt), say_of(hurt)[:50])
    ok("这一句不许被办事接管（kind 不是 service）",
       (hurt or {}).get("kind") != "service", str((hurt or {}).get("kind")))

    # 反证用的那几句：求助词必须单独也能命中。
    # 只靠一个宽词（「不会」）撑着，删了它还有「不会弄」兜着，断言照样绿 ——
    # 那就是「写了不等于会响」（MEMORY 第 9 条）。
    for _w in ("我不会", "我弄不来", "点哪儿啊", "我找不到"):
        _r, _s = service.turn(_w, {"svc": {"stage": "guide", "task": "pay_elec",
                                           "app": "支付宝", "i": 1, "t": 9e18,
                                           "steps": service._steps("pay_elec", "支付宝")}})
        ok("「%s」也算不会，要问开小窗" % _w,
           bool(_r) and _r.get("pip") == "ask", str((_r or {}).get("pip")))

    for bad in ("我头疼", "我肚子疼", "我喘不上气", "我晕得厉害"):
        r, _s = service.turn(bad, {"svc": {"stage": "app", "task": "car",
                                           "t": 9e18}})
        ok("「%s」也让路" % bad, r is None)

    # ── 七、退出与过期 ──────────────────────────────────────────
    st = talk(["我要办事", "交电费", "算了不办了"])
    ok("说「算了」就退出", "先不办" in say_of(st[2][1]), say_of(st[2][1])[:40])
    ok("退出后不把小包的情绪句挂上去（他刚说算了，别替他难受）",
       not st[2][1].get("elf_say"), st[2][1].get("elf_say") or "")

    old = {"svc": {"stage": "confirm", "task": "car", "t": 1.0}}
    r, _s = service.turn("要", old)
    ok("半小时没动过的会话自动作废（不能拿上午的进度接下午的话）", r is None)

    # ── 八、红线：不代劳 ────────────────────────────────────────
    allsay = []
    for turns in (["我要办事", "交电费", "要", "支付宝", "好了", "我不会弄", "要", "好了"],
                  ["我要打车", "要", "没有", "越简单越好", "好了"],
                  ["我要办事", "挂号看病", "要", "微信", "好了"]):
        for _t, r, _s in talk(turns):
            if say_of(r):
                allsay.append(say_of(r))
    joined = "\n".join(allsay)
    ok("全程不说「我帮您点」「我帮您付」（只陪不代）",
       "帮您点" not in joined and "帮您付" not in joined, joined[:60])
    ok("全程不出现「已经帮您办好」这类假完成",
       "已经帮您办" not in joined, joined[:60])
    _pl = service.plan("pay_elec", "支付宝")
    _pw = [x for x in _pl["steps"] if x.get("secret")]
    ok("密码那一步被标出来（前端据此闭嘴）", len(_pw) == 1, str(len(_pw)))
    ok("密码那一步的说明里不写「念」这个动作",
       bool(_pw) and "念" not in (_pw[0].get("s") or ""), str(_pw[:1])[:60])

    # ── 九、plan 接口给页面用 ───────────────────────────────────
    p1 = service.plan("pay_elec", "支付宝")
    p2 = service.plan("pay_elec", "微信")
    ok("plan 接口按软件给不同入口",
       p1["steps"][0]["s"] != p2["steps"][0]["s"],
       p1["steps"][0]["s"][:30])
    ok("plan 接口带密码标记（前端据此闭嘴）",
       any(x.get("secret") for x in p1["steps"]), str([x.get("secret") for x in p1["steps"]]))
    ok("plan 接口认不出的事要明说认不出",
       service.plan("不存在的事")["ok"] is False)

    # ── 十、公交（2026-12-11 用户说「公交可以加呀」之后补的一组）────
    # 一句话概括这一组要证明的事：**把老人指到能查班次的那个软件上**，
    # 而不是假装我们替他查了实时车况。老人不知道去哪儿下载，所以
    # 「推软件 + 官网 + 商店里搜什么名字」这三样必须是真话。
    bus = talk(["我要坐公交"])
    ok("「我要坐公交」进办事会话，先问要不要陪",
       "陪着您" in say_of(bus[0][1]), say_of(bus[0][1])[:40])

    bus = talk(["我要坐公交", "要"])
    q = say_of(bus[1][1])
    ok("问公交软件时点名专看公交的那个（车来了）", "车来了" in q, q[:60])
    ok("问公交软件时不许串成交费/挂号",
       "生活缴费" not in q and "挂号" not in q, q[:60])

    bus = talk(["我要坐公交", "要", "没有"])
    rec = say_of(bus[2][1])
    ok("没装软件时给出官网地址（只念表里核实过的两个以上）",
       "www.amap.com" in rec and "www.chelaile.net.cn" in rec, rec[:90])
    ok("推软件时说清「您自己点安装」（不代装，红线 2）",
       "安装" in rec and "您自己" in rec, rec[-60:])
    ok("不许出现「我帮您装」「我给您装好了」",
       "帮您装" not in rec and "给您装" not in rec, rec[-60:])
    ok("公交这一轮小包也说话，帮他挑（不要钱这一点要说）",
       "不要钱" in (bus[2][1].get("elf_say") or ""), bus[2][1].get("elf_say") or "")

    # 「装好了」这一句必须接得住：推荐那一段末尾就是让他自己去装，
    # 他装完回来的下一句十有八九是这句。接不住就掉兜底（MEMORY 第 23 条）。
    bus = talk(["我要坐公交", "要", "没有", "装好了"])
    done = say_of(bus[3][1])
    ok("装完回来说「装好了」能接住，直接给第一步",
       "第一步" in done, done[:60])
    ok("接住以后给的是公交入口，不是交费入口",
       "公交" in done and "生活缴费" not in done, done[:60])

    bus = talk(["我要坐公交", "要", "车来了"])
    b1 = say_of(bus[2][1])
    ok("说车来了，第一步指到「搜索框」（它打开就是一页线路）",
       "搜索框" in b1, b1[:60])
    ok("公交用高德和用车来了，第一步不是同一句",
       say_of(talk(["我要坐公交", "要", "高德地图"])[2][1]) != b1)

    bp = service.plan("bus", "高德地图")
    ok("公交步骤 5 步", len(bp["steps"]) == 5, str(len(bp["steps"])))
    ok("公交步骤里有「首末班」（赶末班车最要紧的那一行）",
       any("首末班" in (x.get("say") or "") for x in bp["steps"]))
    ok("公交步骤让老人自己看实时到站（不假装我们替他查了车况）",
       any("还有几站" in (x.get("say") or "") for x in bp["steps"]))

    # 只凭名词不开会话（MEMORY 第 38 条）：这是感慨，不是要办
    for q2 in ("公交又涨价了", "我坐公交去医院看病"):
        r2, _s2 = service.turn(q2, {})
        ok("「%s」只是说事，不许开会话" % q2, r2 is None, str(r2)[:40])

    # ── 汇总 ────────────────────────────────────────────────────
    bad = [x for x in rows if not x[1]]
    for x in bad:
        print("  ✗", x[0], "→", x[2])
    print("合计 %d 项" % len(rows))
    print("失败 %d 项" % len(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
