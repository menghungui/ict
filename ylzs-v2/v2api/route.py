# -*- coding: utf-8 -*-
"""统一路由层（2026-12-02）。

## 这一层干什么

一句话进来，先解析出四样：

    核心说法 / 程度词 / 语气类型 / 情绪与强度

再据此判两件事：

    need —— 他这是**求助**、**倾诉**、还是**闲聊**（危机另算）
    lead —— 这一轮该谁主导：小智（办事）还是小包（陪伴）

## 这一层**不改**什么（重要，别被名字骗了）

它**不生成话术、不改任何一句回复**。`res["route"]` 只是挂在返回体上的
一个标签，和 `res["emotion"]` 一样是旁路。

为什么不做成「按 7:3 分配两个 AI 的发言」：我们这两个不是同时说话的两个角色。
小智是主链路，小包只在**兜底轮次**补一句，而且补的那句不能和小智重复。
强行按权重拆分，会变成「小智说半句、小包说半句」，老人听到的是两个人抢话 ——
比一个人说完整句更糟。

所以这里的 `lead` 只有三个用处：
  ① 答辩：评委问「两个 AI 怎么分工」，能当场打印出「这句判成倾诉，该小包主导」；
  ② 前端：把主导那一方的头像放大一点、气泡换个颜色（可选，不接也能跑）；
  ③ 以后真要做双人对话，权重表已经在这儿了。

写清楚这一点，是因为本项目最高频的缺陷就是**注释承诺了一个没实现的东西**
（D-25：`call_kid` 的注释写着「走拨号流程」，流程从来没写过）。

## 与其它模块的关系

    intent.parse()   → 核心说法 / 程度词 / 语气 / 口语翻译
    emotion.analyze()→ 情绪 / 强度 / 风险 / 策略
    route.classify() → 把上面两样合成「需求分层 + 主导角色」

三样都不写话术。话术仍然只在 social / elfsay / guard 里。
"""

from __future__ import annotations

import emotion
import intent

# 需求分层的权重表。
# 数值不是「发言比例」，是**主导程度**：谁的话在前、谁的话更该被听见。
# 写在这里是为了答辩能指着说，实现上只用 lead 一项。
NEED_WEIGHT = {
    "crisis":  {"xiaozhi": 100, "xiaobao": 0},
    "help":    {"xiaozhi": 70,  "xiaobao": 30},
    "pour":    {"xiaozhi": 30,  "xiaobao": 70},
    "chat":    {"xiaozhi": 50,  "xiaobao": 50},
}

# 求助的判据：问「怎么做 / 在哪 / 多少钱 / 能不能」这类**要一个可执行答案**的。
# 注意不能只看疑问语气 —— 「我一个人在家，你说我该怎么办呀」也是问句，
# 但那是倾诉，要的不是办法。所以求助还得有一个**具体的事**。
_HELP_MARK = (
    "怎么", "咋", "在哪", "哪儿", "哪里", "多少钱", "几点", "能不能", "可不可以",
    "要不要", "帮我", "教我", "带我去", "怎么办", "咋办", "如何",
)

# 有这些词，说明他问的是**办事**，不是身子和心情。
_HELP_THING = (
    "交", "缴费", "水电", "燃气", "话费", "挂号", "医院", "医保", "社保",
    "取钱", "银行", "银行卡", "卡号", "手机", "电话", "打车", "公交", "地铁", "快递",
    "打开", "怎么用", "怎么弄", "设置", "密码", "验证码",
)


# 身上不舒服的话（2026-12-02 加）。
# 这一档不是「情绪」，是「需要人管」—— 老人说「我头晕得厉害」，
# 他不是在倾诉，也没问怎么办，但他显然需要有人接。
# 只收**身体**的说法，不收「难受」单字：那个在「心里难受」里是情绪，
# 而情绪在两步之前就被判走了。
_BODY_MARK = (
    "疼", "痛", "晕", "不舒服", "不得劲", "喘", "恶心", "拉肚子",
    "发烧", "咳嗽", "睡不着", "心慌", "手抖", "肿", "麻",
)


def classify(text, ctx=None, res=None):
    """判这一轮的需求分层与主导角色。

    参数
    ----
    text : 老人原话
    ctx  : 上一轮的 next_context（取 say_hist / emotion_hist）
    res  : 本轮编排结果（可选）。有它就能看见主线判成了什么，判得更准；
           没有也能跑 —— 只靠文本判。评测时会用到「没有 res」这条路。

    返回
    ----
    dict:
        need      crisis / help / pour / chat
        lead      xiaozhi / xiaobao
        weight    {"xiaozhi": n, "xiaobao": n}
        core      匹配用核心串
        degree    程度词列表
        degree_w  程度档位
        mood      ask / exclaim / state
        spoken    口语映射翻出来的标准说法
        emotion   情绪类别（来自 emotion.analyze）
        intensity 0–1
        level     low / mid / high
        risk      none / low / medium / high
        repeat    同一件事第几次说
        why       判据（给调试和答辩用）
    """
    p = intent.parse(text)
    emo = emotion.analyze(text, ctx)

    s = p["core"] or p["raw"]
    need, why = _need(s, p, emo, res)
    lead = "xiaobao" if need == "pour" else "xiaozhi"
    if need == "chat":
        # 闲聊没有主导方 —— 谁接都行。这里给 xiaozhi 是因为主链路本来就是它，
        # 不代表小包不许说话（小包在兜底轮次照旧补一句）。
        lead = "xiaozhi"

    return {
        "need": need,
        "lead": lead,
        "weight": dict(NEED_WEIGHT[need]),
        "core": p["core"],
        "degree": p["degree"],
        "degree_w": p["degree_w"],
        "mood": p["mood"],
        "spoken": p["spoken"],
        "emotion": emo["emotion"],
        "intensity": emo["intensity"],
        "level": emo["level"],
        "risk": emo["risk"],
        "repeat": emo["repeat"],
        "why": why,
    }


def _need(s, p, emo, res):
    """需求分层。顺序即优先级：命比什么都大。"""
    why = []

    # ① 危机：求死、急症。这一档不看他说得像不像求助 —— 「我不想活了」
    #    五个字里一个「帮」都没有，但它最要紧。
    if emo["risk"] == "high" or emo["intent"] == "crisis":
        why.append("风险 high → 危机")
        return "crisis", why
    if res:
        r0 = (res.get("replies") or [{}])[0]
        if str(r0.get("source") or "") == "guard_emergency":
            why.append("命中急症前哨 → 危机")
            return "crisis", why

    # ② 求助：有具体的事 + 要一个答案。
    has_ask = p["mood"] == "ask" or any(w in s for w in _HELP_MARK)
    has_thing = any(w in s for w in _HELP_THING)
    if has_ask and has_thing:
        why.append("问句 + 具体事项 → 求助")
        return "help", why
    if res:
        r0 = (res.get("replies") or [{}])[0]
        src = str(r0.get("source") or "")
        # 办事入口（pay / hospital / notify）都算求助，不管他原话像不像问句
        if any(k in src for k in ("pay", "hospital", "task", "route")):
            why.append("主线走了办事入口 → 求助")
            return "help", why

    # ③ 倾诉：有情绪，且不是要办法。
    #    这里**允许同时有情绪和问句**：「我这么难受，你说怎么办呀」——
    #    问句只是壳，他要的是有人应声。判据是「有情绪词 + 求助诉求不成立」。
    if emo["emotion"] != "none":
        why.append("有情绪（%s）且没有明确求助 → 倾诉" % emo["emotion"])
        return "pour", why

    # ④ 身上不舒服，但没问、也没带情绪词：「我头晕得厉害」。
    #    这一档必须排在倾诉**之后** —— 「心里难受」也含「难受」两个字，
    #    先判身体的话，一句心事会被分去问诊。
    #    （emotion 认的是情绪词，身体词一个都不在里面，所以走到这里
    #      的「难受」基本就是身上的。）
    if any(w in s for w in _BODY_MARK):
        why.append("身体不适、未提问 → 求助（需要人管）")
        return "help", why

    why.append("无情绪、无具体求助 → 闲聊")
    return "chat", why


if __name__ == "__main__":
    # 自测：python -m v2api.route 或 PYTHONPATH=v2api python route.py
    CASES = [
        ("我交水费在哪儿交", "help"),
        ("我头晕得厉害", "help"),
        ("我一个人在家，心里空落落的", "pour"),
        ("今天天气不错", "chat"),
        ("我不想活了", "crisis"),
        ("我肚子疼，你说我该怎么办", "help"),
    ]
    bad = 0
    for t, want in CASES:
        r = classify(t)
        ok = r["need"] == want
        bad += 0 if ok else 1
        print("%s %-22s need=%-6s lead=%-7s emo=%s" %
              ("OK " if ok else "!! ", t, r["need"], r["lead"], r["emotion"]))
    print("未通过 %d / %d" % (bad, len(CASES)))
