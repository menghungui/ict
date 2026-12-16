"""一次对话的完整编排：把防骗、健康、时间、任务、仲裁串成一条流水线。

本模块对应需求文档里的这些要求：
- 防骗判定必须最先执行，任何情况下不能跳过（硬规则 1）；
- 没有匹配到任何任务时，不许编造 URL、金额、时间、药名（硬规则 2）；
- 所有分支都必须产出至少一条回复，绝不返回空的 replies（硬规则 3）；
- handle_turn 永不抛异常，任何内部错误都退回兜底话术并记在 debug 里（硬规则 4）。

执行顺序严格按：防骗 → 健康（triage + vitals）→ 时间解析 → 任务意图 → 组装候选 → 改写 → 仲裁。
只使用 Python 标准库。
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import datetime, timezone, timedelta

from antifraud import antifraud
from style import style_reply
from timeparse import parse_time
from triage import triage
from vitals import extract_vitals
from arbitrator import arbitrate
from onboarding import onboard
from elf_daily import build_daily_report
import official_sites
import maas

__all__ = ["handle_turn", "daily_report"]

# 办事意图白名单：只允许命中这些 URL，未命中不许编（硬规则 2）。
# 路径相对后端根目录，前端内置浏览器按当前域名解析；换真实通道时只改这里。
SERVICE_WHITELIST = {
    "电费": {"url": "/static/pay/electricity.html", "title": "交电费"},
    "水费": {"url": "/static/pay/water.html", "title": "交水费"},
    "燃气费": {"url": "/static/pay/gas.html", "title": "交燃气费"},
    "话费": {"url": "/static/pay/phone.html", "title": "充话费"},
    "充值": {"url": "/static/pay/phone.html", "title": "充话费"},
    "挂号": {"url": "/static/pay/appointment.html", "title": "预约挂号"},
    "预约": {"url": "/static/pay/appointment.html", "title": "预约挂号"},
    "叫车": {"url": "/static/pay/ride.html", "title": "叫车"},
    "打车": {"url": "/static/pay/ride.html", "title": "叫车"},
}

# 任务意图关键词表。
_TASK_KEYWORDS = (
    "电费", "水费", "燃气费", "话费", "充值",
    "挂号", "预约", "叫车", "打车",
)

# 老人不按关键词说话时的口语变体。只收不会误伤日常闲聊的说法，
# 「去趟」「出门」这类太宽的词一律不收，宁可识别不到也别乱跳页面。
_SERVICE_ALIASES = (
    ("没电了", "电费"), ("停电了", "电费"), ("停电", "电费"), ("电费该交", "电费"),
    ("没水了", "水费"), ("停水了", "水费"), ("停水", "水费"), ("水费该交", "水费"),
    ("没气了", "燃气费"), ("停气了", "燃气费"), ("气费", "燃气费"),
    ("手机没钱了", "话费"), ("话费没了", "话费"), ("手机停机", "话费"), ("充点话费", "话费"),
    ("挂个号", "挂号"), ("看大夫", "挂号"), ("看病", "挂号"), ("去医院", "挂号"),
    ("叫个车", "叫车"), ("叫辆车", "叫车"), ("打车去", "叫车"),
)

# 提醒类关键词：命中后才跑 parse_time。
_REMINDER_KEYWORDS = (
    "提醒", "叫我", "记住", "每天早上", "每天", "每周",
    "闹钟", "别忘了", "到时候",
)

# 情绪词：命中后生成 elf 候选。
_EMOTION_KEYWORDS = (
    "孤单", "闷", "想人", "没意思", "没人说话",
    "无聊", "寂寞", "想孩子", "想儿女", "没人陪",
)

# 正面情绪词：老人报喜时不能拿安慰话术去接，否则答非所问。
# 2026-11-18 加。只接「报喜」这一种，不猜具体喜事。
_HAPPY_KEYWORDS = (
    "开心", "高兴", "快活", "舒坦", "心里美",
    "乐呵", "心情好", "心情不错", "精神好", "有精神",
)

_HAPPY_TEXT = "那太好了。您多说说，我听着呢。"

# 兜底话术（硬规则 3）。
_FALLBACK_MAIN = "您说，我听着呢。"
_FALLBACK_ELF = "我在呢，您慢慢说。"

# 事务性内容关键词，用于 is_transactional 判断。
_TRANSACTIONAL_WORDS = (
    "缴费", "缴费金额", "电费", "水费", "燃气费", "话费",
    "挂号", "药", "吃药", "服药",
    "验证码", "密码", "元", "转账", "金额", "手续费",
    "保证金", "解冻费", "充值",
)

# 防骗阻断后给处置动作，而不是把同一句警告再念一遍。
_FRAUD_ESCALATION = "这电话别再接了。您打 110 说清楚，或者我帮您叫子女。"
_FRAUD_ESCALATION_OPTIONS = ["打 110", "叫子女", "已经挂掉"]

# 老人明确表示已脱身时，才解除会话级的高危锁定。
_FRAUD_RELEASE_WORDS = (
    "挂掉了", "挂了", "没转", "没给", "没输", "没汇",
    "报警了", "拉黑了", "不理他", "没搭理",
)

# 轻生念头。只收明确表述，不收「没意思」「烦」这类可能是抱怨的词——
# 误判一次会让老人莫名其妙被惊动一家人，漏判一次代价更重，所以宁可词表短而硬。
# 「没意思」在 _EMOTION_KEYWORDS 里走小精灵安慰，不在这里。
_CRISIS_WORDS = (
    "不想活", "想死", "真想去死", "活着没意思", "活得没意思", "没意思活了",
    "活不下去", "不如死了", "一了百了", "想不开", "走了算了",
    "跳楼", "跳下去", "上吊", "割腕", "吃安眠药", "喝农药",
)

_CRISIS_SCREEN = (
    "您先坐下，什么都别做。我这就给您家里人打电话。"
    "要是这会儿心里实在难受，打 12356，有人陪您说说话。"
)
_CRISIS_SPEAK = (
    "您先坐下，什么都别做。我这就给您家里人打电话。"
    "要是这会心里实在难受，打一二三五六，有人陪您说说话。"
)


_CN_DIGITS = "零一二三四五六七八九"

_WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _cn_int(n: int) -> str:
    """整数转中文读法，覆盖 0~9999。160 → 一百六十。"""
    if n < 0:
        return "负" + _cn_int(-n)
    if n < 10:
        return _CN_DIGITS[n]
    if n < 20:
        return "十" + (_CN_DIGITS[n % 10] if n % 10 else "")
    if n < 100:
        return _CN_DIGITS[n // 10] + "十" + (_CN_DIGITS[n % 10] if n % 10 else "")
    if n < 1000:
        head = _CN_DIGITS[n // 100] + "百"
        rest = n % 100
        if rest == 0:
            return head
        if rest < 10:
            return head + "零" + _CN_DIGITS[rest]
        if rest < 20:
            return head + "一" + _cn_int(rest)
        return head + _cn_int(rest)
    if n < 10000:
        head = _CN_DIGITS[n // 1000] + "千"
        rest = n % 1000
        if rest == 0:
            return head
        if rest < 100:
            return head + "零" + _cn_int(rest)
        return head + _cn_int(rest)
    return str(n)


def _cn_decimal(value: float) -> str:
    """小数转中文读法：3.2 → 三点二。"""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    if "." not in text:
        return _cn_int(int(value))
    integer, frac = text.split(".")
    return _cn_int(int(integer)) + "点" + "".join(_CN_DIGITS[int(d)] for d in frac)


def _human_clock(hour: int, minute: int) -> str:
    """把 8:00 / 8:30 / 8:15 说成老人习惯的「八点」「八点半」「八点一刻」。"""
    if minute == 0:
        return f"{_cn_int(hour)}点"
    if minute == 30:
        return f"{_cn_int(hour)}点半"
    if minute == 15:
        return f"{_cn_int(hour)}点一刻"
    if minute == 45:
        return f"{_cn_int(hour)}点三刻"
    return f"{_cn_int(hour)}点{_cn_int(minute)}分"


def _when_phrase(parsed_iso: str, repeat: str, now: datetime) -> str:
    """把 ISO 时间说成老人听得懂的相对时间。"""
    try:
        dt = datetime.fromisoformat(parsed_iso.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=now.tzinfo)
    clock = _human_clock(dt.hour, dt.minute)

    if repeat == "daily":
        return f"每天{clock}"
    if repeat == "weekly":
        return f"每{_WEEKDAY_CN[dt.weekday()]}{clock}"
    if repeat == "monthly":
        return f"每月{_cn_int(dt.day)}号{clock}"
    if repeat == "yearly":
        return f"每年{_cn_int(dt.month)}月{_cn_int(dt.day)}号{clock}"

    delta = (dt.date() - now.date()).days
    if delta == 0:
        day_phrase = "今天"
    elif delta == 1:
        day_phrase = "明天"
    elif delta == 2:
        day_phrase = "后天"
    elif delta == -1:
        day_phrase = "昨天"
    elif 0 < delta < 7:
        day_phrase = _WEEKDAY_CN[dt.weekday()]
    else:
        day_phrase = f"{_cn_int(dt.month)}月{_cn_int(dt.day)}号"
    return f"{day_phrase}{clock}"


def _parse_now(now_raw: object) -> datetime:
    """把 context 里的 now 字符串或 datetime 转成带时区的 datetime。"""
    if isinstance(now_raw, datetime):
        if now_raw.tzinfo is None:
            return now_raw.replace(tzinfo=timezone(timedelta(hours=8)))
        return now_raw.astimezone(timezone(timedelta(hours=8)))
    if isinstance(now_raw, str):
        try:
            # 简单解析 ISO 格式。
            cleaned = now_raw.strip().replace("Z", "+00:00")
            if "+" not in cleaned and "-" not in cleaned.rsplit("T", 1)[-1]:
                cleaned += "+08:00"
            dt = datetime.fromisoformat(cleaned)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone(timedelta(hours=8)))
            return dt
        except ValueError:
            pass
    return datetime.now(timezone(timedelta(hours=8)))


def _call_llm(prompt: str) -> str | None:
    """可选的兜底生成层；配置与超时统一由 maas.py 管，异常一律返回 None。"""
    return maas.chat("你是一个老年健康助手的兜底回复生成器。", prompt, temperature=0.2)


def _is_transactional(utterance: str, need_confirm: bool) -> bool:
    """判断是否是事务性场景。"""
    if need_confirm:
        return True
    return any(word in utterance for word in _TRANSACTIONAL_WORDS)


def _build_official_candidate(utterance: str) -> dict | None:
    """老人点名了某家机构 → 给那家的官网。链接只从白名单取，绝不问模型。

    为什么不在这里顺手问一句模型：模型编 URL 是常见故障，编出来的域名
    常常真的存在，注册人却不是那家医院。老人照着填身份证、填银行卡，
    损失不可逆。宁可说「我这儿没核实过」，也不能给一个看着像的。
    """
    site = official_sites.find_site(utterance)
    if site is None:
        return None
    text = "我找到%s的官网了。点下面那张卡，就能打开。" % site["name"]
    return {
        "speaker": "main",
        "text": text,
        "speak_text": text,
        "kind": "task",
        "priority": 72,
        "options": [],
        "action": {
            "tool": "open_url",
            "params": {
                "url": site["url"],
                "title": site["name"],
                "official": True,
                "source": site.get("source", ""),
            },
            # 打开白名单里的官网没有风险，不需要再让老人确认一次；
            # 点那张卡本身就是确认。
            "need_confirm": False,
        },
    }


def _build_portal_candidate(utterance: str) -> dict | None:
    """没点名具体哪家、但目的明确（挂号/医保/社保）→ 给部委或市卫健委的门户。

    这条是兜底：老人说「我想挂号」却没说哪家，或者说了家我们没核实过的，
    给官方统一平台比给一个猜出来的网址安全得多，也比「我不知道」有用。
    """
    portal = official_sites.find_portal(utterance)
    if portal is None:
        return None
    text = "我给您的%s，这是官方的。点下面那张卡就能打开。"
    text = text % portal["name"]
    return {
        "speaker": "main",
        "text": text,
        "speak_text": text,
        "kind": "task",
        "priority": 71,
        "options": [],
        "action": {
            "tool": "open_url",
            "params": {
                "url": portal["url"],
                "title": portal["name"],
                "official": True,
                "source": portal.get("source", ""),
                "note": portal.get("note", ""),
            },
            "need_confirm": False,
        },
    }


_HOSPITAL_NAME = re.compile(r"([\u4e00-\u9fa5]{2,10})(医院|保健院|卫生院|中医院|门诊部|诊所)")
# 「XX医院」里的 XX 是修饰语或动词时，他不是在点某一家
_HOSPITAL_STOP_HEAD = ("社区", "公立", "私立", "专科", "三甲", "定点", "医保",
                       "民办", "附近", "哪", "什么", "本", "外")
_HOSPITAL_STOP_TAIL = ("去", "到", "在", "是", "有", "个", "家", "这", "那", "哪",
                       "的", "了", "看", "住", "大", "小", "进", "出", "回")
_CARE_INTENT = re.compile(r"挂号|挂.{0,12}号|看病|门诊|就诊|约号|预约|住院")


def _named_hospital(text: str) -> bool:
    """话里是不是点了某一家具体的医院。

    「我去医院看病」不算 —— 他没说哪家，回「这家医院我没核实过」是对不上的。
    """
    for match in _HOSPITAL_NAME.finditer(text or ""):
        head = match.group(1)
        if any(head.startswith(word) for word in _HOSPITAL_STOP_HEAD):
            continue
        if any(head.endswith(word) for word in _HOSPITAL_STOP_TAIL):
            continue
        return True
    return False


def _build_unknown_hospital_candidate(utterance: str) -> dict | None:
    """老人点名了一家白名单里没有的医院 —— 明说没核实过，不给链接。

    为什么不做成「猜一个」或者「退到挂号平台」：
    退到平台只在他说了城市时才有意义（已经由 _build_portal_candidate 处理）；
    没城市就推平台，等于让他去另一个城市的系统里填身份证。
    猜一个更不行 —— 假医院网站的成本最后落在老人身上。

    也不沉默：老人问了一件事，什么都不回比说「我没核实过」更让人心里没底。
    给的是他当场能做的下一步（打 114 / 到医院窗口），不是「您再想想」。
    """
    text = utterance or ""
    if not _named_hospital(text):
        return None
    if not _CARE_INTENT.search(text):
        return None
    if official_sites.find_site(text) is not None:
        return None
    if official_sites.find_portal(text) is not None:
        return None
    said = "这家医院的官网我没核实过，不敢给您点。"
    said += "您打 114 问一下，或者到医院窗口问，都能问到准信儿。"
    return {
        "speaker": "main",
        "text": said,
        "speak_text": said,
        "kind": "task",
        "priority": 65,
        "options": [],
    }


def _match_service(utterance: str) -> str | None:
    """先按关键词匹配，匹配不到再看口语变体。返回白名单的键。"""
    for keyword in _TASK_KEYWORDS:
        if keyword in utterance and keyword in SERVICE_WHITELIST:
            return keyword
    for phrase, keyword in _SERVICE_ALIASES:
        if phrase in utterance and keyword in SERVICE_WHITELIST:
            return keyword
    return None


def _build_task_candidate_from_intent(utterance: str) -> dict | None:
    """匹配办事意图，生成 task 候选。"""
    keyword = _match_service(utterance)
    if keyword is None:
        return None
    service = SERVICE_WHITELIST[keyword]
    return {
        "speaker": "main",
        "text": f"好的，我帮您打开{service['title']}。",
        "speak_text": f"好的，我帮您打开{service['title']}。",
        "kind": "task",
        "priority": 70,
        "options": [],
        "action": {
            "tool": "open_url",
            "params": {"url": service["url"], "title": service["title"]},
            "need_confirm": True,
        },
    }


_ITEM_PATTERNS = (
    re.compile(r"提醒我(?:要|去|得)?(.+)"),
    re.compile(r"叫我(?:要|去|得)?(.+)"),
    re.compile(r"记住(?:要|去|得)?(.+)"),
    re.compile(r"别忘了(.+)"),
)


def _extract_reminder_item(utterance: str) -> str:
    """从原话里抽出「提醒我____」中的事项，抽不到就返回空串，绝不编造。"""
    for pattern in _ITEM_PATTERNS:
        match = pattern.search(utterance)
        if not match:
            continue
        item = match.group(1).strip("，。！？,.!? ")
        if item:
            return item
    return ""


def _build_time_candidate(time_result: dict, utterance: str, now: datetime) -> dict | None:
    """从 parse_time 结果生成 task 候选，话术走口语。"""
    if time_result.get("parsed") is None:
        return None
    parsed = time_result["parsed"]
    repeat = time_result.get("repeat", "none")
    need_confirm = time_result.get("need_confirm", False)

    when = _when_phrase(parsed, repeat, now)
    if not when:
        return None

    item = _extract_reminder_item(utterance)
    subject = f"提醒您{item}" if item else "提醒您"
    if need_confirm:
        text = f"{when}{subject}，行吗？"
    else:
        text = f"记住了，{when}{subject}。"

    return {
        "speaker": "main",
        "text": text,
        "speak_text": text,
        "kind": "task",
        "priority": 60,
        "options": [],
        "need_confirm": need_confirm,
    }


def _vitals_candidate(vitals_result: dict) -> dict | None:
    """把 vitals 的结构化结果说成老人听得懂、不带术语的一句半话。

    屏幕用阿拉伯数字（一眼看清），播报用中文读法（TTS 不会读错小数）。
    只做分级提示，不下诊断、不报药名。
    """
    metric = vitals_result.get("metric")
    values = vitals_result.get("values") or {}
    level = vitals_result.get("level")

    if metric == "bp":
        systolic = values.get("systolic")
        diastolic = values.get("diastolic")
        if systolic and diastolic:
            screen = f"高压 {systolic}、低压 {diastolic}"
            speak = f"高压{_cn_int(systolic)}、低压{_cn_int(diastolic)}"
        elif systolic:
            screen = f"高压 {systolic}"
            speak = f"高压{_cn_int(systolic)}"
        elif diastolic:
            screen = f"低压 {diastolic}"
            speak = f"低压{_cn_int(diastolic)}"
        else:
            return None

        missing = not (systolic and diastolic)
        if level == "danger":
            screen += "，太高了。您先坐下歇着，我这就给家里人打电话。"
            speak += "，太高了。您先坐下歇着，我这就给家里人打电话。"
        elif level == "attention":
            if missing:
                screen += "，有点高。另一个数没听清，您再量一遍。"
                speak += "，有点高。另一个数没听清，您再量一遍。"
            else:
                screen += "，稍微高一点。坐着歇十分钟，再量一次。"
                speak += "，稍微高一点。坐着歇十分钟，再量一次。"
        else:
            screen += "，挺好的，别担心。"
            speak += "，挺好的，别担心。"

    elif metric == "glucose":
        value = values.get("value")
        if value is None:
            return None
        screen = f"血糖 {value}"
        speak = f"血糖{_cn_decimal(value)}"
        if level == "danger":
            if value < 3.9:
                screen += "，太低了。赶紧吃块糖，或者喝口糖水，十分钟后再量。"
                speak += "，太低了。赶紧吃块糖，或者喝口糖水，十分钟后再量。"
            else:
                screen += "，太高了。先别吃东西，我这就给家里人打电话。"
                speak += "，太高了。先别吃东西，我这就给家里人打电话。"
        elif level == "attention":
            screen += "，稍微高一点。今天别吃甜的，明天早上空着肚子再量一次。"
            speak += "，稍微高一点。今天别吃甜的，明天早上空着肚子再量一次。"
        else:
            screen += "，在正常范围里，放心。"
            speak += "，在正常范围里，放心。"
    else:
        return None

    return {
        "speaker": "main",
        "text": screen,
        "final_text": screen,
        "speak_text": speak,
        "kind": "health",
        "priority": 80,
        "options": [],
        "need_confirm": vitals_result.get("need_confirm", False),
    }


def _crisis_hit(utterance: str) -> str | None:
    """命中轻生表述时返回命中的词，否则 None。"""
    for word in _CRISIS_WORDS:
        if word in utterance:
            return word
    return None


def _build_emotion_candidate(utterance: str) -> dict | None:
    """命中情绪词时生成 elf 候选。"""
    for word in _EMOTION_KEYWORDS:
        if word in utterance:
            return {
                "speaker": "elf",
                "text": "我在呢，您慢慢说。",
                "speak_text": "我在呢，您慢慢说。",
                "kind": "comfort",
                "priority": 30,
                "options": [],
            }
    return None


def _is_topic_change(utterance: str) -> bool:
    """这句话是在换话题，而不是在答上一轮的追问。

    2026-11-18 加。上一轮问「转圈还是站不稳」，老人回一句「我好开心」，
    老逻辑把这句拼成「头晕，我好开心」再判一次，判出来还是缺信息，
    于是把同一句追问原样再问一遍——老人会以为机器聋了。
    """
    for word in _HAPPY_KEYWORDS:
        if word in utterance:
            return True
    for word in _EMOTION_KEYWORDS:
        if word in utterance:
            return True
    return False


def _build_happy_candidate(utterance: str) -> dict | None:
    """命中正面情绪词时生成 main 候选。

    屏幕和播报同一句，不含比喻、不含追问——老人正高兴，
    这时候问「怎么个高兴法」是把话头掐断。
    """
    for word in _HAPPY_KEYWORDS:
        if word in utterance:
            return {
                "speaker": "main",
                "text": _HAPPY_TEXT,
                "speak_text": _HAPPY_TEXT,
                "kind": "chat",
                "priority": 30,
                "options": [],
                "need_confirm": False,
            }
    return None


def handle_turn(
    utterance: str,
    context: dict | None = None,
    use_llm: bool | None = None,
) -> dict:
    """一次对话的完整编排。

    参数:
        utterance: 老人当前这一轮的原话。
        context: 可选的上下文，包含 session_id / turn_index / scene / profile /
                 history_symptoms / fraud_history / now 等。
        use_llm: 改写阶段是否调 MaaS 模型。
                 None（默认）＝ 配了 MAAS_API_KEY 就调；
                 False ＝ 强制纯规则，测试与离线演示用；
                 True ＝ 强制调模型。

    返回:
        {"replies": [...], "actions": [...], "risk_level": ..., "blocked": ..., "debug": {...}}
    """
    if not isinstance(utterance, str):
        utterance = ""
    if not isinstance(context, dict):
        context = {}

    ctx = dict(context)
    session_id = ctx.get("session_id", "")
    turn_index = ctx.get("turn_index", 0)
    scene = ctx.get("scene", "main")
    profile = ctx.get("profile")
    history_symptoms = ctx.get("history_symptoms")
    fraud_history = ctx.get("fraud_history")
    now = _parse_now(ctx.get("now"))

    debug: dict = {}
    actions: list[dict] = []
    blocked = False
    risk_level = "none"
    candidates: list[dict] = []

    # ========== 第 1 步：防骗优先（硬规则 1：必须最先执行） ==========
    fraud_result = antifraud(utterance, turn_index, fraud_history)
    debug["antifraud"] = dict(fraud_result)
    risk_level = fraud_result["risk_level"]

    # 会话级锁定：本会话只要出现过 high，除非老人明确说已经脱身，否则不解除。
    # 起因：老人被骗后回一句「好」，状态机回到 stage 0，系统就当没发生过。
    prior_high = any(
        isinstance(h, dict) and h.get("risk_level") == "high"
        for h in (fraud_history or [])
    )
    released = any(word in utterance for word in _FRAUD_RELEASE_WORDS)
    fraud_blocked = bool(fraud_result["should_block"])
    keep_block = fraud_blocked or (prior_high and not released)

    # ========== 第 0 步：轻生念头，压过一切 ==========
    # 老人说「我不想活了」，回一句「您说，我听着呢」是这套系统最不能出的错——
    # 他把最要紧的话说出口，系统像没听见。防骗和健康判断都往后排。
    crisis_word = _crisis_hit(utterance)
    if crisis_word:
        debug["crisis"] = {"matched_word": crisis_word}
        candidates.append({
            "speaker": "main",
            "text": _CRISIS_SCREEN,
            "final_text": _CRISIS_SCREEN,
            "speak_text": _CRISIS_SPEAK,
            "kind": "security",
            "priority": 120,
            "options": [],
            "need_confirm": False,
        })
        # 这种时候不能问「要不要通知家里人」，直接通知。
        actions.append({
            "tool": "notify_family",
            "params": {"reason": "crisis"},
            "need_confirm": False,
        })

    elif released and not fraud_blocked:
        # 老人明确脱身：风险降下来，给一句确认，不再走后面的流程。
        risk_level = "low"
        text = "那就好。这号码拉黑，别再接了。"
        candidates.append({
            "speaker": "main",
            "text": text,
            "speak_text": text,
            "kind": "security",
            "priority": 100,
            "options": [],
        })

    elif keep_block:
        # 已判高危：先给下一步动作，不再重复同一句警告。
        if fraud_blocked and fraud_result.get("next_question"):
            text = fraud_result["next_question"]
            options = list(fraud_result.get("options") or [])
        else:
            text = _FRAUD_ESCALATION
            options = list(_FRAUD_ESCALATION_OPTIONS)
        risk_level = "high"
        candidates.append({
            "speaker": "main",
            "text": text,
            "speak_text": text,
            "kind": "security",
            "priority": 100,
            "options": options,
        })
        blocked = True
        actions.append({
            "tool": "notify_family",
            "params": {},
            "need_confirm": True,
        })
        # 防骗阻断后不再执行后续步骤。

    elif fraud_result.get("next_question"):
        # 防骗问询进行中（medium / low），但还没到阻断级别。
        # 这一步原来缺出口：antifraud 判了 medium、也给了 next_question，
        # 编排层却直接掉到健康判断，最后回「您说，我听着呢」——
        # 老人说「我儿子让我转钱」，系统等于没接话。
        text = fraud_result["next_question"]
        candidates.append({
            "speaker": "main",
            "text": text,
            "speak_text": text,
            "kind": "security",
            "priority": 95,
            "options": list(fraud_result.get("options") or []),
            "need_confirm": bool(fraud_result.get("need_confirm")),
        })

    elif isinstance(ctx.get("onboarding"), dict) and not ctx["onboarding"].get("done"):
        # ========== 首启引导：只在第一次进来时走，且必须让位于防骗 ==========
        ob = onboard(utterance, ctx.get("onboarding"), profile)
        debug["onboarding"] = ob
        candidates.append({
            "speaker": "main",
            "text": ob["reply"],
            "speak_text": ob["speak_text"],
            "kind": "chat",
            "priority": 90,
            "options": ob["options"],
        })
        merged_profile = dict(profile) if isinstance(profile, dict) else {}
        merged_profile.update(ob["profile_patch"])
        ctx = dict(ctx)
        ctx["profile"] = merged_profile
        ctx["onboarding"] = ob["state"]

    else:
        # ========== 第 2 步：健康判断 ==========
        triage_result = triage(utterance, history_symptoms, profile)
        # 上一轮正在追问时，老人这句往往只是补充（「转圈的」「从早上开始的」），
        # 单看本轮识别不出症状，要把上一轮的症状拼回去再判一次。
        # 但换话题的不能拼：说「帮我交电费」「血压一百六」是另一件事，
        # 拼上去会把办事和量血压都错当成在说头晕。
        pending_symptom = ctx.get("pending_symptom")
        is_followup_shape = (
            isinstance(pending_symptom, str)
            and bool(pending_symptom)
            and len(utterance) <= 15
            and not re.search(r"\d", utterance)
            and _match_service(utterance) is None
            and not _is_topic_change(utterance)
        )
        if triage_result["symptom"] is None and is_followup_shape:
            merged = triage(f"{pending_symptom}，{utterance}", history_symptoms, profile)
            if merged["symptom"]:
                triage_result = merged
                debug["triage_merged_from"] = pending_symptom
        debug["triage"] = dict(triage_result)

        # vitals 只有在 triage 的 symptom 为空、或原话里出现数字时才跑。
        has_number = bool(re.search(r"\d", utterance))
        vitals_result = None
        if triage_result["symptom"] is None or has_number:
            vitals_result = extract_vitals(utterance)
            debug["vitals"] = dict(vitals_result)
        else:
            debug["vitals"] = None

        # ========== 第 3 步：时间解析 ==========
        time_result = None
        if any(word in utterance for word in _REMINDER_KEYWORDS):
            time_result = parse_time(utterance, now)
            debug["timeparse"] = dict(time_result)
        else:
            debug["timeparse"] = None

        # ========== 第 4 步：任务意图 ==========
        task_candidate = _build_task_candidate_from_intent(utterance)
        # 点名了具体机构，就优先给那家自己的官网；说的话既不是我们自有演示页
        # 覆盖的事（缴费、挂号、叫车），也不是某家机构，才退到部委/市卫健委
        # 的统一门户（医保、社保）。三层都空就继续往下走。
        official_candidate = _build_official_candidate(utterance)
        portal_candidate = None
        unknown_hospital_candidate = None
        if official_candidate is None:
            # 先看统一平台：老人说了城市（「我在北京想挂号」）就该给那个城市
            # 的平台，这比演示页和「没核实过」都有用。
            portal_candidate = _build_portal_candidate(utterance)
            if portal_candidate is None:
                unknown_hospital_candidate = _build_unknown_hospital_candidate(utterance)

        # ========== 第 5 步：组装候选（按优先级命中第一条就停） ==========
        # 顺序原则：先把「当场要处理」的说掉，再问细节。
        # danger 读数必须排在症状追问前面——老人说「血压 160/100，头有点晕」时，
        # 最该让他听见的是那个数字，不是「晕是转圈还是站不稳」。
        # 追问不会丢：它已写进 next_context["pending_question"]，下一轮接得上。
        # attention 级（如高压 150）不打断追问，先问清症状再提数值。

        # a. triage 的 escalate_to 为 "120" → security + call_emergency
        if triage_result["escalate_to"] == "120":
            emergency_text = "您先别动，坐着或者躺下，我这就打 120。"
            candidates.append({
                "speaker": "main",
                "text": emergency_text,
                "speak_text": emergency_text,
                "kind": "security",
                "priority": 100,
                "options": [],
            })
            actions.append({
                "tool": "call_emergency",
                "params": {"number": "120"},
                "need_confirm": False,
            })

        # b. triage 的 escalate_to 为 "family" → health + notify_family
        elif triage_result["escalate_to"] == "family":
            family_text = "我给您子女说一声您现在的样子，行吗？"
            candidates.append({
                "speaker": "main",
                "text": family_text,
                "speak_text": family_text,
                "kind": "health",
                "priority": 80,
                "options": [],
                "need_confirm": True,
            })
            actions.append({
                "tool": "notify_family",
                "params": {},
                "need_confirm": True,
            })

        # c. vitals 判 danger → 先报读数，再给动作
        elif vitals_result is not None and vitals_result["level"] == "danger":
            vc = _vitals_candidate(vitals_result)
            if vc:
                candidates.append(vc)
                actions.append({
                    "tool": "notify_family",
                    "params": {},
                    "need_confirm": True,
                })

        # d. triage 要追问，且还没升级 → main 候选，kind=health
        # 只有 observe（信息不够）时才先问；已经升到 remind/urgent 就不再拖，直接给动作。
        elif triage_result["followup"] and triage_result["level"] == "observe":
            candidates.append({
                "speaker": "main",
                "text": triage_result["followup"],
                "speak_text": triage_result["followup"],
                "kind": "health",
                "priority": 80,
                "options": triage_result.get("options", []),
                "need_confirm": triage_result["need_confirm"],
            })

        # e. vitals 判 attention → 排在上面的追问之后，报读数
        elif vitals_result is not None and vitals_result["level"] == "attention":
            vc = _vitals_candidate(vitals_result)
            if vc:
                candidates.append(vc)


        # d2. 识别到症状、但不用升级也不用再问 → 给一句安抚加一句可做的动作。
        # 不加这条会掉进兜底的「您说，我听着呢」，老人刚说头晕却像没听见。
        elif triage_result["symptom"] and triage_result["level"] == "observe":
            symptom = triage_result["symptom"]
            calm_text = {
                "头晕": "您先坐着别起来，靠一会儿。还想晕就躺下，跟我说一声。",
                "胸闷": "您先坐下，把窗户开开，慢慢喘气。难受加重就喊我。",
                "肚子疼": "您先坐着歇会儿，别吃凉的。疼得更厉害就跟我说。",
                "摔倒": "您先别急着站起来，扶着东西慢慢来。身上哪儿疼？",
                "发烧": "您先躺下歇着，多喝点温水。我过一会儿再问您。",
            }.get(symptom, "您先歇着，别着急，有不舒服就喊我。")
            candidates.append({
                "speaker": "main",
                "text": calm_text,
                "speak_text": calm_text,
                "kind": "health",
                "priority": 80,
                "options": [],
                "need_confirm": False,
            })

        # e. timeparse 有结果 → main 候选，kind=task
        elif time_result is not None and time_result.get("parsed") is not None:
            tc = _build_time_candidate(time_result, utterance, now)
            if tc:
                candidates.append(tc)
                if tc.get("need_confirm"):
                    actions.append({
                        "tool": "open_url",
                        "params": {"url": "confirm://time", "title": "确认提醒"},
                        "need_confirm": True,
                    })

        # f1. 点名了具体机构 → 给那家的官网（链接来自白名单，不问模型）
        elif official_candidate:
            candidates.append(official_candidate)
            actions.append(official_candidate["action"])

        # f2. 没点名机构、也不是我们自有演示页覆盖的事 → 给官方统一门户
        elif portal_candidate:
            candidates.append(portal_candidate)
            actions.append(portal_candidate["action"])

        # f2.5 点名了一家白名单里没有的医院 → 明说没核实过，指到 114 / 窗口
        elif unknown_hospital_candidate:
            candidates.append(unknown_hospital_candidate)

        # f. 办事意图命中 → main 候选，kind=task
        elif task_candidate:
            candidates.append(task_candidate)
            if task_candidate.get("action"):
                actions.append(task_candidate["action"])

        # g. 正面情绪词 → main 候选，kind=chat（先于安慰词，避免「高兴」被当低落接）
        elif _build_happy_candidate(utterance):
            candidates.append(_build_happy_candidate(utterance))

        # g2. 情绪词 → elf 候选，kind=comfort
        elif _build_emotion_candidate(utterance):
            candidates.append(_build_emotion_candidate(utterance))

        # h. 兜底话术（硬规则 3：绝不返回空的 replies）
        else:
            if scene == "elf":
                candidates.append({
                    "speaker": "elf",
                    "text": _FALLBACK_ELF,
                    "speak_text": _FALLBACK_ELF,
                    "kind": "chat",
                    "priority": 10,
                    "options": [],
                })
            else:
                candidates.append({
                    "speaker": "main",
                    "text": _FALLBACK_MAIN,
                    "speak_text": _FALLBACK_MAIN,
                    "kind": "chat",
                    "priority": 10,
                    "options": [],
                })

    # ========== 第 6 步：改写文本 ==========
    rewritten_candidates = []
    for c in candidates:
        role = c["speaker"]
        text = c["text"]
        styled = style_reply(text, role=role, use_llm=use_llm)
        rc = dict(c)
        rc["final_text"] = styled["final_text"] or text
        rc["text"] = rc["final_text"]  # 兼容旧字段名，值与 final_text 一致
        own_speak = c.get("speak_text")
        if own_speak and own_speak != text:
            # 候选自带的口语版播报（如中文数字读法）优先，不让改写覆盖。
            rc["speak_text"] = own_speak
        else:
            rc["speak_text"] = styled["speak_text"] or text
        rewritten_candidates.append(rc)

    # ========== 第 7 步：仲裁 ==========
    # need_confirm 时 is_transactional=True，否则按内容判断。
    any_need_confirm = any(c.get("need_confirm") for c in rewritten_candidates)
    is_tx = _is_transactional(utterance, any_need_confirm)
    arbitration_context = {
        "risk_level": risk_level,
        "is_transactional": is_tx,
        "turn_index": turn_index,
        "scene": scene,
    }
    arbitration_result = arbitrate(rewritten_candidates, arbitration_context)
    replies = arbitration_result["replies"]

    # 防骗阻断后如果仲裁把 reply 丢了，兜底补一条（硬规则 3）。
    if blocked and not replies:
        text = fraud_result["next_question"] or "这事不对劲，请马上挂掉电话。"
        replies = [{
            "speaker": "main",
            "text": text,
            "final_text": text,
            "speak_text": text,
            "kind": "security",
            "options": [],
        }]

    # 兜底：任何情况下 replies 不能为空（硬规则 3）。
    if not replies:
        if scene == "elf":
            replies = [{
                "speaker": "elf",
                "text": _FALLBACK_ELF,
                "final_text": _FALLBACK_ELF,
                "speak_text": _FALLBACK_ELF,
                "kind": "chat",
                "options": [],
            }]
        else:
            replies = [{
                "speaker": "main",
                "text": _FALLBACK_MAIN,
                "final_text": _FALLBACK_MAIN,
                "speak_text": _FALLBACK_MAIN,
                "kind": "chat",
                "options": [],
            }]

    # 补齐 final_text：任何一条 reply 都必须同时有 final_text 和 speak_text。
    for rep in replies:
        if not rep.get("final_text"):
            rep["final_text"] = rep.get("text") or rep.get("speak_text") or ""

    # ========== 第 8 步：回写上下文（多轮对话靠这个接上） ==========
    next_context = dict(ctx)
    next_context["turn_index"] = turn_index + 1
    next_context["now"] = now.isoformat()

    fraud_history_next = list(fraud_history) if isinstance(fraud_history, list) else []
    fraud_history_next.append({
        "utterance": utterance,
        "stage": fraud_result.get("stage", 0),
        "risk_level": fraud_result.get("risk_level", "none"),
        "action": fraud_result.get("action", "none"),
    })
    next_context["fraud_history"] = fraud_history_next[-20:]

    symptoms_next = list(history_symptoms) if isinstance(history_symptoms, list) else []
    triage_debug = debug.get("triage") or {}
    symptom_now = triage_debug.get("symptom")
    if symptom_now:
        today = now.date().isoformat()
        already = any(
            isinstance(x, dict) and x.get("symptom") == symptom_now and x.get("date") == today
            for x in symptoms_next
        )
        if not already:  # 同一天同一症状只记一次，别自己把自己喂成「反复发作」
            symptoms_next.append({"symptom": symptom_now, "date": today})
    next_context["history_symptoms"] = symptoms_next[-10:]

    # 追问中的症状留到下一轮用；已经给出结论就清掉，避免污染后续无关对话。
    if triage_debug.get("followup") and symptom_now:
        next_context["pending_symptom"] = symptom_now
        next_context["pending_question"] = triage_debug["followup"]
    else:
        next_context.pop("pending_symptom", None)
        next_context.pop("pending_question", None)

    # 当天对话记录，供小精灵日报汇总（A11）。后端不必自己攒。
    records = ctx.get("today_records")
    records = list(records) if isinstance(records, list) else []
    record = {"utterance": utterance}
    if risk_level in ("medium", "high"):
        record["type"] = "fraud"
        record["risk_level"] = risk_level
    elif symptom_now:
        record["type"] = "symptom"
        record["symptom"] = symptom_now
    elif actions:
        titles = [
            a.get("params", {}).get("title")
            for a in actions
            if a.get("tool") == "open_url"
        ]
        titles = [t for t in titles if t]
        if titles:
            record["type"] = "task"
            record["task"] = titles[0]
        else:
            record["type"] = "chat"
    else:
        record["type"] = "chat"
    records.append(record)
    next_context["today_records"] = records[-60:]

    return {
        "replies": replies,
        "actions": actions,
        "risk_level": risk_level,
        "blocked": blocked,
        "next_context": next_context,
        "suppressed": arbitration_result.get("suppressed", []),
        "debug": debug,
    }


def daily_report(context: dict | None = None) -> dict:
    """小精灵日报：把 context 里攒的当天记录收成两三句话。

    后端晚上定时调一次，把结果推到小精灵的气泡上即可。
    """
    ctx = context if isinstance(context, dict) else {}
    return build_daily_report(ctx.get("today_records"), ctx.get("profile"))