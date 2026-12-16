"""把后端或大模型的原始回复改写成适合老人阅读、收听的两份文本。

本模块对应需求文档里的这些要求：
- 屏幕文本 final_text 可以保留少量结构，但要去掉 markdown、列表符号；
- 播报文本 speak_text 必须是纯口语：无英文、无链接、无表情、无括号注释；
- 每句话不超过 20 字，长句先按逗号断开，实在断不开就按长度切开并补句号；
- 所有称呼统一用「您」，不拿「他/她」指代陌生人；
- 药、缴费、医院、急诊、120、110、验证码等事务性内容一律走严谨说法，
  不允许小精灵卖萌，这条是硬规则 transactional_guard。

只使用 Python 标准库。LLM 只是可选加速层：没有密钥、超时或返回格式不对时
一律退回纯规则模式，绝不把异常抛给调用方。
"""

from __future__ import annotations

import json
import os
import re
import urllib.request

import maas

__all__ = ["style_reply", "style_post"]

# 事务性关键词：命中后无论 role 是什么，都走严谨模板（硬规则）。
_TRANSACTIONAL_WORDS = (
    "药",
    "吃药",
    "服药",
    "缴费",
    "缴费金额",
    "元",
    "挂号",
    "医院",
    "急诊",
    "120",
    "110",
    "报警",
    "转账",
    "密码",
    "验证码",
)

# 书面语替换表：长句先换，避免「监测」先把长句拆坏。
_WRITTEN_REPLACEMENTS = (
    ("建议您及时监测血压变化", "您量一下血压"),
    ("请遵医嘱", "按大夫说的吃药"),
    ("如有不适请及时就医", "要是难受就赶紧去医院"),
    ("血压水平偏高", "血压有点高"),
    ("立即", "马上"),
    ("服用", "吃"),
    ("监测", "量一量"),
    ("摄入", "吃"),
    ("避免", "别"),
    ("注意事项", "要注意的事"),
    ("是否需要", "要不要"),
    ("请确认", "您看对不对"),
)

_CN_DIGITS = ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九")

_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL_RE = re.compile(r"(?:https?://|ftp://|www\.)[^\s，。；、）)]+", re.IGNORECASE)
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\U00002B00-\U00002BFF"
    "\uFE0F\u200D\u20E3"
    "]"
)
_BP_SPEECH_RE = re.compile(
    r"(?:高血压|血压|高压|上压|低压|下压|收缩压|舒张压)"
    r"\s*(\d{2,3})\s*/\s*(\d{2,3})"
)
_BP_PAIR_RE = re.compile(r"(?<!\d)(\d{2,3})\s*/\s*(\d{2,3})(?!\d)")
_TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_FREQ_DAY_RE = re.compile(r"每(?:日|天)\s*(\d{1,2})\s*次")
_COUNT_RE = re.compile(r"(?<!\d)(\d{1,3})\s*次")
_DAYS_RE = re.compile(r"(?<!\d)(\d{1,3})\s*天\s*(?:之)?\s*内")
# 「一百六时」跟在数字读法后面，把孤零零的「时」补成「的时候」。
# 后面是 间/候/辰 的不能动，「时间」「时候」本身是词。
_BARE_SHI_RE = re.compile(r"(?<=[一二三四五六七八九十百零两])\s*时(?![间候辰])")
_NUMBER_RE = re.compile(r"\d+")


def _add_rule(rules: list[str], name: str) -> None:
    if name not in rules:
        rules.append(name)


def _int_to_cn(number: int, use_liang: bool = False) -> str:
    """整数转中文口语；血压 160 读「一百六」，2 次读「两次」。"""
    if number < 0:
        return str(number)
    if number < 10:
        if use_liang and number == 2:
            return "两"
        return _CN_DIGITS[number]
    if number < 20:
        return "十" + (_CN_DIGITS[number % 10] if number % 10 else "")
    if number < 100:
        tens, ones = divmod(number, 10)
        return _CN_DIGITS[tens] + "十" + (_CN_DIGITS[ones] if ones else "")
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        if rest == 0:
            return _CN_DIGITS[hundreds] + "百"
        if rest < 10:
            return _CN_DIGITS[hundreds] + "百零" + _CN_DIGITS[rest]
        tens, ones = divmod(rest, 10)
        if ones == 0:
            # 生活里 160 常说「一百六」，不是「一百六十」。
            return _CN_DIGITS[hundreds] + "百" + _CN_DIGITS[tens]
        return (
            _CN_DIGITS[hundreds]
            + "百"
            + _CN_DIGITS[tens]
            + "十"
            + _CN_DIGITS[ones]
        )
    return str(number)


def _strip_markdown_links(text: str) -> tuple[str, bool]:
    """规则 1：`[文字](链接)` 只留文字。"""
    new_text, count = _LINK_RE.subn(r"\1", text)
    return new_text, count > 0


def _strip_markdown_markers(text: str) -> tuple[str, bool]:
    """规则 1：去掉 ** __ ## ### - * ` 这些 markdown 记号。"""
    changed = bool(re.search(r"[*_`#]", text)) or bool(
        re.search(r"(?m)^\s*[-+]\s+", text)
    )
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*[-+]\s+", "", text)
    text = text.replace("*", "").replace("_", "").replace("`", "")
    text = text.replace("#", "")
    return text, changed


def _strip_list_markers(text: str) -> tuple[str, bool]:
    """规则 2：去掉「1. 」「2、」「• 」「· 」等列表编号与符号。"""
    changed = False

    new_text, count = re.subn(
        r"(?m)^\s*(?:\d{1,2}[.、)）]|[•·])\s*",
        "",
        text,
    )
    changed = changed or count > 0
    text = new_text

    new_text, count = re.subn(r"[•·]\s*", "", text)
    changed = changed or count > 0
    text = new_text

    new_text, count = re.subn(r"(?<=\s)\d{1,2}[.、)）]\s+", "", text)
    changed = changed or count > 0
    text = new_text

    # 「2、」这种编号在任何位置都可以安全去掉，不会和血压数字冲突。
    new_text, count = re.subn(r"(?<!\d)\d{1,2}、\s*", "", text)
    changed = changed or count > 0
    text = new_text

    new_text, count = re.subn(r"(?m)^\s*-\s+", "", text)
    changed = changed or count > 0
    return new_text, changed


def _strip_parentheses(text: str) -> tuple[str, bool]:
    """规则 3：删掉（）和()里的整段注释，例如「血压高（昨天量的）」。"""
    changed = False
    for _ in range(3):
        new_text = re.sub(r"（[^（）]*）|\([^()]*\)", "", text)
        if new_text == text:
            break
        changed = True
        text = new_text
    return text, changed


def _strip_urls(text: str) -> tuple[str, bool]:
    """规则 4：删掉网址，保留正常中文和数字。"""
    new_text, count = _URL_RE.subn("", text)
    return new_text, count > 0


def _strip_emoji(text: str) -> tuple[str, bool]:
    """规则 4：删掉 emoji。老人听播报时，表情符号没有任何意义。"""
    new_text, count = _EMOJI_RE.subn("", text)
    return new_text, count > 0


def _strip_english(text: str) -> tuple[str, bool]:
    """规则 4：删掉英文单词，但 120、110、160 这类阿拉伯数字必须保留。"""
    new_text, count = re.subn(r"[A-Za-z]+", "", text)
    return new_text, count > 0


def _clean_spaces(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    return text.strip()


def _apply_written_replacements(text: str) -> tuple[str, bool]:
    """书面语替换表同时作用于 final_text 和 speak_text。"""
    changed = False
    for old, new in _WRITTEN_REPLACEMENTS:
        if old in text:
            text = text.replace(old, new)
            changed = True
    return text, changed


def _neutralize_gender(text: str) -> tuple[str, bool]:
    """主 AI 不用「他/她」指代陌生人；换成「对方」「大家」。"""
    before = text
    text = text.replace("他/她", "对方")
    text = text.replace("他们", "大家")
    text = text.replace("她们", "大家")
    text = text.replace("她", "对方")
    text = re.sub(r"(?<!其)他", "对方", text)
    return text, text != before


def _apply_address(
    text: str,
    role: str,
    pref: dict,
    transactional: bool,
) -> tuple[str, bool]:
    """main 一律称「您」；elf 可用 pref.address，但默认也用「您」。"""
    address = "您"
    if role == "elf" and not transactional:
        raw_address = pref.get("address")
        if isinstance(raw_address, str) and raw_address.strip():
            address = raw_address.strip()
            if address == "你":
                address = "您"

    before = text
    if address == "您":
        text = text.replace("你们", "您").replace("你", "您")
    else:
        text = text.replace("你们", address).replace("你", address)
        text = text.replace("您", address)
    return text, text != before


_ELF_BLOCK = "了的地得吧啊嘛哦么"


def _elf_warmth(text: str) -> tuple[str, bool]:
    """elf 语气：至少带一个「咱们」或「呀」，但不卖萌、不堆感叹号。

    2026-11-18 修：「呀」不能紧跟在「呢」后面。老写法把「我在呢，您慢慢说。」
    变成「我在呢呀，您慢慢说。」——两个句末语气词叠在一起，是病句。
    现在的规则：前一个字是「呢」就把「呢」换成「呀」（我在呀），
    其余情况照旧插在标点前（我记着了呀）。
    """
    if not text or "咱们" in text or "呀" in text:
        return text, False
    for mark in ("，", "。", "？", "！", "?", "!"):
        index = text.find(mark)
        if index <= 0:
            continue
        if text[index - 1] == "呢":
            return text[:index - 1] + "呀" + text[index:], True
        return text[:index] + "呀" + text[index:], True
    if text.endswith("呢"):
        return text[:-1] + "呀", True
    return text + "呀", True


def _de_elfify(text: str) -> str:
    """事务性内容禁活泼化：去掉「咱们」「呀」等口语尾巴。"""
    return text.replace("咱们", "我们").replace("呀", "").replace("啦", "")


def _normalize_punctuation(text: str, for_speech: bool) -> tuple[str, bool]:
    """规则 6：统一中文全角句号、逗号；播报文本去掉英文标点。"""
    if not text:
        return "", False
    before = text
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\n", "。")
    text = text.replace(",", "，").replace("、", "，")
    text = text.replace(";", "。").replace("；", "。")
    # 问号必须留着：老人看到问号才知道这句要回答。
    text = text.replace("?", "？")
    # 感叹号只保留一个，堆叠的全部降成句号；单个保留，语气不丢。
    text = re.sub(r"[!！]{2,}", "。", text.replace("!", "！"))
    text = re.sub(r"？{2,}", "？", text)
    # 「？。」这种叠加只留问号，屏幕上多一个句号很难看。
    text = re.sub(r"([？!！])[。；]+", r"\1", text)
    text = text.replace("…", "。")

    if for_speech:
        text = text.replace(":", "，").replace("：", "，")
        text = text.replace("/", "，")
        text = re.sub(r"\s+", "", text)
    else:
        # 屏幕文本保留 08:00 这种时间写法，只把非数字之间的冒号改成逗号。
        text = re.sub(r"(?<!\d)[:：](?!\d)", "，", text)
        text = re.sub(r"\s+", " ", text)

    # 小数点不能被当成句号。
    text = re.sub(r"(?<!\d)\.(?!\d)", "。", text)
    text = re.sub(r"，{2,}", "，", text)
    text = re.sub(r"。{2,}", "。", text)
    text = re.sub(r"[，、]\s*。", "。", text)
    text = re.sub(r"。\s*[，、]", "。", text)
    text = text.strip(" ，、；\n\t。")
    if not text:
        return "", text != before
    if not text.endswith(("。", "？", "！")):
        text += "。"
    return text, text != before


def _bp_to_speech(match: re.Match) -> str:
    systolic = int(match.group(1))
    diastolic = int(match.group(2))
    if not (50 <= systolic <= 300 and 30 <= diastolic <= 200 and systolic > diastolic):
        return match.group(0)
    return f"高压{_int_to_cn(systolic)}，低压{_int_to_cn(diastolic)}"


def _time_to_speech(match: re.Match) -> str:
    hour = int(match.group(1))
    minute = int(match.group(2))
    if 0 <= hour <= 5:
        period = "凌晨"
        display_hour = 12 if hour == 0 else hour
    elif 6 <= hour <= 8:
        period = "早上"
        display_hour = hour
    elif 9 <= hour <= 11:
        period = "上午"
        display_hour = hour
    elif hour == 12:
        period = "中午"
        display_hour = 12
    elif 13 <= hour <= 17:
        period = "下午"
        display_hour = hour - 12
    else:
        period = "晚上"
        display_hour = hour - 12

    spoken = period + _int_to_cn(display_hour, use_liang=True)
    if minute == 0:
        return spoken + "点"
    if minute == 30:
        return spoken + "点半"
    return spoken + "点" + _int_to_cn(minute, use_liang=True) + "分"


def _numbers_to_speech(text: str, rules: list[str]) -> str:
    """规则 7：血压、时间、次数、天数转成适合 TTS 的口语。"""
    changed = False

    new_text = _BP_SPEECH_RE.sub(_bp_to_speech, text)
    if new_text != text:
        changed = True
        text = new_text
        _add_rule(rules, "speech_bp")

    new_text = _BP_PAIR_RE.sub(_bp_to_speech, text)
    if new_text != text:
        changed = True
        text = new_text
        _add_rule(rules, "speech_bp")

    new_text = _TIME_RE.sub(_time_to_speech, text)
    if new_text != text:
        changed = True
        text = new_text
        _add_rule(rules, "speech_time")

    new_text = _FREQ_DAY_RE.sub(
        lambda m: "一天" + _int_to_cn(int(m.group(1)), use_liang=True) + "次",
        text,
    )
    if new_text != text:
        changed = True
        text = new_text

    new_text = _COUNT_RE.sub(
        lambda m: _int_to_cn(int(m.group(1)), use_liang=True) + "次",
        text,
    )
    if new_text != text:
        changed = True
        text = new_text

    new_text = _DAYS_RE.sub(
        lambda m: _int_to_cn(int(m.group(1)), use_liang=True) + "天内",
        text,
    )
    if new_text != text:
        changed = True
        text = new_text

    # 「血压一百六时」这种连读会被 TTS 念成一串，听不清断句在哪。
    # 只在「时」不构成「时间/时候/时辰」时补成「的时候」。
    new_text = _BARE_SHI_RE.sub("的时候", text)
    if new_text != text:
        changed = True
        text = new_text
        _add_rule(rules, "speech_shi")

    if changed:
        _add_rule(rules, "speech_numbers")
    return text


def _hard_wrap(text: str, max_length: int = 20) -> list[str]:
    """断不开的长句按长度切开，但不丢内容；每句带句号后不超过 20 字。"""
    limit = max_length - 1
    sentences: list[str] = []
    while text:
        if len(text) <= limit:
            piece = text.strip(" ，。")
            if piece:
                sentences.append(piece + "。")
            break
        cut = limit
        if text[cut].isdigit() and text[cut - 1].isdigit():
            start = cut
            while start > 0 and text[start - 1].isdigit():
                start -= 1
            if start > 0:
                cut = start
            else:
                end = cut
                while end < len(text) and text[end].isdigit():
                    end += 1
                cut = end if end <= limit else limit
        piece = text[:cut].strip(" ，。")
        text = text[cut:].lstrip(" ，。")
        if piece:
            sentences.append(piece + "。")
    return sentences


def _split_long_sentence(sentence: str, max_length: int = 20) -> list[str]:
    sentence = sentence.strip(" ，。")
    if not sentence:
        return []
    if len(sentence) + 1 <= max_length:
        return [sentence + "。"]

    clauses = [clause for clause in sentence.split("，") if clause]
    sentences: list[str] = []
    buffer = ""

    for clause in clauses:
        if len(clause) + 1 > max_length:
            if buffer:
                sentences.append(buffer + "。")
                buffer = ""
            sentences.extend(_hard_wrap(clause, max_length))
            continue
        candidate = clause if not buffer else buffer + "，" + clause
        if len(candidate) + 1 <= max_length:
            buffer = candidate
        else:
            if buffer:
                sentences.append(buffer + "。")
            buffer = clause

    if buffer:
        sentences.append(buffer + "。")
    return sentences


def _split_for_speech(text: str, rules: list[str]) -> str:
    """规则 5：每句话不超过 20 字；优先在逗号处断开。问号、感叹号不能被抹掉。"""
    if not text:
        return ""
    parts = [item for item in re.findall(r"[^。？！]+[。？！]?", text) if item.strip()]
    result: list[str] = []
    changed = False
    for part in parts:
        part = part.strip()
        terminator = part[-1] if part[-1] in "。？！" else ""
        body = part[:-1] if terminator else part
        body = body.strip(" ，、；")
        if not body:
            continue
        if len(body) + 1 <= 20:
            result.append(body + (terminator or "。"))
        else:
            changed = True
            result.extend(_split_long_sentence(body))
    if changed:
        _add_rule(rules, "sentence_split")
    return "".join(result)


def _numbers_preserved(raw: str, rewritten: str) -> bool:
    """LLM 不许改数字；数字集合不一致就放弃 LLM 结果。"""
    return set(_NUMBER_RE.findall(raw)) == set(_NUMBER_RE.findall(rewritten))


_NUM_RE = re.compile(r"\d+(?:\.\d+)?")

# 时刻和日期里的数字不算「读数」：20:00 的 20、2026年11月7日的 2026，
# 改写成「晚上八点」「昨天」是正确行为，不该被当成篡改数值。
# 注意这里不能收「60/100」这种斜杠形式——那正是血压读数本身。
_TIME_LIKE_RE = re.compile(
    r"\d{1,2}\s*[:：]\s*\d{2}"                       # 20:00 / 8：30
    r"|\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}"  # 2026-11-07 / 2026年11月7
    r"|\d{1,2}\s*月\s*\d{1,2}\s*[日号]?"              # 11月7号
)

# 低于这个值的数字不参与强校验：序号 1/2/3、以及「2 次」「3 天」这类
# 小数目，改写成「两回」「三天」是口语化的正常操作。
_CRITICAL_FLOOR = 11


def _critical_numbers(text: str) -> set[str]:
    """抽出有医疗意义的数值（血压、血糖、剂量这类）。"""
    stripped = _TIME_LIKE_RE.sub(" ", text)
    out = set()
    for token in _NUM_RE.findall(stripped):
        try:
            value = float(token)
        except ValueError:
            continue
        # 小数一律算读数：3.2、3.9 这种血糖值比两位数还关键。
        if value >= _CRITICAL_FLOOR or "." in token:
            out.add(token)
    return out


def _critical_numbers_kept(raw: str, rewritten: str) -> bool:
    """关键数值既不能丢，也不能凭空多出来。

    只比阿拉伯写法：屏幕文本本来就要求保留阿拉伯数字，中文读法是播报层
    另外做的。模型偶尔把 160 写成「一百六」，这里会判不通过而退回规则，
    结果是「没那么顺口」而不是「数值错了」，方向是安全的。
    """
    return _critical_numbers(raw) == _critical_numbers(rewritten)


_SYSTEM_PROMPT = (
    "你把健康回复改写成老年人能听懂的话。只做两件事：把长句改短，"
    "把书面语改口语。不得新增信息，不得改变事实、数字、剂量、时间。"
    "称呼用“您”，不要用他/她指代陌生人。"
    "去掉 1. 2. 3. 这类序号，用句号连起来说。不超过 120 字。"
    "只输出改写后的正文，不要解释。"
)

# 什么样的原文才值得等模型。改写要花几秒，短句用规则就够了。
_LONG_REPLY_LEN = 60


def _need_llm(raw: str) -> bool:
    """判断这条回复是否值得调模型。

    值得调的特征：长（规则拆句会拆得很生硬）、带结构（列表、星号、括号），
    或者带网址。短句和纯口语回复走规则零延迟，等 4 秒反而让老人以为没反应。
    """
    if len(raw) >= _LONG_REPLY_LEN:
        return True
    markers = ("**", "##", "1.", "2.", "（", "(", "http", "www")
    return any(marker in raw for marker in markers)


def _call_llm(system_prompt: str, user_text: str) -> str | None:
    """可选的 LLM 改写层；任何异常都必须吞掉并返回 None。

    实际请求交给 maas.py，与 orchestrator 共用同一份配置与超时。
    """
    return maas.chat(system_prompt, user_text, temperature=0.2)


def _empty_result() -> dict:
    return {
        "final_text": "",
        "speak_text": "",
        "changed": False,
        "applied_rules": [],
        "mode": "rule",
        "confidence": 1.0,
    }


def style_reply(
    raw_reply: str,
    role: str = "main",
    pref: dict | None = None,
    use_llm: bool | None = None,
) -> dict:
    """把原始回复改写成屏幕文本和播报文本。

    role:
        "main" 主 AI 小智，严谨；"elf" 小精灵，温暖活泼。
    pref:
        可选偏好，如 {"address": "您", "verbosity": "short", "dialect": None}。
    use_llm:
        None 时看 MAAS_API_KEY；没有密钥就自动走纯规则模式。
    """
    if not isinstance(raw_reply, str):
        raw_reply = ""
    if not raw_reply.strip():
        return _empty_result()

    role = "elf" if role == "elf" else "main"
    pref_data = pref if isinstance(pref, dict) else {}

    rules: list[str] = []
    transactional = any(word in raw_reply for word in _TRANSACTIONAL_WORDS)
    if transactional:
        _add_rule(rules, "transactional_guard")
        role = "main"

    if use_llm is None:
        maas.load_env()
        llm_enabled = bool(os.environ.get("MAAS_API_KEY", "").strip())
    else:
        llm_enabled = bool(use_llm)

    working = raw_reply
    mode = "rule"
    if llm_enabled and _need_llm(raw_reply):
        llm_text = _call_llm(_SYSTEM_PROMPT, raw_reply)
        if llm_text is not None and _critical_numbers_kept(raw_reply, llm_text):
            working = llm_text
            mode = "rule+llm"
            _add_rule(rules, "llm_rewrite")
        else:
            _add_rule(rules, "llm_fallback")
    elif llm_enabled:
        # 短句不值得等模型，规则已经够用。
        _add_rule(rules, "llm_skipped")

    # 两份文本共用同一套清理：markdown、链接、列表、网址、emoji、英文。
    base = working
    base, hit = _strip_markdown_links(base)
    if hit:
        _add_rule(rules, "strip_links")
    base, hit = _strip_markdown_markers(base)
    if hit:
        _add_rule(rules, "strip_markdown")
    base, hit = _strip_list_markers(base)
    if hit:
        _add_rule(rules, "strip_list_markers")
    base, hit = _strip_urls(base)
    if hit:
        _add_rule(rules, "strip_url")
    base, hit = _strip_emoji(base)
    if hit:
        _add_rule(rules, "strip_emoji")
    base, hit = _strip_english(base)
    if hit:
        _add_rule(rules, "strip_english")
    base = _clean_spaces(base)

    # 屏幕文本：保留括号等少量结构，但书面语、称呼也要统一。
    final_text = base
    final_text, hit = _apply_written_replacements(final_text)
    if hit:
        _add_rule(rules, "written_phrases")
    final_text, hit = _apply_address(
        final_text,
        role,
        pref_data,
        transactional,
    )
    if hit:
        _add_rule(rules, "address_you")
    final_text, hit = _neutralize_gender(final_text)
    if hit:
        _add_rule(rules, "gender_neutral")
    if transactional:
        final_text = _de_elfify(final_text)
    elif role == "elf":
        final_text, hit = _elf_warmth(final_text)
        if hit:
            _add_rule(rules, "elf_tone")
    final_text, hit = _normalize_punctuation(final_text, for_speech=False)
    if hit:
        _add_rule(rules, "fullwidth_punctuation")

    # 播报文本：额外删括号、英文、网址，并把数字转成口语。
    speak_text = base
    speak_text, hit = _strip_parentheses(speak_text)
    if hit:
        _add_rule(rules, "strip_parentheses")
    speak_text = _numbers_to_speech(speak_text, rules)
    speak_text, hit = _apply_written_replacements(speak_text)
    if hit:
        _add_rule(rules, "written_phrases")
    speak_text, hit = _apply_address(
        speak_text,
        role,
        pref_data,
        transactional,
    )
    if hit:
        _add_rule(rules, "address_you")
    speak_text, hit = _neutralize_gender(speak_text)
    if hit:
        _add_rule(rules, "gender_neutral")
    if transactional:
        speak_text = _de_elfify(speak_text)
    elif role == "elf":
        speak_text, hit = _elf_warmth(speak_text)
        if hit:
            _add_rule(rules, "elf_tone")
    speak_text, hit = _normalize_punctuation(speak_text, for_speech=True)
    if hit:
        _add_rule(rules, "fullwidth_punctuation")
    speak_text = _split_for_speech(speak_text, rules)

    changed = final_text != raw_reply or speak_text != raw_reply
    confidence = 0.95 if mode == "rule+llm" else 0.9
    if transactional:
        confidence = max(confidence, 0.92)

    return {
        "final_text": final_text,
        "speak_text": speak_text,
        "changed": changed,
        "applied_rules": rules,
        "mode": mode,
        "confidence": confidence,
    }


# 发帖口语清理：只删确定的填充词，不做通用去重。
# 「看看」「坐坐」「歇歇」都是正常说法，用正则去叠字会把它们一起砍掉。
_POST_FILLERS = (
    "那个那个",
    "然后然后",
    "就是就是",
    "我我",
    "你你",
    "那个",
    "就是说",
    "然后呢",
    "我跟你说",
    "你知道吗",
    "反正吧",
    "嗯",
    "呃",
)


def _strip_post_fillers(text: str, rules: list[str]) -> str:
    hit = False
    for word in _POST_FILLERS:
        if word in text:
            text = text.replace(word, "")
            hit = True
    if hit:
        _add_rule(rules, "strip_filler")
    return text


def _truncate_post(text: str, limit: int, rules: list[str]) -> tuple[str, bool]:
    """超长截断，优先断在标点上，避免切出半个句子。"""
    if limit <= 0 or len(text) <= limit:
        return text, False
    head = text[:limit]
    cut = -1
    for mark in ("，", "。", "？", "！", "；"):
        cut = max(cut, head.rfind(mark))
    if cut >= limit // 2:
        head = head[:cut]
    _add_rule(rules, "truncated")
    return head.rstrip("，。；"), True


def style_post(raw_text: str, limit: int = 40) -> dict:
    """把语音转出来的口水话压成一条能发出去的帖子。

    这里**不调模型**：发帖是高频动作，等 1.5 秒不如立刻发出去；而且帖子是老人
    自己的话，改写过度就成了别人替他说。规则只做三件事：去 markdown 与链接、
    去填充词、超长截断。
    """
    if not isinstance(raw_text, str):
        raw_text = ""
    if not raw_text.strip():
        return {
            "text": "",
            "changed": False,
            "applied_rules": [],
            "truncated": False,
            "orig_len": 0,
        }

    rules: list[str] = []
    text = raw_text
    text, hit = _strip_markdown_links(text)
    if hit:
        _add_rule(rules, "strip_links")
    text, hit = _strip_markdown_markers(text)
    if hit:
        _add_rule(rules, "strip_markdown")
    text, hit = _strip_list_markers(text)
    if hit:
        _add_rule(rules, "strip_list_markers")
    text, hit = _strip_urls(text)
    if hit:
        _add_rule(rules, "strip_url")
    text, hit = _strip_emoji(text)
    if hit:
        _add_rule(rules, "strip_emoji")
    text = _clean_spaces(text)

    text = _strip_post_fillers(text, rules)
    text, hit = _normalize_punctuation(text, for_speech=False)
    if hit:
        _add_rule(rules, "fullwidth_punctuation")
    text = text.strip(" ，。；")
    text, truncated = _truncate_post(text, limit, rules)

    return {
        "text": text,
        "changed": text != raw_text.strip(),
        "applied_rules": rules,
        "truncated": truncated,
        "orig_len": len(raw_text.strip()),
    }