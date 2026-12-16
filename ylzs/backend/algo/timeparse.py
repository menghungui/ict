"""中文口语时间解析。

parse_time(utterance, now, tz) 返回一个字典：

    {
        "parsed": ISO 8601 时间字符串或 None,
        "repeat": "none" | "daily" | "weekly" | "monthly" | "yearly" | "weekdays" | "weekends",
        "confidence": 0.0-1.0,
        "need_confirm": bool,
    }

当无法确定下一次触发时间时，返回 parsed=None、confidence=0.0、need_confirm=True，
不会用默认值猜测用户的真实意图。只使用 Python 标准库。
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta, timezone, tzinfo

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

__all__ = ["parse_time"]

_DEFAULT_TZ = timezone(timedelta(hours=8))

_FALLBACK_ZONES = {
    "Asia/Shanghai": 8,
    "Asia/Chongqing": 8,
    "Asia/Harbin": 8,
    "PRC": 8,
    "Asia/Hong_Kong": 8,
    "Asia/Macau": 8,
    "Asia/Taipei": 8,
    "Asia/Singapore": 8,
    "Asia/Tokyo": 9,
    "UTC": 0,
    "Etc/UTC": 0,
}

_OFFSET_TZ_RE = re.compile(r"([+-])(\d{2}):?(\d{2})")

_CN_DIGITS = {
    "零": 0,
    "〇": 0,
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
_CN_NUM_PATTERN = "零〇一二三四五六七八九十两"
_CN_NUM_RE = re.compile(
    rf"([{_CN_NUM_PATTERN}]{{1,4}})"
    r"(?=(?:分钟|小时|点|时|分|号|日|月|年|个|天|周|星期|礼拜))"
)

_FULLWIDTH_TABLE = str.maketrans("０１２３４５６７８９：．　", "0123456789:. ")

_ALIASES = (
    ("今晚", "今天晚上"),
    ("明晚", "明天晚上"),
    ("昨晚", "昨天晚上"),
    ("今早", "今天早上"),
    ("明早", "明天早上"),
    ("今晨", "今天早上"),
    ("明晨", "明天早上"),
    ("每晚", "每天晚上"),
    ("每早", "每天早上"),
    ("每晨", "每天早上"),
)

_REL_DAY_RE = re.compile(r"(大后天|后天|明天|今天|昨天|前天)")
_REL_DAY_OFFSETS = {
    "大后天": 3,
    "后天": 2,
    "明天": 1,
    "今天": 0,
    "昨天": -1,
    "前天": -2,
}

_WEEKDAY_RE = re.compile(
    r"(?P<prefix>下下|下个|下|这个|这|本|上个|上)?"
    r"(?:周|星期|礼拜)(?P<day>[一二三四五六日天1-7])"
)
_WEEKDAY_INDEX = {
    "一": 0,
    "二": 1,
    "三": 2,
    "四": 3,
    "五": 4,
    "六": 5,
    "日": 6,
    "天": 6,
    "1": 0,
    "2": 1,
    "3": 2,
    "4": 3,
    "5": 4,
    "6": 5,
    "7": 6,
}

_FULL_DATE_RE = re.compile(
    r"(?:(?P<year>\d{2,4})年)?(?P<month>\d{1,2})月(?P<day>\d{1,2})[日号]"
)
_MONTH_DAY_RE = re.compile(
    r"(?P<prefix>下个月|下月|这个月|这月|本月)?(?P<day>\d{1,2})[日号]"
)

_PERIOD_PATTERN = (
    r"凌晨|清晨|早晨|早上|清早|上午|中午|午后|下午|"
    r"傍晚|黄昏|晚上|晚间|夜里|夜晚|深夜|半夜"
)
_TIME_RE = re.compile(
    rf"(?:(?P<period>{_PERIOD_PATTERN}))?"
    r"(?:(?P<h1>\d{1,2}):(?P<m1>\d{2})"
    r"|(?P<h2>\d{1,2})点"
    r"(?:(?P<half>半)|(?P<quarter>一刻|三刻)|(?P<m2>\d{1,2})分?|整)?"
    r"|(?P<h3>\d{1,2})时(?:(?P<m3>\d{1,2})分?)?)"
)
_SOLO_PERIOD_RE = re.compile(r"(中午|正午|半夜)")

_REL_NUM_RE = re.compile(
    r"(?:(?P<prefix>过|等|再))?"
    r"(?P<n>\d{1,3})(?:个)?"
    r"(?P<unit>分钟|分|小时|钟头|天|周|星期|礼拜)"
    r"(?P<suffix>之后|以后|后)?"
)
_HALF_HOUR_RE = re.compile(r"(?:半|半个)(?:小时|钟头)(?:之后|以后|后)")
_VAGUE_SOON_RE = re.compile(r"(?:一|等|过|待)会(?!议)(?:儿)?")
_NOW_WORDS = ("马上", "立刻", "这就", "稍等", "稍后")

_REPEAT_RULES = (
    (re.compile(r"每(?:天|日)|天天"), "daily"),
    (re.compile(r"每(?:个)?周末"), "weekends"),
    (re.compile(r"(?:每(?:个)?)?工作日"), "weekdays"),
    (re.compile(r"每(?:个)?(?:周|星期|礼拜)"), "weekly"),
    (re.compile(r"每(?:个)?月"), "monthly"),
    (re.compile(r"每(?:个)?年"), "yearly"),
)


@dataclass
class _DateInfo:
    value: date | None = None
    matched: bool = False
    confidence: float = 1.0
    need_confirm: bool = False
    weekday: int | None = None
    monthday: int | None = None
    invalid: bool = False


@dataclass
class _TimeInfo:
    hour: int = 0
    minute: int = 0
    day_shift: int = 0
    explicit: bool = False
    confidence: float = 1.0
    need_confirm: bool = False
    invalid: bool = False


def _empty_result() -> dict:
    return {
        "parsed": None,
        "repeat": "none",
        "confidence": 0.0,
        "need_confirm": True,
    }


def _make_result(
    dt: datetime,
    repeat: str,
    confidence: float,
    need_confirm: bool,
) -> dict:
    if need_confirm:
        confidence = min(confidence, 0.7)
    confidence = round(min(1.0, max(0.0, confidence)), 3)
    return {
        "parsed": dt.isoformat(timespec="seconds"),
        "repeat": repeat,
        "confidence": confidence,
        "need_confirm": bool(need_confirm),
    }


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
        if tens == 0:
            return None
        return tens * 10 + ones
    if len(text) == 1:
        return _CN_DIGITS.get(text)
    if any(ch not in _CN_DIGITS for ch in text):
        return None
    return int("".join(str(_CN_DIGITS[ch]) for ch in text))


def _normalize(text: str) -> str:
    if not isinstance(text, str):
        return ""
    normalized = text.translate(_FULLWIDTH_TABLE)
    normalized = re.sub(r"\s+", "", normalized)
    normalized = re.sub(r"[，,。！？!?、；;]", "", normalized)
    for source, target in _ALIASES:
        normalized = normalized.replace(source, target)
    return _CN_NUM_RE.sub(
        lambda match: (
            match.group(1)
            if _cn_to_int(match.group(1)) is None
            else str(_cn_to_int(match.group(1)))
        ),
        normalized,
    )


def _resolve_tz(tz: tzinfo | str | None) -> tzinfo:
    if tz is None:
        return _DEFAULT_TZ
    if isinstance(tz, tzinfo):
        return tz
    if isinstance(tz, str):
        if ZoneInfo is not None:
            try:
                return ZoneInfo(tz)
            except Exception:
                pass
        if tz in _FALLBACK_ZONES:
            return timezone(timedelta(hours=_FALLBACK_ZONES[tz]))
        offset_match = _OFFSET_TZ_RE.fullmatch(tz)
        if offset_match:
            sign, hours, minutes = offset_match.groups()
            delta = timedelta(hours=int(hours), minutes=int(minutes))
            return timezone(-delta if sign == "-" else delta)
        raise ValueError(f"无法识别的时区: {tz!r}")
    raise TypeError(f"tz 必须是 None、字符串或 tzinfo，收到 {type(tz)!r}")


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    new_year, month_index = divmod(total, 12)
    return new_year, month_index + 1


def _add_months(dt: datetime, months: int) -> datetime:
    year, month = _shift_month(dt.year, dt.month, months)
    last_day = calendar.monthrange(year, month)[1]
    return dt.replace(year=year, month=month, day=min(dt.day, last_day))


def _parse_relative(text: str, now: datetime) -> dict | None:
    base = now.replace(second=0, microsecond=0)

    if _HALF_HOUR_RE.search(text):
        return _make_result(base + timedelta(minutes=30), "none", 0.9, False)

    if _VAGUE_SOON_RE.search(text) or any(word in text for word in _NOW_WORDS):
        if any(word in text for word in ("马上", "立刻", "这就")):
            return _make_result(base + timedelta(minutes=5), "none", 0.35, True)
        if any(word in text for word in ("稍等", "稍后")):
            return _make_result(base + timedelta(minutes=5), "none", 0.4, True)
        return _make_result(base + timedelta(minutes=10), "none", 0.45, True)

    match = _REL_NUM_RE.search(text)
    if match is None:
        return None
    prefix = match.group("prefix")
    suffix = match.group("suffix")
    if prefix is None and suffix is None:
        return None

    amount = int(match.group("n"))
    unit = match.group("unit")
    if unit in ("分钟", "分"):
        delta = timedelta(minutes=amount)
    elif unit in ("小时", "钟头"):
        delta = timedelta(hours=amount)
    elif unit == "天":
        delta = timedelta(days=amount)
    else:
        delta = timedelta(weeks=amount)

    if suffix is None:
        confidence = 0.6
        need_confirm = True
    elif prefix == "过":
        confidence = 0.7
        need_confirm = True
    else:
        confidence = 0.92
        need_confirm = False
    return _make_result(base + delta, "none", confidence, need_confirm)


def _parse_date(text: str, today: date) -> _DateInfo:
    info = _DateInfo()

    full = _FULL_DATE_RE.search(text)
    if full is not None:
        info.matched = True
        month = int(full.group("month"))
        day = int(full.group("day"))
        info.monthday = day
        year_text = full.group("year")
        year = int(year_text) if year_text else today.year
        value = _safe_date(year, month, day)
        if value is None:
            info.invalid = True
            return info
        if year_text is None:
            if value < today:
                value = _safe_date(year + 1, month, day)
                if value is None:
                    info.invalid = True
                    return info
                info.confidence = 0.8
            else:
                info.confidence = 0.9
        else:
            info.confidence = 0.98
            if value < today:
                info.confidence = 0.7
                info.need_confirm = True
        info.value = value
        return info

    weekday = _WEEKDAY_RE.search(text)
    if weekday is not None:
        info.matched = True
        info.weekday = _WEEKDAY_INDEX[weekday.group("day")]
        prefix = weekday.group("prefix")
        if prefix == "下下":
            weeks = 2
        elif prefix in ("下个", "下"):
            weeks = 1
        elif prefix in ("这个", "这", "本"):
            weeks = 0
        elif prefix in ("上个", "上"):
            weeks = -1
        else:
            weeks = 0

        monday = today - timedelta(days=today.weekday())
        value = monday + timedelta(weeks=weeks) + timedelta(days=info.weekday)

        if prefix is None:
            if value < today:
                value += timedelta(weeks=1)
                info.confidence = 0.85
            else:
                info.confidence = 0.9
        elif weeks == 0:
            info.confidence = 0.95
            if value < today:
                info.confidence = 0.6
                info.need_confirm = True
        elif weeks < 0:
            info.confidence = 0.5
            info.need_confirm = True
        else:
            info.confidence = 0.98
        info.value = value
        return info

    rel_day = _REL_DAY_RE.search(text)
    if rel_day is not None:
        info.matched = True
        info.value = today + timedelta(days=_REL_DAY_OFFSETS[rel_day.group(1)])
        info.confidence = 1.0
        if info.value < today:
            info.confidence = 0.55
            info.need_confirm = True
        return info

    month_day = _MONTH_DAY_RE.search(text)
    if month_day is not None:
        day = int(month_day.group("day"))
        if day < 1 or day > 31:
            info.invalid = True
            return info
        info.matched = True
        info.monthday = day
        prefix = month_day.group("prefix")
        year, month = today.year, today.month
        if prefix in ("下个月", "下月"):
            year, month = _shift_month(year, month, 1)

        value = _safe_date(year, month, day)
        if value is None:
            info.invalid = True
            return info

        if prefix is None:
            if value < today:
                year, month = _shift_month(year, month, 1)
                value = _safe_date(year, month, day)
                if value is None:
                    info.invalid = True
                    return info
                info.confidence = 0.8
            else:
                info.confidence = 0.85
        elif prefix in ("这个月", "这月", "本月"):
            info.confidence = 0.9
            if value < today:
                info.confidence = 0.6
                info.need_confirm = True
        else:
            info.confidence = 0.98
        info.value = value
        return info

    if "周末" in text:
        info.matched = True
        days_ahead = (5 - today.weekday()) % 7
        info.value = today + timedelta(days=days_ahead)
        info.confidence = 0.7
        info.need_confirm = True
        return info

    return info


def _apply_period(hour: int, period: str | None) -> tuple[int, int, bool, bool]:
    if period is None:
        return hour, 0, (1 <= hour <= 6), False

    needs_confirm = False
    if period == "凌晨":
        if hour == 12:
            return 0, 0, True, False
        if 0 <= hour <= 11:
            return hour, 0, needs_confirm, False
        return hour, 0, False, True

    if period in ("清晨", "早晨", "早上", "清早", "上午"):
        if 0 <= hour <= 12:
            return hour, 0, needs_confirm, False
        return hour, 0, False, True

    if period == "中午":
        if hour == 12:
            return 12, 0, needs_confirm, False
        if 1 <= hour <= 6:
            return hour + 12, 0, needs_confirm, False
        if hour == 0:
            return 0, 0, needs_confirm, False
        return hour, 0, False, True

    if period in ("午后", "下午", "傍晚", "黄昏"):
        if hour == 12:
            return 12, 0, needs_confirm, False
        if 1 <= hour <= 11:
            return hour + 12, 0, needs_confirm, False
        return hour, 0, False, True

    if period in ("晚上", "晚间"):
        if hour == 12:
            return 0, 1, needs_confirm, False
        if 6 <= hour <= 11:
            return hour + 12, 0, needs_confirm, False
        if 1 <= hour <= 5:
            return hour, 1, True, False
        return hour, 0, False, True

    if period in ("夜里", "夜晚", "深夜"):
        if hour == 12:
            return 0, 1, needs_confirm, False
        if 6 <= hour <= 11:
            return hour + 12, 0, needs_confirm, False
        if 1 <= hour <= 5:
            return hour, 1, True, False
        return hour, 0, False, True

    if period == "半夜":
        if hour == 12:
            return 0, 1, needs_confirm, False
        if 1 <= hour <= 5:
            return hour, 0, True, False
        return hour, 0, False, True

    return hour, 0, False, True


def _parse_time_of_day(text: str) -> _TimeInfo:
    info = _TimeInfo()

    match = _TIME_RE.search(text)
    if match is None:
        solo = _SOLO_PERIOD_RE.search(text)
        if solo is not None:
            info.explicit = True
            if solo.group(1) in ("中午", "正午"):
                info.hour = 12
                info.confidence = 0.8
            else:
                info.hour = 0
                info.confidence = 0.6
                info.need_confirm = True
        return info

    if match.group("h1") is not None:
        hour = int(match.group("h1"))
        minute = int(match.group("m1"))
    else:
        hour_text = match.group("h2") if match.group("h2") is not None else match.group("h3")
        hour = int(hour_text)
        minute = 0
        if match.group("half") is not None:
            minute = 30
        elif match.group("quarter") is not None:
            minute = 15 if match.group("quarter") == "一刻" else 45
        elif match.group("m2") is not None:
            minute = int(match.group("m2"))
        elif match.group("m3") is not None:
            minute = int(match.group("m3"))

    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        info.invalid = True
        return info

    period = match.group("period")
    adjusted_hour, day_shift, ambiguous, invalid = _apply_period(hour, period)
    if invalid or adjusted_hour < 0 or adjusted_hour > 23:
        info.invalid = True
        return info

    info.explicit = True
    info.hour = adjusted_hour
    info.minute = minute
    info.day_shift = day_shift
    info.need_confirm = ambiguous
    if period is None:
        info.confidence = 0.65 if ambiguous else 0.9
    else:
        info.confidence = 0.75 if ambiguous else 0.98
    return info


def _advance_repeat(dt: datetime, now: datetime, repeat: str) -> datetime:
    if repeat == "daily":
        return dt + timedelta(days=1)
    if repeat == "weekly":
        return dt + timedelta(weeks=1)
    if repeat == "monthly":
        for _ in range(24):
            if dt > now:
                break
            dt = _add_months(dt, 1)
        return dt
    if repeat == "yearly":
        for _ in range(12):
            if dt > now:
                break
            dt = _add_months(dt, 12)
        return dt
    if repeat == "weekdays":
        for _ in range(14):
            if dt > now and dt.weekday() < 5:
                break
            dt += timedelta(days=1)
        return dt
    if repeat == "weekends":
        for _ in range(14):
            if dt > now and dt.weekday() >= 5:
                break
            dt += timedelta(days=1)
        return dt
    return dt


def _detect_repeat(text: str, date_info: _DateInfo) -> tuple[str, float, bool]:
    for pattern, name in _REPEAT_RULES:
        if pattern.search(text) is None:
            continue
        vague = False
        factor = 1.0
        if name == "weekly":
            vague = date_info.weekday is None
            factor = 1.0 if not vague else 0.8
        elif name in ("monthly", "yearly"):
            vague = date_info.monthday is None
            factor = 1.0 if not vague else 0.8
        elif name in ("weekdays", "weekends"):
            factor = 0.95
        return name, factor, vague
    return "none", 1.0, False


def _parse_time_core(utterance: str, now: datetime, tz: tzinfo | str | None = None) -> dict:
    """解析中文口语时间。

    参数:
        utterance: 用户原话，例如“每天早上八点”“下午三点半”“下周三”“一会儿”。
        now: 当前时间。naive datetime 会被视为 tz 时区的本地时间。
        tz: 时区，可为 ZoneInfo、datetime.timezone 或 Asia/Shanghai 之类的字符串。
    """
    if not isinstance(now, datetime):
        raise TypeError("now 必须是 datetime 对象")

    local_tz = _resolve_tz(tz) if tz is not None else (now.tzinfo or _DEFAULT_TZ)
    local_now = now.astimezone(local_tz) if now.tzinfo is not None else now.replace(tzinfo=local_tz)

    text = _normalize(utterance)
    if not text:
        return _empty_result()

    relative = _parse_relative(text, local_now)
    if relative is not None:
        return relative

    date_info = _parse_date(text, local_now.date())
    if date_info.invalid:
        return _empty_result()

    time_info = _parse_time_of_day(text)
    if time_info.invalid:
        return _empty_result()

    if not date_info.matched and not time_info.explicit:
        return _empty_result()

    implicit_date = date_info.value is None
    base_date = local_now.date() if implicit_date else date_info.value

    need_confirm = date_info.need_confirm or time_info.need_confirm
    confidence = date_info.confidence if date_info.matched else 1.0

    if time_info.explicit:
        hour = time_info.hour
        minute = time_info.minute
        base_date += timedelta(days=time_info.day_shift)
        confidence = min(confidence, time_info.confidence)
    else:
        hour, minute = 9, 0
        need_confirm = True
        confidence = min(confidence, 0.55)

    candidate = datetime.combine(base_date, dt_time(hour, minute), tzinfo=local_tz)

    repeat, repeat_factor, repeat_vague = _detect_repeat(text, date_info)
    if repeat != "none":
        confidence *= repeat_factor
        if repeat_vague:
            need_confirm = True
        if candidate <= local_now:
            candidate = _advance_repeat(candidate, local_now, repeat)
        if candidate <= local_now:
            return _empty_result()
    elif candidate <= local_now:
        if implicit_date:
            candidate += timedelta(days=1)
        else:
            need_confirm = True
            confidence *= 0.7

    return _make_result(candidate, repeat, confidence, need_confirm)

# ---------------------------------------------------------------------------
# raw_span：把原话里那段「时间表达」原样切出来
#
# 为什么要它：后端拿到的 parsed 是一个 ISO 时间，但老人在屏幕上更容易确认
# 「您说的是这个『后天下午三点半』对吧」——原话片段比 ISO 串好懂。
# 前端也能用它做高亮。解析失败时给空串，不给半截无意义的碎片。
# ---------------------------------------------------------------------------

_SPAN_PATTERNS = (
    r"大后天|后天|明天|今天|昨天|前天",
    r"下下?周[一二三四五六日天]|本周[一二三四五六日天]|这周[一二三四五六日天]"
    r"|周[一二三四五六日天]|星期[一二三四五六日天]",
    r"下个?月|这个?月|本月",
    r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]",
    r"\d{1,2}\s*[日号]",
    r"每(?:天|日|周[一二三四五六日天]?|个?月\d{0,2}[日号]?)",
    r"早上|早晨|上午|中午|下午|傍晚|晚上|夜里|凌晨",
    r"\d{1,2}\s*[:：]\s*\d{1,2}",
    r"[\d一二三四五六七八九十]{1,3}\s*点(?:\s*(?:半|一刻|三刻|[\d一二三四五六七八九十]{1,3}\s*分))?",
    r"[\d一二三四五六七八九十两]{1,3}\s*(?:个)?半?小时(?:以)?后?",
    r"[\d一二三四五六七八九十两]{1,3}\s*分钟(?:以)?后?",
    r"一会儿|待会儿|过会儿|过一会|晚点|回头|马上|这就",
)

_SPAN_RE = re.compile("|".join(f"(?:{p})" for p in _SPAN_PATTERNS))


def _extract_span(utterance: str) -> str:
    """返回原话中覆盖范围最长的一段连续时间表达；没有则返回空串。

    「后天下午三点半提醒我吃药」里的时间被拆成「后天」「下午」「三点半」三段命中，
    相邻的必须拼回去，否则前端只能拿到「三点半」，丢了日期。
    """
    if not isinstance(utterance, str) or not utterance:
        return ""
    spans: list[list[int]] = []
    for m in _SPAN_RE.finditer(utterance):
        if spans and m.start() <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], m.end())
        else:
            spans.append([m.start(), m.end()])
    if not spans:
        return ""
    best = max(spans, key=lambda s: s[1] - s[0])
    return utterance[best[0]:best[1]].strip()


def parse_time(utterance: str, now: datetime, tz: tzinfo | str | None = None) -> dict:
    """解析中文口语时间。返回值比 _parse_time_core 多一个 raw_span 字段：

        {
            "parsed": ISO 8601 时间字符串或 None,
            "repeat": "none" | "daily" | "weekly" | "monthly" | "yearly" | "weekdays" | "weekends",
            "confidence": 0.0-1.0,
            "need_confirm": bool,
            "raw_span": 原话里的时间片段，如「后天下午三点半」；未解析出时间时为 "",
        }
    """
    result = _parse_time_core(utterance, now, tz)
    result["raw_span"] = _extract_span(utterance) if result.get("parsed") else ""
    return result
