"""A5 首启引导：第一次进来的三步问答，把 profile 填上。

为什么要有这一层：
triage 的 R5 规则是「有高血压史 + 头晕 → 升 remind」，style 的称呼要按人叫。
这两件事都依赖 profile，而 profile 不会自己长出来。没有首启引导，
profile 永远是空的，R5 永远不触发，称呼只能是「您」。

设计取舍：
- 只问三件事：怎么称呼、有什么老毛病、吃药了没有。再多老人会烦。
- 每一步都能被跳过（老人答非所问就进下一步，不卡住）。
- 抽不到就当没答，不猜、不编。
- 全程不碰健康判断，引导期间说「我头晕」照样交给 triage。
"""

from __future__ import annotations

import re

__all__ = ["onboard", "ONBOARD_STEPS"]

# 引导一共三步，第四步是收尾。
ONBOARD_STEPS = ("greet", "ask_name", "ask_chronic", "done")

_NAME_PATTERNS = (
    re.compile(r"我叫([\u4e00-\u9fa5]{2,4})"),
    re.compile(r"叫我([\u4e00-\u9fa5]{2,4})"),
    re.compile(r"我姓([\u4e00-\u9fa5])"),
    re.compile(r"我是([\u4e00-\u9fa5]{2,4})(?:阿姨|叔叔|大爷|大妈|奶奶|爷爷)"),
)

# 姓氏后接称谓时，只留姓
_SURNAME_ONLY = re.compile(r"^([\u4e00-\u9fa5])[叔姨爷奶伯婶]$")

_STOP_WORDS = (
    "不知道", "不清楚", "算了", "不想说", "别问", "不用说", "不说",
    "没有", "没", "无", "不用", "跳过", "随便",
)

# 慢病词表。加新词只改这里。
_CHRONIC_WORDS = (
    "高血压", "血压高", "糖尿病", "血糖高", "冠心病", "心脏病", "心梗",
    "脑梗", "中风", "高血脂", "血脂高", "痛风", "关节炎", "骨质疏松",
    "慢阻肺", "哮喘", "肾病", "胃病", "甲状腺",
)

_CHRONIC_NORMALIZE = {
    "血压高": "高血压",
    "血糖高": "糖尿病",
    "血脂高": "高血脂",
    "心脏病": "冠心病",
    "中风": "脑梗",
}

# 吃药问句的回答词
_MED_WORDS = ("吃着", "在吃", "吃了", "天天吃", "按时吃", "不吃", "没吃", "停", "没吃药")

_NAME_SUFFIX = re.compile(r"(阿姨|叔叔|大爷|大妈|奶奶|爷爷)$")


def _extract_name(utterance: str) -> str | None:
    text = utterance.strip()
    for pattern in _NAME_PATTERNS:
        match = pattern.search(text)
        if match:
            name = match.group(1)
            surname = _SURNAME_ONLY.match(name)
            return surname.group(1) if surname else name
    # 「张桂兰」这种直接报名，没有前缀。含疑问、否定、指令词的一律不当名字。
    if 2 <= len(text) <= 4 and re.fullmatch(r"[\u4e00-\u9fa5]+", text):
        if not any(word in text for word in _STOP_WORDS) and not any(
            word in text for word in ("我", "你", "说", "问", "叫", "吗", "呢", "吧", "了")
        ):
            return text
    return None


def _extract_chronic(utterance: str) -> list[str]:
    found: list[str] = []
    for word in _CHRONIC_WORDS:
        if word in utterance:
            norm = _CHRONIC_NORMALIZE.get(word, word)
            if norm not in found:
                found.append(norm)
    return found


def _polite_name(profile: dict) -> str:
    """按年龄和称呼决定叫法，抽不到就用空串，不硬凑。"""
    name = (profile or {}).get("name") or ""
    if not name:
        return ""
    if _NAME_SUFFIX.search(name):
        return name
    age = (profile or {}).get("age")
    if isinstance(age, int) and age >= 60:
        return f"{name}阿姨" if (profile or {}).get("gender") == "女" else f"{name}大爷"
    return name


def onboard(utterance: str, state: dict | None = None, profile: dict | None = None) -> dict:
    """推进一步引导。

    参数:
        utterance: 老人这一句。第一步传什么都可以，会被忽略。
        state: 上一轮返回的 state，首轮传 None。
        profile: 已有的画像，会被合并。

    返回:
        {"step", "reply", "speak_text", "options", "profile_patch", "state", "done"}
    """
    if not isinstance(state, dict):
        state = {}
    if not isinstance(profile, dict):
        profile = {}

    step = state.get("step") or "greet"
    merged = dict(profile)
    patch: dict = {}

    if step == "greet":
        reply = "我是小智，以后有事您就喊我。我该怎么称呼您？"
        options = ["我叫张桂兰", "不用问了"]
        next_step = "ask_name"

    elif step == "ask_name":
        said = utterance.strip()
        if any(word in said for word in _STOP_WORDS) and not _extract_name(said):
            reply = "好，那我就叫您阿姨。您身上有高血压、糖尿病这类老毛病吗？"
            options = ["有高血压", "有糖尿病", "没有"]
            next_step = "ask_chronic"
        else:
            name = _extract_name(said)
            if name:
                patch["name"] = name
                merged["name"] = name
                reply = f"好，{name}，我记住了。您身上有高血压、糖尿病这类老毛病吗？"
            else:
                reply = "没听清，不要紧。您身上有高血压、糖尿病这类老毛病吗？"
            options = ["有高血压", "有糖尿病", "没有"]
            next_step = "ask_chronic"

    elif step == "ask_chronic":
        said = utterance.strip()
        chronic = _extract_chronic(said)
        if chronic:
            patch["chronic"] = chronic
            merged["chronic"] = chronic
            joined = "、".join(chronic)
            reply = f"记下了，您有{joined}。那药天天按时吃吗？"
            options = ["天天吃", "有时候忘", "没吃药"]
            next_step = "ask_med"
        elif any(word in said for word in ("没有", "没", "无", "都好")):
            patch["chronic"] = []
            merged["chronic"] = []
            reply = "那挺好，您身子还算硬朗。我记着了。"
            options = []
            next_step = "done"
        else:
            reply = "这个不方便说也行。那咱不问了，有事您随时喊我。"
            options = []
            next_step = "done"

    elif step == "ask_med":
        said = utterance.strip()
        if any(word in said for word in ("忘", "有时候忘", "记不住")):
            patch["med_adherence"] = "sometimes"
            reply = "那我每天到点提醒您。忘了就应一声，我再说一遍。"
        elif any(word in said for word in ("没吃", "不吃", "停了")):
            patch["med_adherence"] = "no"
            reply = "药还是得按大夫说的吃。要不我帮您问一下子女？"
        elif any(word in said for word in _MED_WORDS):
            patch["med_adherence"] = "yes"
            reply = "那就好，吃药这事我不多嘴，到点提醒您一声。"
        else:
            reply = "行，我知道了。有事您喊我。"
        options = []
        next_step = "done"

    else:  # done
        reply = "我在呢，您说。"
        options = []
        next_step = "done"

    # 引导话术都是短句，播报和屏幕用同一份
    speak = reply

    new_state = {
        "step": next_step,
        "done": next_step == "done",
        "turns": int(state.get("turns", 0)) + 1,
    }
    return {
        "step": step,
        "reply": reply,
        "speak_text": speak,
        "options": options,
        "profile_patch": patch,
        "state": new_state,
        "done": new_state["done"],
    }
