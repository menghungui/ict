"""A11 小精灵日报：把一天的对话收成两三句话，晚上说给老人听。

为什么要有这一层：
主 AI 是「有事办事」，小精灵是「没事陪着」。陪着不能只是被动应答——
一天下来没人说话，小精灵也不出声，那它就不是陪伴，是个按钮。

日报只说三件老人关心的事：身体怎么样、有没有被骗、家里事办没办。
不生成任何健康结论，不报指标数值区间（那是 triage 和 vitals 的活），
只把当天发生过的、老人自己说过的话，用一句半句还回去。

输入是后端当天积累的对话记录，形如：
    [{"utterance": "我头晕", "type": "symptom", "symptom": "头晕"},
     {"utterance": "说我中奖了", "type": "fraud", "risk_level": "high"},
     {"utterance": "交电费", "type": "task", "task": "交电费"},
     {"utterance": "今天天气不错", "type": "chat"}]

只使用 Python 标准库。
"""

from __future__ import annotations

from datetime import date as date_cls

__all__ = ["build_daily_report"]

# 症状对应的明天该做的一件小事。宁可具体，不要笼统说「注意身体」。
_SYMPTOM_ADVICE = {
    "头晕": "明天早上坐着量个血压，量完再起来",
    "胸闷": "明天别爬楼梯，慢慢走，难受就喊我",
    "肚子疼": "明天吃清淡点，凉的一口别沾",
    "摔倒": "明天起来先扶着东西站一会儿，别急",
    "发烧": "明天早上再量一次体温，还烧就去看大夫",
}

_CN_NUM = {2: "两", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九", 10: "十"}

_DEFAULT_ADVICE = "明天有不舒服，随时喊我"

# 同一天说两次以上，语气要加重
_REPEAT_THRESHOLD = 2


def _infer_type(record: dict) -> str:
    kind = record.get("type")
    if kind in ("symptom", "fraud", "task", "chat"):
        return kind
    if record.get("risk_level") in ("medium", "high"):
        return "fraud"
    if record.get("symptom"):
        return "symptom"
    if record.get("task"):
        return "task"
    return "chat"


def _count_symptoms(records: list[dict]) -> list[tuple[str, int]]:
    counter: dict[str, int] = {}
    for record in records:
        if _infer_type(record) != "symptom":
            continue
        symptom = record.get("symptom")
        if isinstance(symptom, str) and symptom:
            counter[symptom] = counter.get(symptom, 0) + 1
    return sorted(counter.items(), key=lambda item: (-item[1], item[0]))


def build_daily_report(
    records: list[dict] | None,
    profile: dict | None = None,
    today: date_cls | None = None,
) -> dict:
    """生成当天的小精灵日报。

    参数:
        records: 当天对话记录，可为 None 或空列表。
        profile: 老人画像，用于称呼。
        today: 日期，仅用于填进文案，默认取系统日期。

    返回:
        {"text", "speak_text", "points", "tone"}
        tone 取 calm / care / warn，供前端决定配色。
    """
    if not isinstance(records, list):
        records = []
    if not isinstance(profile, dict):
        profile = {}
    today = today or date_cls.today()

    name = profile.get("name") or ""
    who = f"{name}，" if name and len(name) <= 4 else ""

    symptoms = _count_symptoms(records)
    fraud_high = sum(
        1 for r in records if _infer_type(r) == "fraud" and r.get("risk_level") == "high"
    )
    fraud_any = sum(1 for r in records if _infer_type(r) == "fraud")
    tasks = [
        r.get("task") for r in records if _infer_type(r) == "task" and r.get("task")
    ]

    points: list[str] = []
    tone = "calm"

    # 一、身体
    if not symptoms:
        points.append("今天身上没说不舒服")
    else:
        symptom, count = symptoms[0]
        advice = _SYMPTOM_ADVICE.get(symptom, _DEFAULT_ADVICE)
        if count >= _REPEAT_THRESHOLD:
            # 播报里数字用中文，「3 回」会被读成「三回」，写出来也该是「三回」
            times = _CN_NUM.get(count, str(count))
            points.append(f"今天您说了{times}回{symptom}，这个不能不当回事")
            points.append(advice)
            tone = "care"
        else:
            points.append(f"今天您提过一次{symptom}")
            points.append(advice)
            tone = "care"

    # 二、防骗
    if fraud_high:
        points.append("今天有个电话不对劲，拦住了，没让您转钱")
        points.append("再接到这种电话，先挂掉，喊我一声")
        tone = "warn"
    elif fraud_any:
        points.append("今天有个电话不太对，后来您没再提，应该没事了")

    # 三、办事
    if tasks:
        joined = "、".join(tasks[:3])
        points.append(f"今天帮您办了{joined}")

    # 收尾：必须有落点，不能半句话结束
    if not symptoms and not fraud_any and not tasks:
        points.append("平平安安的一天")
        points.append("早点歇着，明天我还在")
    else:
        points.append("早点歇着，有事就喊我")

    # 一句一件事。全用逗号连起来会变成四十多字的流水句，播报时喘不上气。
    body = "。".join(points) + "。"
    # who 自带一个逗号（「张桂兰，」），这里不能再补，否则成了「张桂兰，，今天…」
    text = who + body
    return {
        "text": text,
        "speak_text": text,
        "points": points,
        "tone": tone,
        "date": today.isoformat(),
    }
