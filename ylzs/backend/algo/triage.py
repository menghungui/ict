"""老年人身体不适分级（triage）。

本模块依据《国家基本公共卫生服务规范》中老年人健康管理要求，并参考常见急症
分诊要点，对老人一句口语描述做保守分级：

- observe：可先居家观察，必要时继续追问；
- remind：建议通知家属/照护者关注；
- urgent：立即呼叫 120。

实现只使用 Python 标准库，不引入第三方 NLP 或医学规则库。所有规则都以“宁可
多提醒、不能被老人一句‘没事’带偏”为原则，但也不会在没有依据时随意升级。
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

__all__ = ["triage"]

# 规则编号与日志说明。U=急症，R=提醒，O=观察，H=硬规则。
# 这些文字只供后端写日志，不直接展示给老人。
_RULES = {
    "U1": "胸闷/心慌伴出汗、放射痛或喘不上气，按心血管急症立即呼叫 120",
    "U2": "出现说话不清、口角歪斜、单侧无力或意识模糊，按脑卒中急症处理",
    "U3": "摔倒后起不来、动不了、骨头疼或无人搀扶，按外伤急症处理",
    "U4": "呼吸困难或喘不上气，按呼吸急症处理",
    "U5": "剧烈头痛且自述从未这么疼过，按脑血管急症处理",
    "U6": "自述血压达到或超过 180/110，按高血压急症处理",
    "R1": "同一症状近 7 天已出现 2 次及以上，建议家属关注",
    "R2": "症状已持续好几天、一周或反复发作，建议家属关注",
    "R3": "发烧且体温达到 38.5℃ 或年龄达到 70 岁，建议家属关注",
    "R4": "发生摔倒，不论轻重至少提醒家属",
    "R5": "症状与既有慢病相关，建议家属关注",
    "O1": "单个轻微症状、首次出现、无危险词、无慢病关联，先居家观察",
    "O2": "未识别到明确症状，信息不足，先观察并引导补充",
    "H1": "老人虽表示没事，但危险词优先，不降级",
    "H2": "近 7 天已有 2 条同症状记录，不再追问，直接升级",
}

# 症状类别。类别名称就是返回字段 symptom 的取值。
_SYMPTOM_KEYWORDS = {
    "头晕": ("头晕", "眩晕", "脑袋嗡嗡", "脑袋嗡", "站不稳", "晕"),
    "胸闷": (
        "胸闷",
        "胸口闷",
        "胸口压",
        "心慌",
        "心悸",
        "心跳快",
        "心跳得",
        "胸痛",
        "胸口疼",
        "胸口痛",
    ),
    "肚子疼": (
        "肚子疼",
        "肚子痛",
        "腹痛",
        "胃疼",
        "胃痛",
        "腹泻",
        "拉肚子",
        "肚子不舒服",
        "胃不舒服",
    ),
    "摔倒": ("摔倒", "摔了一跤", "摔跤", "跌了一下", "跌倒", "摔了", "摔伤", "摔着"),
    "发烧": ("发烧", "发热", "身上烫", "体温高", "高烧", "烧到", "低烧"),
}

# 多个症状同时出现时，按这个顺序选一个作为返回字段 symptom。
_SYMPTOM_PRIORITY = ("胸闷", "头晕", "摔倒", "发烧", "肚子疼")

# 说“没事”不能作为降级依据，只能作为日志线索（硬规则 1）。
_DISMISSIVE_RE = re.compile(
    r"没事|不要紧|不用管|不用去医院|没关系|问题不大|不用担心|别担心|不碍事|没什么事"
)

# 症状否定词处理：老人说“没发烧”“头不晕”时不能当成阳性症状。
_NEGATED_SYMPTOM_RE = re.compile(
    r"(?:没有|没|不|未|不是|并不)"
    r"(?:发烧|发热|头晕|眩晕|晕|胸闷|心慌|心跳快|肚子疼|肚子痛|胃疼|胃痛|腹泻|拉肚子|摔倒|摔跤|跌倒)"
)
_NEGATED_BODY_RE = re.compile(
    r"(?:胸口|胸部|肚子|胃|头)(?:不|没有)(?:闷|疼|痛|晕|烧)"
)

# U1：依据常见急症分诊要点，胸闷/胸痛伴大汗、左肩/后背/下巴放射痛或呼吸困难，
# 要警惕急性冠脉综合征，属于立即呼叫 120 的信号。
_CHEST_DANGER_RE = re.compile(
    r"出汗|冷汗|虚汗|冒汗|左肩|肩膀|后背|背部|下巴|放射|"
    r"喘不上气|喘不过气|呼吸困难|上不来气|憋气"
)

# U2：依据脑卒中 FAST 识别要点，言语不清、口角歪斜、单侧肢体无力、意识障碍
# 都是需要立即呼叫 120 的神经系统急症表现。
_STROKE_RE = re.compile(
    r"说话不清|口齿不清|吐字不清|口角.{0,4}歪|嘴角?.{0,4}歪|单侧|一侧|"
    r"半身|半边|手脚无力|手脚发麻|胳膊抬不起|腿抬不起|"
    r"意识模糊|神志不清|昏迷|叫不醒"
)

# U3：依据老年人跌倒处置要点，摔倒后起不来、动不了、明显骨痛或无人搀扶，
# 要排除骨折、颅脑外伤等急症。
_FALL_DANGER_RE = re.compile(
    r"起不来|站不起来|动不了|不能动|骨头疼|骨折|没人扶|没人帮|疼得动不了"
)

# U4：依据常见急症分诊要点，呼吸困难/喘不上气提示心肺功能急性受损。
_RESP_DANGER_RE = re.compile(r"喘不上气|喘不过气|呼吸困难|上不来气|呼吸费力|憋气")

# U5：依据脑血管急症要点，突发剧烈头痛且为“生平最痛”，要警惕蛛网膜下腔出血。
_SEVERE_HEADACHE_RE = re.compile(
    r"剧烈头痛|剧烈头疼|头痛欲裂|头疼欲裂|头痛得厉害|头疼得厉害|炸裂样头痛"
)
_NEVER_HEADACHE_RE = re.compile(
    r"从没这么疼|从来没这么疼|第一次这么疼|最疼的一次|从没这样疼|从没有过这么疼"
)

# R2：依据《国家基本公共卫生服务规范》中老年人健康管理要求，症状持续多日或
# 反复出现时应加强随访，不能只当作一次偶发不适。
_DURATION_RE = re.compile(
    r"好几天|好多天|好久了|一周了|一个星期了|半个月了|老是这样|老是|反复|经常|总是|持续好几天"
    r"|从早上|从早上起|从昨天|从昨晚|从夜里|一上午|一下午|一整天|半天了|半天"
    r"|好几个小时|两三个小时|两个小时|三个小时|四个小时"
)

# R5：慢病与症状的关联表，例如高血压配头晕、糖尿病配头晕，属于风险更高的组合。
_CHRONIC_RELATED = {
    "头晕": ("高血压", "糖尿病", "颈椎", "脑梗", "脑供血", "贫血"),
    "胸闷": ("高血压", "冠心病", "心脏病", "心梗", "糖尿病", "高血脂"),
    "肚子疼": ("胃炎", "胃溃疡", "糖尿病", "胆囊"),
    "摔倒": ("高血压", "糖尿病", "骨质疏松", "帕金森", "脑梗"),
    "发烧": ("糖尿病", "慢阻肺", "肿瘤", "免疫"),
}

# followup 优先级：胸闷 > 头晕 > 摔倒 > 发烧 > 肚子疼，一次只问一件事。
# 硬规则 3：全部使用老人听得懂的口语，禁止“请描述症状性质”“是否伴随”这类书面语。
_FOLLOWUPS = {
    "胸闷": "出汗了没有？",
    "头晕": "是转圈那种晕，还是站不稳？",
    "摔倒": "能自己站起来吗？",
    "发烧": "量过体温没有，多少度？",
    "肚子疼": "是一直疼，还是一阵一阵？",
}

_CN_DIGITS = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


def _normalize(text: str) -> str:
    if not isinstance(text, str):
        return ""
    text = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    text = text.replace("：", ":").replace("／", "/").replace("．", ".").replace("　", " ")
    text = re.sub(r"\s+", "", text)
    return re.sub(r"[，,。！？!?、；;：:\"'“”‘’]", "", text)


def _strip_negated_symptoms(text: str) -> str:
    return _NEGATED_BODY_RE.sub("", _NEGATED_SYMPTOM_RE.sub("", text))


def _strip_negated_danger(text: str) -> str:
    # “没出汗”“没有呼吸困难”是阴性描述，不能触发急症危险词。
    text = re.sub(
        r"(?:没有|没|不|未|没怎么|不怎么)(?:出|冒)?(?:汗|冷汗|虚汗)",
        "",
        text,
    )
    return re.sub(
        r"(?:没有|没|不|未)(?:喘不上气|喘不过气|呼吸困难|上不来气|憋气)",
        "",
        text,
    )


def _detect_symptoms(text: str) -> list[str]:
    return [
        label
        for label, keywords in _SYMPTOM_KEYWORDS.items()
        if any(keyword in text for keyword in keywords)
    ]


def _choose_primary(symptoms: list[str]) -> str | None:
    for label in _SYMPTOM_PRIORITY:
        if label in symptoms:
            return label
    return None


def _cn_to_int(text: str) -> int | None:
    if not text:
        return None
    if "十" in text:
        left, _, right = text.partition("十")
        if "十" in right:
            return None
        if left and left not in _CN_DIGITS:
            return None
        if right and right not in _CN_DIGITS:
            return None
        tens = _CN_DIGITS[left] if left else 1
        ones = _CN_DIGITS[right] if right else 0
        return tens * 10 + ones
    if len(text) == 1:
        return _CN_DIGITS.get(text)
    if any(ch not in _CN_DIGITS for ch in text):
        return None
    return int("".join(str(_CN_DIGITS[ch]) for ch in text))


def _extract_temperature(text: str) -> float | None:
    # 体温阈值是 R3 的判据之一，同时支持“38.5度”“38度5”“三十八度五”。
    match = re.search(r"([一二三四五六七八九十]{2,3})点([一二三四五六七八九])度", text)
    if match is not None:
        base = _cn_to_int(match.group(1))
        if base is not None:
            return float(f"{base}.{_CN_DIGITS[match.group(2)]}")

    match = re.search(r"([一二三四五六七八九十]{2,3})度([一二三四五六七八九])?", text)
    if match is not None:
        base = _cn_to_int(match.group(1))
        if base is not None:
            if match.group(2) is None:
                return float(base)
            return float(f"{base}.{_CN_DIGITS[match.group(2)]}")

    match = re.search(r"(\d{2})度(\d)(?!\d)", text)
    if match is not None:
        return float(f"{match.group(1)}.{match.group(2)}")

    match = re.search(r"(\d{2}(?:\.\d)?)\s*(?:度|℃|摄氏度)", text)
    if match is not None:
        return float(match.group(1))

    match = re.search(r"体温(?:是|有|到)?(\d{2}(?:\.\d)?)", text)
    if match is not None:
        return float(match.group(1))
    return None


def _extract_bp(text: str) -> tuple[int | None, int | None] | None:
    # U6 依据：高血压急症常用阈值为血压达到或超过 180/110 mmHg。
    pair = re.search(r"(\d{2,3})/(\d{2,3})", text)
    if pair is not None:
        systolic, diastolic = int(pair.group(1)), int(pair.group(2))
        if 50 <= systolic <= 300 and 30 <= diastolic <= 200:
            return systolic, diastolic

    high = re.search(r"(?:高压|收缩压)(\d{2,3})", text)
    low = re.search(r"(?:低压|舒张压)(\d{2,3})", text)
    if high is not None or low is not None:
        systolic = int(high.group(1)) if high is not None else None
        diastolic = int(low.group(1)) if low is not None else None
        return systolic, diastolic

    only_systolic = re.search(r"血压(?:是|有|到了|高到|高)?(\d{2,3})(?!\d)", text)
    if only_systolic is not None:
        systolic = int(only_systolic.group(1))
        if 50 <= systolic <= 300:
            return systolic, None
    return None


def _profile_age(profile: dict) -> int | None:
    raw = profile.get("age")
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str):
        match = re.search(r"\d+", raw)
        if match is not None:
            return int(match.group())
    return None


def _profile_chronics(profile: dict) -> list[str]:
    raw = profile.get("chronic")
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, (list, tuple)):
        return [str(item) for item in raw if isinstance(item, str)]
    return []


def _history_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip()[:10].replace("/", "-"))
        except ValueError:
            return None
    return None


def _count_recent_same(history_symptoms: object, symptom: str | None) -> int:
    # R1 依据：同一症状近 7 天出现 2 次及以上，提示问题没有自行缓解。
    if symptom is None or not isinstance(history_symptoms, list):
        return 0
    today = date.today()
    earliest = today - timedelta(days=7)
    count = 0
    for item in history_symptoms:
        if not isinstance(item, dict):
            continue
        raw_symptom = item.get("symptom")
        if not isinstance(raw_symptom, str):
            continue
        detected = _detect_symptoms(_strip_negated_symptoms(_normalize(raw_symptom)))
        if symptom not in detected:
            continue
        day = _history_date(item.get("date"))
        if day is not None and earliest <= day <= today:
            count += 1
    return count


def _chronic_related(symptoms: list[str], chronics: list[str]) -> bool:
    if not chronics:
        return False
    for symptom in symptoms:
        related = _CHRONIC_RELATED.get(symptom, ())
        if any(keyword in chronic for chronic in chronics for keyword in related):
            return True
    return False


def _assess_urgent(
    text: str,
    danger_text: str,
    symptoms: list[str],
    blood_pressure: tuple[int | None, int | None] | None,
) -> list[str]:
    codes: list[str] = []

    # U2：脑卒中表现优先判断，避免被“没事”或其他轻微主诉掩盖。
    if _STROKE_RE.search(text) is not None:
        codes.append("U2")

    # U3：摔倒本身不是急症，但伴随起不来、动不了、骨痛或无人搀扶时要按急症。
    if "摔倒" in symptoms and _FALL_DANGER_RE.search(text) is not None:
        codes.append("U3")

    # U6：自述血压达到或超过 180/110 时按高血压急症处理。
    if blood_pressure is not None:
        systolic, diastolic = blood_pressure
        if (systolic is not None and systolic >= 180) or (
            diastolic is not None and diastolic >= 110
        ):
            codes.append("U6")

    # U5：必须同时满足“剧烈头痛”和“从没这么疼过”，避免只凭一个词升级。
    if (
        _SEVERE_HEADACHE_RE.search(text) is not None
        and _NEVER_HEADACHE_RE.search(text) is not None
    ):
        codes.append("U5")

    # U1：胸闷/心慌必须同时出现出汗、放射痛或喘不上气等危险伴随表现。
    if "胸闷" in symptoms and _CHEST_DANGER_RE.search(danger_text) is not None:
        codes.append("U1")

    # U4：呼吸困难/喘不上气本身即为急症，不要求先命中五大症状类别。
    if _RESP_DANGER_RE.search(danger_text) is not None:
        codes.append("U4")
    return codes


def _assess_remind(
    text: str,
    symptoms: list[str],
    temperature: float | None,
    age: int | None,
    chronics: list[str],
    history_escalation: bool,
) -> list[str]:
    codes: list[str] = []

    # R1：近 7 天同症状已出现 2 次及以上。
    if history_escalation:
        codes.append("R1")

    # R2：描述中出现“好几天了”“一周了”“老是这样”等持续或反复表述。
    if symptoms and _DURATION_RE.search(text) is not None:
        codes.append("R2")

    # R3：发烧且体温达到 38.5℃，或高龄老人（≥70 岁）发烧。
    if "发烧" in symptoms and (
        (temperature is not None and temperature >= 38.5)
        or (age is not None and age >= 70)
    ):
        codes.append("R3")

    # R4：摔倒不论轻重，一律至少提醒家属；是否有外伤交给追问和就医判断。
    if "摔倒" in symptoms:
        codes.append("R4")

    # R5：慢病与当前症状相关，例如高血压配头晕、糖尿病配头晕。
    if symptoms and _chronic_related(symptoms, chronics):
        codes.append("R5")
    return codes


def _choose_followup(primary: str | None, text: str, temperature: float | None) -> str | None:
    if primary is None:
        return None

    if primary == "胸闷":
        # 已经说“没出汗”时，出汗这一问已经答过，改问放射痛，避免重复追问。
        if any(word in text for word in ("没出汗", "没有出汗", "不出汗", "未出汗")):
            return "后背或肩膀疼不疼？"
        return _FOLLOWUPS["胸闷"]

    if primary == "头晕":
        # 已经说了「转圈」「天旋地转」，眩晕性质明确，改问伴随症状。
        vertigo = any(
            word in text
            for word in ("转圈", "天旋地转", "转得", "房子在转", "房顶转", "不敢睁眼", "眩晕")
        )
        # 已经说了恶心想吐，伴随症状也答过了，不再追问。
        vomit = any(word in text for word in ("吐", "恶心", "反胃", "想呕"))
        if vomit:
            return None
        if vertigo:
            return "有没有恶心想吐？"
        # 已经说站不稳时，眩晕性质已明确，改问恶心呕吐等伴随症状。
        if "站不稳" in text:
            return "有没有恶心想吐？"
        return _FOLLOWUPS["头晕"]

    if primary == "摔倒":
        # 已经能站起来时，不再重复问“能自己站起来吗”，改问疼痛部位。
        if any(word in text for word in ("能站", "能起", "站得起来", "自己能起")):
            return "身上哪里疼得厉害？"
        return _FOLLOWUPS["摔倒"]

    if primary == "发烧":
        if temperature is not None:
            return None
        return _FOLLOWUPS["发烧"]

    if primary == "肚子疼":
        return _FOLLOWUPS["肚子疼"]
    return None


def _build_reason(codes: list[str]) -> str:
    unique: list[str] = []
    for code in codes:
        if code not in unique:
            unique.append(code)
    return "; ".join(f"{code}: {_RULES[code]}" for code in unique)


def triage(
    utterance: str,
    history_symptoms: list[dict] | None = None,
    profile: dict | None = None,
) -> dict:
    """对老人身体不适描述做分级。

    参数:
        utterance: 老人原话。
        history_symptoms: 近期症状记录，用于判断同一症状是否反复出现。
        profile: 老人画像，如 {"age": 72, "chronic": ["高血压", "糖尿病"]}。
    """
    text = _normalize(utterance)
    profile_data = profile if isinstance(profile, dict) else {}

    symptom_text = _strip_negated_symptoms(text)
    symptoms = _detect_symptoms(symptom_text)
    danger_text = _strip_negated_danger(text)
    temperature = _extract_temperature(text)
    blood_pressure = _extract_bp(text)
    age = _profile_age(profile_data)
    chronics = _profile_chronics(profile_data)
    dismissive = _DISMISSIVE_RE.search(text) is not None

    urgent_codes = _assess_urgent(text, danger_text, symptoms, blood_pressure)

    primary = _choose_primary(symptoms)
    # 急症规则命中的症状优先作为返回的 symptom，便于后端日志定位。
    if "U3" in urgent_codes:
        primary = "摔倒"
    elif "U1" in urgent_codes:
        primary = "胸闷"

    recent_counts = {
        label: _count_recent_same(history_symptoms, label) for label in symptoms
    }
    history_escalation = any(count >= 2 for count in recent_counts.values())
    reminder_codes = _assess_remind(
        text,
        symptoms,
        temperature,
        age,
        chronics,
        history_escalation,
    )

    if urgent_codes:
        level = "urgent"
        escalate_to = "120"
    elif reminder_codes:
        level = "remind"
        escalate_to = "family"
    else:
        level = "observe"
        escalate_to = "none"

    # 硬规则 1：老人说“没事”“不要紧”不能把危险词降级；只有出现急症规则时，
    # 才在日志里额外记一条 H1，方便复盘。
    codes = list(urgent_codes) + list(reminder_codes)
    if history_escalation:
        codes.append("H2")
    if dismissive and urgent_codes:
        codes.append("H1")
    if not codes:
        codes.append("O1" if symptoms else "O2")

    # 硬规则 2：需要更多信息时才追问；history 中同症状已有 2 条记录时不再追问，
    # 直接按 R1 升级。急症不追问，避免耽误呼叫 120。
    followup: str | None = None
    if level != "urgent" and primary is not None and not history_escalation:
        followup = _choose_followup(primary, text, temperature)

    if level == "urgent":
        confidence = 0.95
        if len(urgent_codes) >= 2:
            confidence = 0.97
        if dismissive:
            confidence = max(confidence, 0.96)
    elif level == "remind":
        confidence = 0.9 if history_escalation else 0.86
        if followup is not None:
            confidence = min(confidence, 0.85)
        if not symptoms:
            confidence = 0.65
    else:
        confidence = 0.2 if not symptoms else (0.75 if followup is not None else 0.8)

    need_confirm = followup is not None
    if not symptoms and level != "urgent":
        need_confirm = True

    return {
        "level": level,
        "symptom": primary,
        "followup": followup,
        "escalate_to": escalate_to,
        "reason": _build_reason(codes),
        "confidence": round(min(1.0, max(0.0, confidence)), 2),
        "need_confirm": need_confirm,
    }