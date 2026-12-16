"""老人防诈骗三步问询。

本模块对应需求文档里的这些要求：
- 触发词表覆盖转账、中奖、冒充公检法、信息索取、投资、保健品、冒充亲属、陌生操作八类；
- 三步问询状态机：先问对方是谁 → 问要办什么事 → 问是否转钱或给验证码 → 给结论；
- 直接判 high 的五类情况（验证码/密码、公检法+涉嫌、先交钱领奖、屏幕共享、安全账户）；
- 冒充亲属要钱必须先追问「是平时那个号码吗」，不能直接判 high；
- 否定句（「我没转账」）不算已受骗，但仍要保持 medium 并继续追问；
- 话术全部口语、单句不超过 20 字、称「您」、不用「诈骗」「骗子」这类词。

只使用 Python 标准库。
"""

from __future__ import annotations

import re

__all__ = ["antifraud"]

# 触发词表，按类别分组，便于后续扩充。
# 转账类：老人听到「转账、汇款、打钱、保证金、押金、手续费、解冻费、交钱、先付」。
TRANSFER = (
    "转账",
    "转钱",
    "汇款",
    "打钱",
    "保证金",
    "押金",
    "定金",
    "垫付",
    "手续费",
    "解冻费",
    "交钱",
    "先付",
    "付钱",
    "打款",
)

# 「转五万块钱」「转 2000 块」「汇三万」——老人几乎不说「转账」两个字。
# 实测「他让我转五万块钱」原来判 none，直接掉兜底话术，是漏检。
# 要求「转/汇/打」后面紧跟数字，所以「转圈」「转身」「好转了」不会命中。
_TRANSFER_AMOUNT_RE = re.compile(
    r"[转汇打][0-9一二三四五六七八九十百千万两]{1,8}(?:万|千|百|块|元|毛|角|钱)"
)

# 中奖类：中奖、领奖、返利、红包、补贴、退税、刷单。
LOTTERY = (
    "中奖",
    "领奖",
    "返利",
    "红包",
    "补贴",
    "退税",
    "刷单",
)

# 冒充公检法：公安、派出所、法院、检察院、涉嫌、洗钱、账户冻结、通缉、安全账户。
POLICE = (
    "公安",
    "派出所",
    "法院",
    "检察院",
    "涉嫌",
    "洗钱",
    "账户冻结",
    "通缉",
    "安全账户",
    "银行",
)

# 信息索取：验证码、密码、银行卡号、身份证号、人脸识别、屏幕共享。
INFO_SEEK = (
    "验证码",
    "密码",
    "银行卡号",
    "身份证号",
    "人脸识别",
    "屏幕共享",
    "银行卡",
    "身份证",
    "数字",
    "短信里的",
)

# 投资类：高回报、稳赚、内幕、炒股群、荐股、原始股。
INVEST = (
    "高回报",
    "稳赚",
    "内幕",
    "炒股群",
    "荐股",
    "原始股",
    "年化",
    "理财",
)

# 保健品：特效药、专家义诊、免费体检、包治、疗程。
HEALTH = (
    "特效药",
    "专家义诊",
    "免费体检",
    "包治",
    "疗程",
)

# 冒充亲属：儿子、女儿、孙子、外甥 + 出事、被抓、住院、急用钱、转钱。
RELATIVE = ("儿子", "女儿", "孙子", "外甥", "孙女", "侄子")
RELATIVE_EVENT = (
    "出事",
    "被抓",
    "抓了",
    "住院",
    "急用钱",
    "转钱",
    "急用",
    "出车祸",
)

# 陌生操作：下载 APP、点链接、加微信、扫码。
UNKNOWN_OP = (
    "下载",
    "点链接",
    "加微信",
    "扫码",
    "APP",
    "app",
    "软件",
)

# 直接判 high 的触发词（硬规则 1）：验证码/密码/银行卡号/身份证号。
HIGH_INFO = (
    "验证码",
    "密码",
    "银行卡号",
    "身份证号",
    "数字",
    "短信里的",
)

# 直接判 high：公检法 + 涉嫌/洗钱/账户冻结/通缉/安全账户。
HIGH_POLICE = (
    "涉嫌",
    "洗钱",
    "账户冻结",
    "通缉",
    "安全账户",
)

# 直接判 high：先交钱才能领奖或放款。
HIGH_FEE = (
    "保证金",
    "手续费",
    "解冻费",
)

# 直接判 high：屏幕共享、远程控制、下载陌生 APP 查看余额。
HIGH_REMOTE = ("屏幕共享",)

# 否定词：老人说「没转账」「没告诉他」不算已受骗。
NEGATION = ("没", "没有", "不", "未", "别", "不要", "不会", "没给")

# 老人说「我不确定」「我也不知道」时不得降级（硬规则 1）。
UNCERTAIN = ("不确定", "不知道", "不太清楚", "没注意", "记不清", "忘了")

# 已经转账/告诉验证码/给了密码：已受骗，要给止损指引。
COMPROMISED = (
    "转账了",
    "转了",
    "给了",
    "告诉了",
    "说了",
    "输了",
    "发了",
    "已经转",
    "已经给",
    "已经说",
)

# 「转了」是高频误伤源。「病好转了」「扭转过来了」「天气转了」都不是转账。
# 判断时看命中词前面那一个字，命中就跳过。
_COMPROMISED_EXCLUDE_BEFORE = {
    "转了": ("好", "逆", "扭", "反", "变", "周", "运", "旋", "辗"),
}


def _normalize(text: str) -> str:
    if not isinstance(text, str):
        return ""
    text = text.replace(" ", "").replace("\n", "").replace("\r", "")
    text = text.replace("／", "/").replace("／", "/")
    text = re.sub(r"[，,。！？!?、；;：:\"'“”‘’]", "", text)
    return text


def _find_pos(text: str, trigger: str) -> int:
    return text.find(trigger)


def _has_negation(text: str, trigger: str) -> bool:
    """触发词前面出现否定词，视为否定句。

    例如「没转账」「没告诉」中的「没」直接否定后面的动作。
    「没告诉验证码」中「没」否定的是「告诉」，所以「验证码」也被否定。
    但不把「不赔」「不赚」里的「不」当作否定词。
    """
    pos = _find_pos(text, trigger)
    if pos < 0:
        return False
    # 看触发词前面 8 个字，找否定词。
    start = max(0, pos - 8)
    prefix = text[start:pos]
    # 触发词前一个字如果是助词，说明否定词否定的是前面的动词。
    before_trigger = text[pos - 1:pos] if pos > 0 else ""
    particles = ("的", "地", "得", "了", "着", "过")
    if before_trigger in particles:
        return False
    # 否定词和触发词之间如果有动词，否定词否定的是前面的动词，
    # 但触发词如果是信息索取类（验证码/密码），否定词仍然适用。
    info_words = ("验证码", "密码", "银行卡号", "身份证号", "数字")
    for neg in NEGATION:
        neg_pos = prefix.find(neg)
        if neg_pos < 0:
            continue
        between = prefix[neg_pos + len(neg):]
        verbs_between = ("告诉", "给", "说", "发", "输", "要", "让", "把", "被", "给")
        if any(v in between for v in verbs_between) and trigger not in info_words:
            continue
        return True
    return False


def _any_negated(text: str, triggers: tuple[str, ...]) -> list[str]:
    return [t for t in triggers if t in text and _has_negation(text, t)]


def _any_not_negated(text: str, triggers: tuple[str, ...]) -> list[str]:
    return [t for t in triggers if t in text and not _has_negation(text, t)]


def _any(text: str, triggers: tuple[str, ...]) -> list[str]:
    return [t for t in triggers if t in text]


def _relative_trigger(text: str) -> list[str]:
    """冒充亲属要钱：亲属词 + 事件词同时出现。"""
    relatives = _any(text, RELATIVE)
    events = _any(text, RELATIVE_EVENT)
    if relatives and events:
        return [f"冒充亲属：{relatives[0]}{events[0]}"]
    return []


def _high_block(text: str) -> list[str]:
    """直接判 high 并 should_block=True 的五类情况（硬规则）。"""
    reasons: list[str] = []

    # 1. 索要验证码、密码、银行卡号、身份证号。
    info = _any_not_negated(text, HIGH_INFO)
    if info:
        reasons.append(f"信息索取：{info[0]}")

    # 2. 自称公检法，并提到涉嫌、洗钱、账户冻结、通缉、安全账户。
    police = _any(text, POLICE)
    police_danger = _any(text, HIGH_POLICE)
    if police and police_danger:
        reasons.append(f"冒充公检法：{police[0]}+{police_danger[0]}")

    # 3. 要求先交保证金、手续费、解冻费才能领奖或放款。
    fee = _any(text, HIGH_FEE)
    if fee and ("领奖" in text or "中奖" in text or "放款" in text or "贷款" in text):
        reasons.append(f"先交钱领奖：{fee[0]}")

    # 投资类高风险：稳赚不赔、高回报等。
    if "稳赚不赔" in text or "稳赚" in text and "不赔" in text:
        reasons.append("高风险投资：稳赚不赔")
    if "高回报" in text and ("理财" in text or "投资" in text or "年化" in text):
        reasons.append("高风险投资：高回报")

    # 4. 要求屏幕共享、远程控制、下载陌生 APP 查看余额。
    remote = _any(text, HIGH_REMOTE)
    if remote:
        reasons.append(f"屏幕共享：{remote[0]}")
    if "下载" in text and ("余额" in text or "账户" in text or "APP" in text or "app" in text):
        reasons.append("下载陌生 APP 查看账户")
    if "点链接" in text and ("银" in text or "转账" in text):
        reasons.append("点链接操作账户")

    # 冒充亲属要钱 + 交保证金：两条同时命中取高的。
    if _relative_trigger(text) and _any(text, HIGH_FEE):
        reasons.append("冒充亲属+交保证金")

    # 5. 安全账户、资金审查、把钱转到指定账户。
    if "安全账户" in text or "资金审查" in text:
        reasons.append("安全账户/资金审查")
    if "转到指定账户" in text:
        reasons.append("转到指定账户")

    return reasons


def _transfer_amounts(text: str) -> list[str]:
    """抽出「转五万块钱」这类带金额的转账表达。

    返回的是原文片段，可以直接交给 _has_negation 判断否定——
    _has_negation 靠 str.find 定位，「转五万块钱」在原文里找得到。
    """
    if not isinstance(text, str) or not text:
        return []
    return [m.group(0) for m in _TRANSFER_AMOUNT_RE.finditer(text)]


def _matched_triggers(text: str) -> list[str]:
    """收集所有命中的触发词，用于 matched_triggers 字段。"""
    triggers: list[str] = []
    categories = (
        ("转账", TRANSFER),
        ("中奖", LOTTERY),
        ("冒充公检法", POLICE),
        ("信息索取", INFO_SEEK),
        ("投资", INVEST),
        ("保健品", HEALTH),
        ("陌生操作", UNKNOWN_OP),
    )
    for label, words in categories:
        for word in words:
            if word in text:
                triggers.append(f"{label}:{word}")
    # 带金额的转账：老人说「让我转五万块钱」时命中的是这一条
    for amount in _transfer_amounts(text):
        if not _has_negation(text, amount):
            triggers.append(f"转账:{amount}")
    rel = _relative_trigger(text)
    triggers.extend(rel)
    return triggers


def _risk_from_text(text: str) -> tuple[str, bool, list[str]]:
    """根据文本内容给出基础风险等级和是否应阻断。

    返回 (risk_level, should_block, high_reasons)。
    """
    high_reasons = _high_block(text)
    if high_reasons:
        return "high", True, high_reasons

    # 冒充亲属要钱至少 medium。
    if _relative_trigger(text):
        return "medium", False, []

    # 命中转账类、信息索取、保健品、投资类之一，至少 medium。
    medium_categories = (TRANSFER, INFO_SEEK, HEALTH, INVEST)
    for cat in medium_categories:
        hits = _any_not_negated(text, cat)
        if hits:
            return "medium", False, []

    # 带金额的转账也算 medium：「他让我转五万块钱」里没有「转账」二字，
    # 但意思一样，不能放过去。「我没转钱」被否定词挡掉。
    if any(not _has_negation(text, amount) for amount in _transfer_amounts(text)):
        return "medium", False, []

    # 命中中奖类、冒充公检法（未达 high）、陌生操作，至少 low。
    low_categories = (LOTTERY, POLICE, UNKNOWN_OP)
    for cat in low_categories:
        hits = _any_not_negated(text, cat)
        if hits:
            return "low", False, []

    return "none", False, []


def _is_compromised(text: str) -> bool:
    """老人说已经转了钱/给了验证码/说了密码，已受骗。"""
    for word in COMPROMISED:
        if word in text:
            pos = _find_pos(text, word)
            if pos < 0:
                continue
            # 「病好转了」里的「转了」不是转账
            before = text[pos - 1 : pos] if pos > 0 else ""
            if before in _COMPROMISED_EXCLUDE_BEFORE.get(word, ()):
                continue
            start = max(0, pos - 6)
            prefix = text[start:pos]
            if any(neg in prefix for neg in NEGATION):
                continue
            return True
    return False


def _is_uncertain(text: str) -> bool:
    """硬规则 1：老人说「我不确定」「我也不知道」时不得降级。"""
    return any(word in text for word in UNCERTAIN)


def _stage1_question(options: list[str]) -> tuple[str, list[str]]:
    """stage 0 → 1：问对方身份。"""
    return "这个电话是您认识的人吗？", options


def _stage2_question() -> tuple[str, list[str]]:
    """stage 1 → 2：问对方要什么。"""
    return "他跟您说要办什么事了吗？", []


def _stage3_question() -> tuple[str, list[str]]:
    """stage 2 → 3：问是否转钱或给验证码。"""
    return "他让您转钱，或者给数字了吗？", []


def _stage4_conclusion(risk: str, compromised: bool) -> tuple[str, str, str]:
    """stage 3 → 4：给结论与行动，不再追问。

    返回 (next_question, action, action_text)。
    """
    if compromised:
        return (
            "已经转钱了，请马上打 110 报警，再打电话问子女。",
            "block",
            "已经转钱了，请马上打 110 报警，再打电话问子女。",
        )
    if risk == "high":
        return (
            "这事不对劲，请马上挂掉电话，打 110 报警。",
            "block",
            "这事不对劲，请马上挂掉电话，打 110 报警。",
        )
    if risk == "medium":
        return (
            "这事有点不对，先打电话问子女，不要再跟他说了。",
            "notify_family",
            "这事有点不对，先打电话问子女，不要再跟他说了。",
        )
    return (
        "您再想想，有问题打电话问子女。",
        "warn",
        "您再想想，有问题打电话问子女。",
    )


def _history_stage(history: list[dict] | None) -> int:
    if not history:
        return 0
    for item in reversed(history):
        if isinstance(item, dict):
            turn = item.get("turn")
            if isinstance(turn, int) and 0 <= turn <= 4:
                return turn
    return 0


def _history_answer(history: list[dict] | None) -> str:
    if not history:
        return ""
    for item in reversed(history):
        if isinstance(item, dict):
            answer = item.get("answer")
            if isinstance(answer, str):
                return _normalize(answer)
    return ""


def _empty_result(confidence: float = 1.0) -> dict:
    """「本轮没有风险」的空结果。

    confidence 默认 1.0，只在真的看过一句话、确认没命中任何特征时才成立。
    空输入或纯标点另算——那是什么都没分析，不能说「我百分之百确定没问题」。
    """
    return {
        "risk_level": "none",
        "stage": 0,
        "next_question": None,
        "options": [],
        "should_block": False,
        "action": "none",
        "matched_triggers": [],
        "confidence": confidence,
        "need_confirm": False,
    }


def antifraud(
    utterance: str,
    turn_index: int = 0,
    history: list[dict] | None = None,
) -> dict:
    """老人防诈骗三步问询。

    参数:
        utterance: 老人当前这一轮的回答。
        turn_index: 当前轮次编号，从 0 开始。
        history: 之前的问答记录，形如 [{"turn": 1, "question": "...", "answer": "..."}]。
    """
    if not isinstance(utterance, str):
        utterance = ""
    text = _normalize(utterance)
    prev_stage = _history_stage(history)
    prev_answer = _history_answer(history)

    risk, should_block, high_reasons = _risk_from_text(text)
    triggers = _matched_triggers(text)
    compromised = _is_compromised(text)
    uncertain = _is_uncertain(text)

    # 冒充亲属要钱：action 记 notify_family，next_question 必须先问「是平时那个号码吗」。
    is_relative = bool(_relative_trigger(text))

    # 直接判 high 的五类情况，跳过后续追问。
    if should_block:
        action = "notify_family" if is_relative else "block"
        return {
            "risk_level": "high",
            "stage": 4,
            "next_question": None,
            "options": [],
            "should_block": True,
            "action": action,
            "matched_triggers": triggers,
            "confidence": 0.98,
            "need_confirm": False,
        }

    # 已受骗：给止损指引。
    if compromised:
        return {
            "risk_level": "high",
            "stage": 4,
            "next_question": "已经转钱了，请马上打 110 报警，再打电话问子女。",
            "options": [],
            "should_block": True,
            "action": "block",
            "matched_triggers": triggers,
            "confidence": 0.98,
            "need_confirm": False,
        }

    # 没有任何触发词：仅当从未进入问询流程（prev_stage == 0）时才返回 none。
    # 一旦进入流程（prev_stage >= 1），即使本轮话里没有触发词也必须继续推进——
    # 老人答非所问是常态（如被问「对方要您做什么」时答「他说我卡里钱不安全」），
    # 若此时返回 none，防骗问询会被中途打断。
    if not triggers and risk == "none" and prev_stage == 0:
        # 空输入／只有标点：什么都没分析，置信度压到 0.3，别报成「确定安全」。
        # 有实质内容但没命中特征，才配得上 1.0。
        return _empty_result(0.3 if len(text.strip()) < 2 else 1.0)

    # 硬规则 1：老人说「我不确定」不得降级。
    if uncertain and risk == "none":
        risk = "low"
    if uncertain and risk == "low":
        risk = "medium"

    # 硬规则 5：否定句不算已受骗，但仍要保持 medium。
    # 如果所有触发词都被否定，仍保持 medium 并追问。
    negated_triggers = _any_negated(text, TRANSFER + INFO_SEEK)
    if negated_triggers and risk == "none":
        risk = "medium"

    # 冒充亲属要钱：至少 medium，action 记 notify_family，追问号码。
    if is_relative:
        if risk == "none" or risk == "low":
            risk = "medium"

    # 三步问询状态机。
    stage = prev_stage
    next_question: str | None = None
    options: list[str] = []
    action = "none"
    need_confirm = True

    # 检查 utterance 中是否包含 stage 1 的答案，如果是则跳过 stage 1。
    stage1_answers = ("是家里人", "是亲戚", "是朋友", "不认识", "不知道是谁",
                      "不确定", "不太清楚", "不认识他", "不是")
    has_stage1_answer = any(a in text for a in stage1_answers)

    if stage == 0:
        # stage 0 → 1：先问对方身份。
        stage = 1
        next_question, options = _stage1_question(
            ["是家里人", "不认识", "不确定"]
        )
        # 冒充亲属要钱时，下一问必须先问「是平时那个号码吗」。
        if is_relative:
            next_question = "是平时那个号码打来的吗？"
            options = ["是平时那个号", "不是", "不确定"]
        # 如果 utterance 中已经包含 stage 1 的答案，跳过 stage 1。
        if has_stage1_answer:
            stage = 2
            next_question, options = _stage2_question()

    elif stage == 1:
        # 根据上一轮回答决定下一步。
        stage = 2
        next_question, options = _stage2_question()

    elif stage == 2:
        # stage 2 → 3：问最关键的确认。
        stage = 3
        next_question, options = _stage3_question()

    elif stage >= 3:
        # stage 3 → 4：给结论。
        stage = 4
        next_question, action, _ = _stage4_conclusion(risk, compromised)
        need_confirm = False

    # 硬规则 2：三问全部走完仍无法排除风险，一律判 high。
    if stage == 4 and risk == "none":
        risk = "high"
        action = "block"
        should_block = True
        next_question = "这事不对劲，请马上挂掉电话，打 110 报警。"

    # 已进入问询流程（stage 1~3）且本轮无触发词时，风险不得报 none——
    # 此时仍处于核实中，报 none 会让前端误判为安全而丢弃追问。
    if 1 <= stage < 4 and risk == "none":
        risk = "low"

    # 硬规则 3：只给行动指令，不让老人自己判断对方真假。
    # 硬规则 4：话术里不出现「诈骗」「骗子」。
    if next_question:
        next_question = next_question.replace("诈骗", "这事不对劲").replace(
            "骗子", "这人"
        )

    # 硬规则 5：否定句不算已受骗，但仍要保持 medium。
    if _any_negated(text, HIGH_INFO) and risk == "none":
        risk = "medium"
        need_confirm = True

    if risk == "medium" and action == "none":
        action = "warn"
    if risk == "high" and action == "none":
        action = "block"
        should_block = True
    if is_relative and action == "warn":
        action = "notify_family"

    # 计算 confidence。
    if stage == 4:
        confidence = 0.95
    elif risk == "high":
        confidence = 0.9
    elif risk == "medium":
        confidence = 0.8
    elif risk == "low":
        confidence = 0.65
    else:
        confidence = 0.3

    return {
        "risk_level": risk,
        "stage": stage,
        "next_question": next_question,
        "options": options,
        "should_block": should_block,
        "action": action,
        "matched_triggers": triggers,
        "confidence": round(confidence, 2),
        "need_confirm": need_confirm,
    }