"""从老人原话中抽取血压、血糖并做异常分级。

本模块只使用 Python 标准库。判定阈值参照：
- 《中国高血压防治指南》：<120/80 mmHg 为正常；120-159/80-99 mmHg 属正常高值
  或 1 级高血压，需要关注；≥160/100 mmHg 为 2 级高血压；≥180/110 mmHg 为
  3 级高血压，应立即就医。80 岁及以上高龄老人收缩压 <150 mmHg 可视为可接受。
- 《中国2型糖尿病防治指南》：空腹血糖 <6.1 mmol/L 正常，6.1-6.9 mmol/L 为空腹
  血糖受损，≥7.0 mmol/L 达到糖尿病诊断切点；餐后 2 小时血糖 <7.8 mmol/L 正常，
  7.8-11.0 mmol/L 为糖耐量异常，≥11.1 mmol/L 达到糖尿病诊断切点；<3.9 mmol/L
  为低血糖。

抽取不到具体数值时，按“不猜”原则返回 unknown、values={}、need_confirm=True。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = ["extract_vitals"]

_UNITS = {"bp": "mmHg", "glucose": "mmol/L"}

_CN_CLASS = "零〇一二三四五六七八九十百两"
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

# 数值片段：阿拉伯小数、中文小数、带百/十的中文整数、纯阿拉伯整数、中文整数。
_NUM_PAT = (
    r"(?:\d+\.\d+"
    rf"|[{_CN_CLASS}\d]+点[{_CN_CLASS}\d]+"
    rf"|[{_CN_CLASS}\d]*[百十][{_CN_CLASS}\d]*"
    r"|\d+"
    rf"|[{_CN_CLASS}]+)"
)
_NUM_TOKEN_RE = re.compile(_NUM_PAT)
_PAIR_RE = re.compile(rf"(?P<a>{_NUM_PAT})\s*(?:/|、|的)\s*(?P<b>{_NUM_PAT})")

# 连读血压：一百三八十六 = 138/86；一百三十八十六 也按 138/86 处理。
_CONSEC_RE = re.compile(
    r"[一二三四五六七八九]百[一二三四五六七八九]{2}十[一二三四五六七八九]"
    r"|[一二三四五六七八九]百[一二三四五六七八九]十[一二三四五六七八九]十[一二三四五六七八九]"
)

_BP_HINT_RE = re.compile(r"血压|高压|低压|收缩压|舒张压|上压|下压")
_GLUCOSE_HINT_RE = re.compile(r"血糖|空腹|餐后|饭后|个点|低血糖")
_SYS_KEY_RE = re.compile(r"高压|收缩压|上压")
_DIA_KEY_RE = re.compile(r"低压|舒张压|下压")
_BP_WORD_RE = re.compile(r"血压")
_POST_RE = re.compile(r"餐后|饭后|吃完")
_FAST_RE = re.compile(r"空腹|饭前|未进食|没吃饭")

# 先屏蔽日期、年龄、时刻、时长，避免把 11、7、8、82 当成血压/血糖值。
# 硬规则 3：日期和时刻里的数字不能参与指标抽取。
_MASK_PATTERNS = (
    re.compile(r"\d{4}年\d{1,2}月\d{1,2}[日号]?"),
    re.compile(r"\d{1,2}月\d{1,2}[日号]?"),
    re.compile(r"\d{1,2}[日号]"),
    re.compile(r"[一二三四五六七八九十]{1,4}月[一二三四五六七八九十\d]{1,3}[日号]?"),
    re.compile(r"[一二三四五六七八九十]{1,4}[日号]"),
    re.compile(r"\d{1,3}岁"),
    re.compile(r"[一二三四五六七八九十百两]{1,4}岁"),
    re.compile(r"\d{1,2}:\d{2}"),
    re.compile(r"\d{1,2}点(?:半|\d{1,2}分|整)?(?![\d零〇一二三四五六七八九])"),
    re.compile(
        r"[一二三四五六七八九十]{1,3}点"
        r"(?:半|[一二三四五六七八九十\d]{1,3}分|整)?"
        r"(?![\d零〇一二三四五六七八九])"
    ),
    re.compile(r"(?:\d{1,2}|[一二两三四五六七八九十]{1,3})(?:个)?(?:小时|分钟)"),
)

# measured_at 只取原话中的时间描述，优先日期、相对日期，再看餐后时长和空腹。
_MEASURED_PATTERNS = (
    re.compile(
        r"(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]?"
        r"(?:(?:凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里))?"
        r"(?:\d{1,2}点(?:\d{1,2}分|半)?)?"
    ),
    re.compile(
        r"[一二三四五六七八九十]{1,4}月[一二三四五六七八九十\d]{1,3}[日号]?"
        r"(?:(?:凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里))?"
        r"(?:[一二三四五六七八九十]{1,3}点(?:半|[一二三四五六七八九十\d]{1,3}分)?)?"
    ),
    re.compile(
        r"(?:今天|昨天|前天|明天|今早|明早|昨晚|今晚)"
        r"(?:(?:凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里))?"
        r"(?:\d{1,2}点(?:\d{1,2}分|半)?"
        r"|[一二三四五六七八九十]{1,3}点(?:半|[一二三四五六七八九十\d]{1,3}分)?)?"
    ),
    re.compile(r"(?:餐后|饭后)(?:两|二|\d{1,2})?(?:个)?小时"),
    re.compile(
        r"(?:凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里)"
        r"(?:\d{1,2}点(?:\d{1,2}分|半)?"
        r"|[一二三四五六七八九十]{1,3}点(?:半|[一二三四五六七八九十\d]{1,3}分)?)?"
    ),
    re.compile(r"\d{1,2}点(?:半|\d{1,2}分)?(?![\d零〇一二三四五六七八九])"),
    re.compile(r"空腹|饭前"),
)

_AGE_PATTERNS = (
    re.compile(r"(\d{1,3})岁"),
    re.compile(r"([一二三四五六七八九十百两]{1,4})岁"),
    re.compile(r"今年(\d{1,3})(?!\d)"),
)

_MISSING_DIASTOLIC = "缺少舒张压（低压），建议补测"
_MISSING_SYSTOLIC = "缺少收缩压（高压），建议补测"


@dataclass
class _Token:
    start: int
    end: int
    raw: str
    value: float


@dataclass
class _Candidate:
    metric: str
    values: dict
    raw_span: str
    confidence: float
    need_confirm: bool
    note: str | None = None
    context: str | None = None


def _normalize(text: str) -> str:
    if not isinstance(text, str):
        return ""
    text = text.translate(
        str.maketrans("０１２３４５６７８９", "0123456789")
    )
    return (
        text.replace("：", ":")
        .replace("／", "/")
        .replace("．", ".")
        .replace("　", " ")
    )


def _cn_number(text: str) -> int | None:
    """解析中文/阿拉伯混合整数，支持「一百三十八」「一百六」「九十五」。"""
    if not isinstance(text, str):
        return None
    s = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    s = re.sub(r"\s+", "", s).replace("两", "二").replace("〇", "零")
    if not s:
        return None
    if s.isdigit():
        return int(s)

    valid = set("0123456789零一二三四五六七八九十百")
    if any(ch not in valid for ch in s):
        return None

    tokens = re.findall(r"\d+|[零一二三四五六七八九]+|[百十]", s)
    if "".join(tokens) != s:
        return None
    if s.count("十") > 1:
        return None

    total = 0
    pending: int | None = None
    zero_flag = False
    hundred_seen = False
    ten_seen = False

    for token in tokens:
        if token == "百":
            if hundred_seen:
                return None
            total += (pending if pending is not None else 1) * 100
            pending = None
            hundred_seen = True
            zero_flag = False
        elif token == "十":
            if ten_seen:
                return None
            ten_seen = True
            if pending is not None and pending >= 10:
                return None
            total += (pending if pending is not None else 1) * 10
            pending = None
        else:
            if token.isdigit():
                value = int(token)
                token_zero = False
            else:
                token_zero = "零" in token
                value = int("".join(str(_CN_DIGITS[ch]) for ch in token))
            if pending is None:
                pending = value
            else:
                pending = int(f"{pending}{value}")
            zero_flag = zero_flag or token_zero

    if pending is not None:
        if hundred_seen and zero_flag:
            total += pending
        elif hundred_seen and not ten_seen and pending < 10:
            # 口语「一百六」=160，「一百三」=130；「一百六十八」仍按常规读法。
            total += pending * 10
        else:
            total += pending
    return total


def _parse_number(text: str) -> float | None:
    s = _normalize(text)
    if not s:
        return None
    if "." in s:
        try:
            return float(s)
        except ValueError:
            return None
    if "点" in s:
        left, _, right = s.partition("点")
        if "点" in right or not right:
            return None
        left_value = 0 if not left else _cn_number(left)
        if left_value is None:
            return None
        digits: list[str] = []
        for ch in right:
            if ch.isdigit():
                digits.append(ch)
            elif ch in _CN_DIGITS:
                digits.append(str(_CN_DIGITS[ch]))
            else:
                return None
        if not digits:
            return None
        right_text = "".join(digits)
        return left_value + int(right_text) / (10 ** len(right_text))
    value = _cn_number(s)
    return float(value) if value is not None else None


def _iter_tokens(text: str):
    for match in _NUM_TOKEN_RE.finditer(text):
        value = _parse_number(match.group(0))
        if value is not None:
            yield _Token(match.start(), match.end(), match.group(0), value)


def _valid_int(value: float | None, low: int, high: int) -> int | None:
    if value is None:
        return None
    if not float(value).is_integer():
        return None
    number = int(value)
    if low <= number <= high:
        return number
    return None


def _mask_non_vitals(text: str) -> str:
    chars = list(text)
    for pattern in _MASK_PATTERNS:
        for match in pattern.finditer(text):
            for index in range(match.start(), match.end()):
                chars[index] = " "
    return "".join(chars)


def _extract_measured_at(text: str, original: str) -> str | None:
    for pattern in _MEASURED_PATTERNS:
        match = pattern.search(text)
        if match is not None:
            return original[match.start() : match.end()].strip()
    return None


def _extract_age(text: str) -> int | None:
    for pattern in _AGE_PATTERNS:
        match = pattern.search(text)
        if match is None:
            continue
        raw = match.group(1)
        if raw.isdigit():
            return int(raw)
        value = _cn_number(raw)
        if value is not None:
            return value
    return None


def _parse_consecutive_bp(raw: str) -> tuple[int, int] | None:
    s = raw.replace("两", "二")
    match = re.fullmatch(
        r"([一二三四五六七八九])百([一二三四五六七八九]{2})十([一二三四五六七八九])",
        s,
    )
    if match is not None:
        leading = _CN_DIGITS[match.group(1)]
        middle = "".join(str(_CN_DIGITS[ch]) for ch in match.group(2))
        last = _CN_DIGITS[match.group(3)]
        first = leading * 100 + int(middle)
        second = int(middle[-1]) * 10 + last
        return first, second

    match = re.fullmatch(
        r"([一二三四五六七八九])百([一二三四五六七八九])十"
        r"([一二三四五六七八九])十([一二三四五六七八九])",
        s,
    )
    if match is not None:
        leading = _CN_DIGITS[match.group(1)]
        tens = _CN_DIGITS[match.group(2)]
        shared = _CN_DIGITS[match.group(3)]
        last = _CN_DIGITS[match.group(4)]
        first = leading * 100 + tens * 10 + shared
        second = shared * 10 + last
        return first, second
    return None


def _segment_end(text: str, after: int) -> int:
    positions: list[int] = []
    for pattern in (_SYS_KEY_RE, _DIA_KEY_RE, _GLUCOSE_HINT_RE):
        for match in pattern.finditer(text):
            if match.start() > after:
                positions.append(match.start())
    return min(positions) if positions else len(text)


def _glucose_segment_end(text: str, after: int) -> int:
    positions = [
        match.start()
        for match in _BP_HINT_RE.finditer(text)
        if match.start() > after
    ]
    return min(positions) if positions else len(text)


def _first_token(tokens: list[_Token], start: int, end: int) -> _Token | None:
    for token in tokens:
        if token.start >= start and token.end <= end:
            return token
    return None


def _extract_bp(masked: str, original: str) -> _Candidate | None:
    # 先处理「一百三八十六」这类连读，两个读数共用一个“八”，不能按普通中文数字解析。
    consecutive = _CONSEC_RE.search(masked)
    if consecutive is not None:
        parsed = _parse_consecutive_bp(consecutive.group(0))
        if parsed is not None:
            systolic, diastolic = parsed
            if 50 <= systolic <= 300 and 30 <= diastolic <= 200 and systolic > diastolic:
                return _Candidate(
                    "bp",
                    {"systolic": systolic, "diastolic": diastolic},
                    original[consecutive.start() : consecutive.end()].strip(),
                    0.72,
                    True,
                )

    tokens = list(_iter_tokens(masked))
    systolic_value: int | None = None
    diastolic_value: int | None = None
    systolic_span: _Token | None = None
    diastolic_span: _Token | None = None
    systolic_start: int | None = None
    diastolic_start: int | None = None

    for match in _SYS_KEY_RE.finditer(masked):
        end = _segment_end(masked, match.end())
        token = _first_token(tokens, match.end(), end)
        if token is None:
            continue
        value = _valid_int(token.value, 50, 300)
        if value is not None:
            systolic_value = value
            systolic_span = token
            systolic_start = match.start()
            break

    for match in _DIA_KEY_RE.finditer(masked):
        end = _segment_end(masked, match.end())
        token = _first_token(tokens, match.end(), end)
        if token is None:
            continue
        value = _valid_int(token.value, 30, 200)
        if value is not None:
            diastolic_value = value
            diastolic_span = token
            diastolic_start = match.start()
            break

    if (
        systolic_value is not None
        and diastolic_value is not None
        and systolic_span is not None
        and diastolic_span is not None
        and systolic_start is not None
        and diastolic_start is not None
        and systolic_value > diastolic_value
    ):
        start = min(systolic_start, diastolic_start)
        end = max(systolic_span.end, diastolic_span.end)
        return _Candidate(
            "bp",
            {"systolic": systolic_value, "diastolic": diastolic_value},
            original[start:end].strip(),
            0.95,
            False,
        )

    pair = _PAIR_RE.search(masked)
    if pair is not None:
        first = _valid_int(_parse_number(pair.group("a")), 50, 300)
        second = _valid_int(_parse_number(pair.group("b")), 30, 200)
        if first is not None and second is not None and first > second:
            return _Candidate(
                "bp",
                {"systolic": first, "diastolic": second},
                original[pair.start() : pair.end()].strip(),
                0.9,
                False,
            )

    if systolic_value is not None and systolic_span is not None and systolic_start is not None:
        return _Candidate(
            "bp",
            {"systolic": systolic_value},
            original[systolic_start : systolic_span.end].strip(),
            0.85,
            True,
            note=_MISSING_DIASTOLIC,
        )

    if diastolic_value is not None and diastolic_span is not None and diastolic_start is not None:
        return _Candidate(
            "bp",
            {"diastolic": diastolic_value},
            original[diastolic_start : diastolic_span.end].strip(),
            0.85,
            True,
            note=_MISSING_SYSTOLIC,
        )

    for match in _BP_WORD_RE.finditer(masked):
        end = _segment_end(masked, match.end())
        token = _first_token(tokens, match.end(), end)
        if token is None:
            continue
        value = _valid_int(token.value, 50, 300)
        if value is not None:
            return _Candidate(
                "bp",
                {"systolic": value},
                original[match.start() : token.end].strip(),
                0.8,
                True,
                note=_MISSING_DIASTOLIC,
            )

    # 没有任何血压/血糖提示词时，50-300 的整数按收缩压理解，例如「11月7号量的138」。
    if _BP_HINT_RE.search(masked) is None and _GLUCOSE_HINT_RE.search(masked) is None:
        for token in tokens:
            value = _valid_int(token.value, 50, 300)
            if value is not None:
                return _Candidate(
                    "bp",
                    {"systolic": value},
                    original[token.start : token.end].strip(),
                    0.65,
                    True,
                    note=_MISSING_DIASTOLIC,
                )
    return None


def _extract_glucose(
    masked: str,
    original: str,
    force: bool,
) -> _Candidate | None:
    hints = list(_GLUCOSE_HINT_RE.finditer(masked))
    if not hints and not force:
        return None

    tokens = list(_iter_tokens(masked))
    value_token: _Token | None = None
    span_start: int | None = None

    for hint in hints:
        if hint.group(0) == "个点":
            previous = [token for token in tokens if token.end <= hint.start()]
            if previous:
                value_token = previous[-1]
                span_start = value_token.start
                break
            continue
        end = _glucose_segment_end(masked, hint.end())
        token = _first_token(tokens, hint.end(), end)
        if token is not None:
            value_token = token
            span_start = hint.start()
            break

    if value_token is None:
        for hint in hints:
            if hint.group(0) != "个点":
                continue
            previous = [token for token in tokens if token.end <= hint.start()]
            if previous:
                value_token = previous[-1]
                span_start = value_token.start
                break

    if value_token is None and force:
        for token in tokens:
            if 0.5 <= token.value <= 40:
                value_token = token
                span_start = token.start
                break

    if value_token is None:
        return None
    value = float(value_token.value)
    if not 0.5 <= value <= 40:
        return None

    post = _POST_RE.search(masked)
    fasting = _FAST_RE.search(masked)
    if post is not None and fasting is not None:
        context = "postprandial" if post.start() < fasting.start() else "fasting"
    elif post is not None:
        context = "postprandial"
    elif fasting is not None:
        context = "fasting"
    else:
        context = None

    span_end = value_token.end
    if masked[span_end : span_end + 2] == "个点":
        span_end += 2
    if span_start is None:
        span_start = value_token.start

    return _Candidate(
        "glucose",
        {"value": value},
        original[span_start:span_end].strip(),
        0.95 if context is not None else 0.78,
        context is None,
        context=context,
    )


def _grade_bp(
    values: dict,
    age: int | None,
    note: str | None,
    candidate_need_confirm: bool,
) -> tuple[str, str | None, bool]:
    systolic = values.get("systolic")
    diastolic = values.get("diastolic")
    level = "normal"
    reason: str | None = None

    # 依据《中国高血压防治指南》：80 岁及以上高龄老人收缩压 <150 mmHg 可接受。
    elderly_normal = (
        age is not None
        and age >= 80
        and systolic is not None
        and systolic < 150
        and (diastolic is None or diastolic < 90)
    )

    if not elderly_normal:
        if (systolic is not None and systolic >= 180) or (
            diastolic is not None and diastolic >= 110
        ):
            level = "danger"
            reason = (
                f"{_bp_text(systolic, diastolic)}，"
                "属 3 级高血压，立刻就医"
            )
        elif (systolic is not None and systolic >= 160) or (
            diastolic is not None and diastolic >= 100
        ):
            level = "danger"
            if systolic is not None and systolic >= 160:
                focus = f"收缩压 {systolic}"
            else:
                focus = f"舒张压 {diastolic}"
            reason = f"{focus}，属 2 级高血压，建议尽快就医"
        elif (systolic is not None and systolic >= 120) or (
            diastolic is not None and diastolic >= 80
        ):
            level = "attention"
            if systolic is not None and systolic >= 140:
                focus = f"收缩压 {systolic}"
                grade = "1 级高血压"
            elif diastolic is not None and diastolic >= 90:
                focus = f"舒张压 {diastolic}"
                grade = "1 级高血压"
            elif systolic is not None and systolic >= 120:
                focus = f"收缩压 {systolic}"
                grade = "正常高值"
            else:
                focus = f"舒张压 {diastolic}"
                grade = "正常高值"
            grade_prefix = " " if grade[0].isdigit() else ""
            reason = f"{focus}，属{grade_prefix}{grade}，建议关注"

    if note is not None:
        reason = f"{reason}；{note}" if reason else note
    need_confirm = candidate_need_confirm or note is not None
    return level, reason, need_confirm


def _bp_text(systolic: int | None, diastolic: int | None) -> str:
    if systolic is not None and diastolic is not None:
        return f"血压 {systolic}/{diastolic} mmHg"
    if systolic is not None:
        return f"收缩压 {systolic}"
    return f"舒张压 {diastolic}"


def _grade_glucose(
    value: float,
    context: str | None,
    candidate_need_confirm: bool,
) -> tuple[str, str | None, bool]:
    shown = f"{value:g}"
    level = "normal"
    reason: str | None = None

    # 低血糖优先，且不受 metric_type 限制（硬规则 4）。
    if value < 3.9:
        level = "danger"
        reason = f"血糖 {shown} mmol/L，存在低血糖风险，立即补充糖分并就医"
    elif context == "postprandial":
        # 依据《中国2型糖尿病防治指南》餐后 2 小时血糖分级。
        if value < 7.8:
            level = "normal"
        elif value < 11.1:
            level = "attention"
            reason = f"餐后血糖 {shown} mmol/L，高于正常，建议关注"
        else:
            level = "danger"
            reason = f"餐后血糖 {shown} mmol/L，明显升高，建议尽快就医"
    elif context == "fasting":
        # 依据《中国2型糖尿病防治指南》空腹血糖分级。
        if value < 6.1:
            level = "normal"
        elif value < 7.0:
            level = "attention"
            reason = f"空腹血糖 {shown} mmol/L，属空腹血糖受损，建议关注"
        else:
            level = "danger"
            reason = f"空腹血糖 {shown} mmol/L，达到糖尿病诊断标准，建议尽快就医"
    elif value < 7.0:
        # 未说明空腹/餐后时，先按危险切点 7.0 判断，临界区间不高抬为异常；
        # 同时 need_confirm=True，提示补问空腹/餐后状态后再复核。
        level = "normal"
    else:
        level = "danger"
        reason = f"血糖 {shown} mmol/L，明显升高，建议尽快就医（请确认空腹或餐后）"

    return level, reason, candidate_need_confirm


def _pick_auto(
    bp_candidate: _Candidate | None,
    glucose_candidate: _Candidate | None,
    bp_hint: re.Match | None,
    glucose_hint: re.Match | None,
) -> _Candidate | None:
    if bp_candidate is not None and glucose_candidate is not None:
        if bp_hint is not None and glucose_hint is not None:
            prefer_bp = bp_hint.start() <= glucose_hint.start()
        elif bp_hint is not None:
            prefer_bp = True
        elif glucose_hint is not None:
            prefer_bp = False
        else:
            prefer_bp = True
        return bp_candidate if prefer_bp else glucose_candidate
    if bp_candidate is not None:
        return bp_candidate
    if glucose_candidate is not None:
        return glucose_candidate
    return None


def _fallback_metric(
    metric_type: str | None,
    bp_hint: re.Match | None,
    glucose_hint: re.Match | None,
) -> str | None:
    if metric_type in ("bp", "glucose"):
        return metric_type
    if bp_hint is not None and glucose_hint is not None:
        return "bp" if bp_hint.start() <= glucose_hint.start() else "glucose"
    if bp_hint is not None:
        return "bp"
    if glucose_hint is not None:
        return "glucose"
    return None


def _unknown_result(metric: str | None, measured_at: str | None) -> dict:
    # 硬规则 1/5：没有抽到具体数值时不猜，返回 unknown。
    return {
        "metric": metric,
        "values": {},
        "unit": _UNITS.get(metric),
        "measured_at": measured_at,
        "level": "unknown",
        "is_abnormal": False,
        "abnormal_reason": None,
        "confidence": 0.3 if metric is not None else 0.2,
        "need_confirm": True,
        "raw_span": "",
    }


def extract_vitals(
    utterance: str,
    metric_type: str | None = None,
) -> dict:
    """从老人原话中抽取血压或血糖，并返回固定结构的分级结果。

    metric_type:
        "bp" 只按血压处理；"glucose" 只按血糖处理；None 自动判断。
    """
    if metric_type not in (None, "bp", "glucose"):
        raise ValueError("metric_type 只能是 None、'bp' 或 'glucose'")
    if not isinstance(utterance, str):
        utterance = ""

    text = _normalize(utterance)
    original = utterance
    measured_at = _extract_measured_at(text, original)
    masked = _mask_non_vitals(text)
    age = _extract_age(text)

    bp_hint = _BP_HINT_RE.search(masked)
    glucose_hint = _GLUCOSE_HINT_RE.search(masked)

    bp_candidate = (
        _extract_bp(masked, original) if metric_type in (None, "bp") else None
    )
    glucose_candidate = None
    if metric_type == "glucose" or glucose_hint is not None:
        glucose_candidate = _extract_glucose(
            masked,
            original,
            force=(metric_type == "glucose"),
        )

    selected: _Candidate | None = None

    # 硬规则 4：低血糖 <3.9 时，无论 metric_type 传什么，都优先返回血糖 danger。
    if (
        glucose_candidate is not None
        and glucose_candidate.values["value"] < 3.9
    ):
        selected = glucose_candidate
    elif metric_type == "glucose":
        selected = glucose_candidate
    elif metric_type == "bp":
        selected = bp_candidate
    else:
        selected = _pick_auto(bp_candidate, glucose_candidate, bp_hint, glucose_hint)

    if selected is None:
        return _unknown_result(
            _fallback_metric(metric_type, bp_hint, glucose_hint),
            measured_at,
        )

    if selected.metric == "bp":
        level, reason, need_confirm = _grade_bp(
            selected.values,
            age,
            selected.note,
            selected.need_confirm,
        )
        unit = _UNITS["bp"]
    else:
        level, reason, need_confirm = _grade_glucose(
            selected.values["value"],
            selected.context,
            selected.need_confirm,
        )
        unit = _UNITS["glucose"]

    return {
        "metric": selected.metric,
        "values": dict(selected.values),
        "unit": unit,
        "measured_at": measured_at,
        "level": level,
        "is_abnormal": level in ("attention", "danger"),
        "abnormal_reason": reason,
        "confidence": round(selected.confidence, 2),
        "need_confirm": need_confirm,
        "raw_span": selected.raw_span,
    }