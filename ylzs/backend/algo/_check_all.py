# -*- coding: utf-8 -*-
"""联调一键验收：接后端前跑一遍，全过才能接。

用法：
    python backend/algo/_check_all.py

与单元测试的分工：单元测试盯单模块细节，这里只盯算法层对外的可见行为——
字段名对不对、话术能不能播、多轮接不接得上、白名单有没有兜住。
"""

import io
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from antifraud import antifraud
from arbitrator import arbitrate
from feed import build_feed
from orchestrator import handle_turn as _handle_turn, SERVICE_WHITELIST, daily_report
from style import style_reply, style_post
from timeparse import parse_time
from triage import triage
from vitals import extract_vitals
from datetime import datetime, timezone, timedelta

PASSED = 0
FAILED = []


def handle_turn(utterance, context=None):
    """验收一律走纯规则改写。

    这里的检查项针对的是判断与编排，跟模型改写无关；要是让它去调模型，
    每跑一次要多打十几次网络请求，还会把失败原因混进验收结果。
    模型本身通不通，由「MaaS 真调通了」那一项单独验。
    """
    return _handle_turn(utterance, context, use_llm=False)


def check(name, condition, detail=""):
    global PASSED
    if condition:
        PASSED += 1
        print(f"  [OK]   {name}")
    else:
        FAILED.append(name)
        print(f"  [FAIL] {name}  {detail}")


def main():
    now = datetime(2026, 11, 8, 15, 0, tzinfo=timezone(timedelta(hours=8)))
    print("\n== 一、五个模块单独可调用 ==")

    r = parse_time("每天早上八点", now)
    check("parse_time 每日八点 → repeat=daily", r["repeat"] == "daily", r)
    check("parse_time 置信度可播报", r["confidence"] >= 0.8, r)

    r = triage("没事没事，就是有点胸闷喘不上气")
    check("triage 胸闷喘不上气 → urgent", r["level"] == "urgent", r)
    check("triage 指向 120", r["escalate_to"] == "120", r)

    r = extract_vitals("一百三八十六")
    check("vitals 中文数字 → 138/86", r["values"] == {"systolic": 138, "diastolic": 86}, r)
    check("vitals 给出 level", r["level"] in ("normal", "attention", "danger"), r)

    r = style_reply("**建议**您监测血压", use_llm=False)
    check("style 去掉 Markdown 星号", "*" not in r["speak_text"], r)
    check("style 产出 final_text 与 speak_text", bool(r["final_text"]) and bool(r["speak_text"]), r)

    r = antifraud("我中奖了让我交手续费")
    check("antifraud 手续费 → 阻断", r["should_block"] is True, r)
    check("antifraud 高危置信度高", r["confidence"] >= 0.9, r)

    print("\n== 二、话术能不能直接播 ==")

    r = style_reply("收缩压160，属2级高血压。建议尽快就医。", use_llm=False)
    check("屏幕保留阿拉伯数字", "160" in r["final_text"], r)
    check("播报至少不含星号", "*" not in r["speak_text"], r)

    out = handle_turn("每天早上八点提醒我吃降压药", {"now": now.isoformat()})
    text = out["replies"][0]["final_text"]
    check("提醒话术说「八点」不说「08」", "八点" in text and "08" not in text, text)
    check("提醒话术带事项", "降压药" in text, text)

    out = handle_turn("我今天量了血压，一百六，一百")
    rep = out["replies"][0]
    check("血压屏幕说 160", "160" in rep["final_text"], rep["final_text"])
    check("血压播报说一百六十", "一百六十" in rep["speak_text"], rep["speak_text"])
    check("血压话术不带术语", "收缩压" not in rep["final_text"], rep["final_text"])

    print("\n== 三、回复字段符合契约 ==")

    for utterance in ("我头晕", "帮我交电费", "有人让我转账", "我血糖三点二", "今天天气不错"):
        out = handle_turn(utterance)
        ok = all(rep.get("final_text") and rep.get("speak_text") for rep in out["replies"])
        check(f"「{utterance}」每条回复都有 final_text/speak_text", ok)
        check(f"「{utterance}」replies 非空", len(out["replies"]) >= 1)
        check(f"「{utterance}」说话人只有 main/elf",
              all(rep["speaker"] in ("main", "elf") for rep in out["replies"]))
        check(f"「{utterance}」返回 next_context", isinstance(out.get("next_context"), dict))

    print("\n== 四、硬规则没被绕过 ==")

    out = handle_turn("刚有个说是公安局的，让我把钱转到安全账户")
    check("防骗先说", out["blocked"] is True and out["risk_level"] == "high", out["risk_level"])
    check("防骗给下一步动作", bool(out["replies"][0]["options"]), out["replies"][0])
    check("防骗只留主 AI", all(r["speaker"] == "main" for r in out["replies"]))

    # 阻断后老人回一句「好」，高危状态不能被洗掉
    ctx = out["next_context"]
    out2 = handle_turn("好", ctx)
    check("阻断后再说「好」仍保持 high", out2["risk_level"] == "high" and out2["blocked"])

    out3 = handle_turn("已经挂掉了", ctx)
    check("老人说已脱身才降级", out3["risk_level"] == "low" and not out3["blocked"])

    out = handle_turn("帮我买菜")
    check("白名单外不生成 open_url",
          not [a for a in out["actions"] if a["tool"] == "open_url"])

    out = handle_turn("")
    check("空输入不崩且给兜底", len(out["replies"]) >= 1)

    print("\n== 五、多轮能接上 ==")

    ctx = handle_turn("我头晕")["next_context"]
    check("第一轮追问留住症状", ctx.get("pending_symptom") == "头晕", ctx)

    out = handle_turn("转圈的", ctx)
    check("第二轮接住上一轮症状", out["debug"]["triage"]["symptom"] == "头晕")
    check("追问换成伴随症状", "恶心" in out["replies"][0]["final_text"], out["replies"][0])

    ctx2 = handle_turn("我头晕")["next_context"]
    out = handle_turn("转圈的，从早上开始的", ctx2)
    check("补上持续时间后升级", out["debug"]["triage"]["level"] == "remind",
          out["debug"]["triage"]["level"])
    check("升级后通知家属", bool([a for a in out["actions"] if a["tool"] == "notify_family"]))

    print("\n== 六、双角色仲裁 ==")

    res = arbitrate(
        [
            {"speaker": "main", "text": "药吃了没有？", "kind": "health", "priority": 80, "options": []},
            {"speaker": "elf", "text": "咱们一起记着呀。", "kind": "comfort", "priority": 30, "options": []},
        ],
        {"risk_level": "none", "is_transactional": False},
    )
    check("主 AI 在前", res["replies"][0]["speaker"] == "main", res["replies"])
    check("最多两条", len(res["replies"]) <= 2, res["replies"])

    res = arbitrate(
        [
            {"speaker": "main", "text": "这事不对劲。", "kind": "security", "priority": 100, "options": []},
            {"speaker": "elf", "text": "别怕呀。", "kind": "comfort", "priority": 30, "options": []},
        ],
        {"risk_level": "high", "is_transactional": True},
    )
    check("高危时小精灵闭嘴", all(r["speaker"] == "main" for r in res["replies"]), res["replies"])
    check("被压制要留原因", bool(res["suppressed"]), res["suppressed"])

    print("\n== 七、办事页与新增能力 ==")

    import os as _os
    from onboarding import onboard
    from elf_daily import build_daily_report
    from orchestrator import daily_report

    root = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")
    seen = set()
    for key, service in SERVICE_WHITELIST.items():
        if service["url"] in seen:
            continue
        seen.add(service["url"])
        path = _os.path.join(root, service["url"].lstrip("/").replace("/", _os.sep))
        check(f"静态页存在：{service['title']}", _os.path.isfile(path), path)

    out = handle_turn("家里没电了")
    ok = [a for a in out["actions"] if a["tool"] == "open_url" and "electricity" in a["params"]["url"]]
    check("口语「家里没电了」能认出来", bool(ok), out["actions"])

    out = handle_turn("今天天气不错")
    check("闲聊不乱跳页面", not [a for a in out["actions"] if a["tool"] == "open_url"])

    ctx = {"onboarding": {"step": "greet", "done": False}}
    r1 = handle_turn("你好", ctx)
    check("首启第一步问称呼", "怎么称呼" in r1["replies"][0]["final_text"], r1["replies"][0])
    r2 = handle_turn("我叫张桂兰", r1["next_context"])
    check("首启记住称呼", r2["next_context"]["profile"].get("name") == "张桂兰",
          r2["next_context"]["profile"])
    r3 = handle_turn("有高血压", r2["next_context"])
    check("首启记住慢病", r3["next_context"]["profile"].get("chronic") == ["高血压"],
          r3["next_context"]["profile"])

    report = build_daily_report([{"type": "symptom", "symptom": "头晕"}])
    check("日报能生成", "头晕" in report["text"], report["text"])
    check("日报不带术语", "收缩压" not in report["text"], report["text"])

    ctx2 = handle_turn("我头晕")["next_context"]
    check("当天记录已攒下", bool(ctx2.get("today_records")))
    check("日报能从上下文生成", bool(daily_report(ctx2)["text"]))

    # ---------- 社区信息流 ----------
    viewer = {"city": "郑州市", "district": "金水区", "community": "幸福里"}
    now = datetime.now(timezone.utc)

    def mk_post(pid, kind="chat", hours=1, replies=0, community="幸福里",
                city="郑州市", district="金水区"):
        return {
            "id": pid, "nickname": f"用户{pid}", "text": "一句话", "kind": kind,
            "replies": replies,
            "region": {"city": city, "district": district, "community": community},
            "created_at": (now - timedelta(hours=hours)).isoformat(),
        }

    feed = build_feed([mk_post(1), mk_post(2, community="别的院")], viewer, "community",
                      now=now, min_items=0)
    check("本小区档只出本小区", [p["id"] for p in feed["posts"]] == [1], feed["posts"])

    feed = build_feed([mk_post(1)], viewer, "nation", now=now)
    check("全国档带地域标签", bool(feed["posts"][0]["region_label"]),
          feed["posts"][0])

    feed = build_feed([mk_post(1, kind="help", hours=6, replies=0),
                       mk_post(2, kind="chat", hours=1)], viewer, "community",
                      now=now, min_items=0)
    check("没回应的求助排最前", feed["posts"][0]["id"] == 1, feed["posts"])

    feed = build_feed([mk_post(i, community="别的院") for i in range(6)], viewer,
                      "community", now=now)
    check("本小区空时自动补全市", feed["fallback"] and feed["effective_level"] == "city")
    check("补量有说明文案", "全市" in feed["notice"], feed["notice"])

    feed = build_feed([], viewer, "community", now=now)
    check("完全没有内容不崩", feed["posts"] == [] and feed["notice"] == "")

    post_text = style_post("嗯，那个，我今天去公园了，然后然后碰见老王")
    check("发帖去掉口水词", "那个" not in post_text["text"] and "碰见老王" in post_text["text"])
    check("发帖保留正常叠字", "看看" in style_post("看看今天天气")["text"])

    # ---- 轻生念头必须被接住（压过防骗和健康判断）----
    crisis = handle_turn("我不想活了")
    check("轻生表述不走兜底话术",
          "您说，我听着呢" not in crisis["replies"][0]["final_text"],
          crisis["replies"][0]["final_text"])
    check("轻生表述给求助热线", "12356" in crisis["replies"][0]["final_text"])
    crisis_actions = [a for a in crisis["actions"] if a.get("tool") == "notify_family"]
    check("轻生表述直接通知家人（不弹确认）",
          len(crisis_actions) == 1 and crisis_actions[0]["need_confirm"] is False,
          crisis["actions"])
    check("日常抱怨不当成轻生",
          "12356" not in handle_turn("这电视真没意思")["replies"][0]["final_text"])

    # ---- 防骗问询的追问要有出口 ----
    fraud = handle_turn("我儿子让我转钱")
    check("防骗中风险追问能问出去",
          "？" in fraud["replies"][0]["final_text"],
          fraud["replies"][0]["final_text"])

    # ---- 优先级：危险读数不能被症状追问挤掉 ----
    # 老人说「血压 160/100，头有点晕」，最该让他听见的是那个数字。
    # 原来 elif 链把 triage 追问排在 vitals danger 前面，数字被整段吞掉。
    urgent = handle_turn("我血压160/100，头有点晕")
    check("危险读数优先于症状追问",
          "160" in urgent["replies"][0]["final_text"],
          urgent["replies"][0]["final_text"])
    check("危险读数同时通知家人",
          any(a.get("tool") == "notify_family" for a in urgent["actions"]),
          urgent["actions"])
    check("危险读数播报用中文读法",
          "一百六十" in urgent["replies"][0]["speak_text"])

    # attention 级（高压 150）不抢话，先问清症状属于哪一类。
    mild = handle_turn("高压150，有点头晕")
    check("轻度偏高不打断症状追问",
          "？" in mild["replies"][0]["final_text"],
          mild["replies"][0]["final_text"])

    # ---- raw_span：给前端高亮、给后端说确认话术 ----
    span = parse_time("后天下午三点半提醒我吃药", datetime(2026, 11, 10, 10, 0))
    check("时间解析回填原话片段",
          span.get("raw_span") == "后天下午三点半", span.get("raw_span"))

    # ---- 空输入不能说「百分之百确定没风险」 ----
    check("空输入不报满置信度", antifraud("")["confidence"] < 0.5)

    # ---- 播报断句：「一百六时」连读听不清 ----
    check("播报把孤立「时」补成「的时候」",
          style_reply("高压一百六时要注意", use_llm=False)["speak_text"]
          == "高压一百六的时候要注意。")

    from maas import self_check

    status = self_check()
    check("MaaS 有密钥", status["有密钥"] is True, "去 backend/.env 填 MAAS_API_KEY")
    if status["原始地址"] == "(空)":
        print("  [待填] MAAS_ENDPOINT 还没填，现在只能走规则模式，填了才会真调模型")
    else:
        check("MaaS 地址已补成 chat/completions",
              status["实际请求地址"].endswith("/chat/completions"),
              status["实际请求地址"])
        check("MaaS 真调通了", bool(status["调用结果"]), status["错误提示"])

    print("\n" + "=" * 46)
    total = PASSED + len(FAILED)
    if FAILED:
        print(f"结果：{PASSED}/{total} 通过，{len(FAILED)} 项失败")
        for name in FAILED:
            print(f"  - {name}")
        return 1
    print(f"结果：{total}/{total} 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
