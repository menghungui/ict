# -*- coding: utf-8 -*-
"""血压这一句，v2 自己接（2026-11-24）。

文件为什么不叫 vitals
--------------------
主线 `algo/vitals.py` 已经叫这个名字，而 `v2api` 在 `sys.path` 前面。
第一次就叫了 `vitals.py`，结果主线 `orchestrator.py` 的
`from vitals import extract_vitals` 直接 ImportError，整套算法 500。
改叫 bpvitals，名字丑一点，但不撞。

为什么要单开一层
----------------
核验时端到端跑了一句：

    老人：「血压 145 92」
    小智：「高压 145，有点高。另一个数没听清，您再量一遍。」

这句出自主线 `D:\\ylzs\\backend\\algo/vitals.py` —— 它认结构化的两种说法
（「高压 145 低压 92」「145/92」），但老人最顺口的**两个数连着说**
（「145 92」）只被认成第一个，第二个当没听见。

于是老人量完一次，被要求再量一次。他量的是对的，是机器没听懂。
一天三次这么来，他就不记了 —— 而这张纸（health.html）全靠这句原话。

主线是只读的，所以在这一层接管。规矩不变：
  · 要两个数都在人的血压范围里、高压比低压大、脉压差像个真值，才认；
  · 只听到一个数就问他另一个，不替他填；
  · 分级照《中国高血压防治指南》的档，不自己发明；
  · 数越界（180/110 以上）不给「再观察观察」这种话。

数据从哪来 —— 这一层不存数。老人说的话由 app.js 存进本机 `ylzs_log`，
health.html 从那儿抽。这儿只负责「听懂 + 说对话」。
"""

import re

# 依据。用中国疾控中心慢病防治栏目（已实测 HTTP 200）。
# 不给深层文章：文章会改版会删，404 比没依据更坏。
_SRC = {
    "org": "中国疾病预防控制中心 · 慢性病防治",
    "url": "https://www.chinacdc.cn/jkzt/",
    "why": "高血压分级与家庭自测血压的做法，见《中国高血压防治指南》与疾控科普",
}

# 说话得有血压语境，否则「我今年 78 岁，住 3 楼」也能凑出一对数。
_CTX_WORDS = ("血压", "高压", "低压", "汞柱", "mmhg", "MMHG", "量了", "量过")

# 已经在难受的，别在这儿接 —— 让急症层先说。
# 「血压 180，头疼得厉害」这种，头疼比记录要紧。
# 单字「晕」也拦。「血压 145 92，有点晕」这种，晕比数要紧 ——
# 数记不记都在原话里（health.html 从原话抽），人先得当回事。
_SICK_WORDS = ("头疼", "头痛", "头晕", "晕", "头昏", "胸闷", "胸口", "心慌", "喘不上",
               "恶心", "吐了", "看不清", "说话不利索", "半边", "麻")


def _plau(a, b):
    """一对数像不像血压。四条同时成立才认。

    高压 70–260、低压 40–160、高压比低压大、脉压差 15–120。
    「78 岁」「3 楼」「200 块钱」「走了 3000 步」「一天 12 片」都被挡在外面。
    漏一次真读数，比把岁数当血压说出去强得多。
    """
    return (70 <= a <= 260 and 40 <= b <= 160 and a > b
            and 15 <= (a - b) <= 120)


def parse(s):
    """从一句话里抠出一对血压。

    返回 (高压, 低压)。只有高压时返回 (高压, None)。什么都没有返回 (None, None)。
    """
    if not s:
        return (None, None)
    t = str(s)

    # ① 明说「高压…低压…」
    m = re.search(r"高压\s*(\d{2,3})[^\d]{0,8}?低压\s*(\d{2,3})", t)
    if m and _plau(int(m.group(1)), int(m.group(2))):
        return (int(m.group(1)), int(m.group(2)))

    # ② 两个数连写：「145 92」「145/92」「145，92」「145 到 92」
    for mm in re.finditer(r"(\d{2,3})\s*[/、，,\-~至到]{0,2}\s*(\d{2,3})", t):
        a, b = int(mm.group(1)), int(mm.group(2))
        if _plau(a, b):
            return (a, b)

    # ③ 只听到一个：「血压 145」「高压 145」
    m = re.search(r"(?:高压|血压|低压)\s*(\d{2,3})", t)
    if m:
        v = int(m.group(1))
        if 70 <= v <= 260:
            # 「血压 145」—— 是个高压的样子；「低压 95」—— 是个低压的样子
            if "低压" in t and v <= 160:
                return (None, v)
            return (v, None)
    return (None, None)


def _grade(sys_v, dia_v):
    """按指南分档。返回 (档位, 判定话)。"""
    hi = max(sys_v or 0, dia_v or 0)
    if (sys_v and sys_v >= 180) or (dia_v and dia_v >= 110):
        return "3", "太高了"
    if (sys_v and sys_v >= 160) or (dia_v and dia_v >= 100):
        return "2", "很高"
    if (sys_v and sys_v >= 140) or (dia_v and dia_v >= 90):
        return "1", "偏高"
    if (sys_v and sys_v < 90) or (dia_v and dia_v < 60):
        return "low", "偏低"
    if hi >= 120:
        return "normal_high", "还行"
    return "normal", "正常"


def inspect(text, s=None):
    """命中返回一条 guard 能吃的回复，否则 None。"""
    s = s if s is not None else text
    if not s:
        return None
    low = s.lower()

    # 得有血压语境。「血压高吃什么」这种问吃法的，交给常识库/社交层。
    if not any(w in low for w in _CTX_WORDS):
        return None
    # 已经在难受的，让急症层先说
    if any(w in s for w in _SICK_WORDS):
        return None

    sys_v, dia_v = parse(s)
    if sys_v is None and dia_v is None:
        # 提了血压但没给数 —— 「我血压有点高」这种，交给下面的层去接
        return None

    # 只有一半：不替他填另一个数
    if dia_v is None:
        say = ("高压 %d 记下了。\n低压是多少？再量一遍，两个数我一起记上。"
               % sys_v)
        return {
            "kind": "vitals", "id": "bp_half", "cat": "health",
            "hit": "血压一半", "say": say, "speak": say.replace("\n", ""),
            "options": ["再量一次"], "over": ("fallback", "bp"),
            "src": dict(_SRC),
        }
    if sys_v is None:
        say = ("低压 %d 记下了。\n高压那个数是多少？您再说一遍我记上。"
               % dia_v)
        return {
            "kind": "vitals", "id": "bp_half_low", "cat": "health",
            "hit": "血压一半", "say": say, "speak": say.replace("\n", ""),
            "options": ["再量一次"], "over": ("fallback", "bp"),
            "src": dict(_SRC),
        }

    lvl, word = _grade(sys_v, dia_v)
    pair = "%d / %d" % (sys_v, dia_v)

    if lvl == "3":
        say = ("%s，这个数太高了，不能等。\n"
               "**现在就找人**：身边有人就叫他过来；没人就拨给您孩子，或者打 120。\n"
               "坐着别动，别自己下楼。" % pair)
        act = [{"tool": "emergency_120"}, {"tool": "notify_family",
                                           "params": {"reason": "血压过高"}}]
    elif lvl == "2":
        say = ("%s，这个数很高。\n"
               "**坐着歇五分钟再量一遍**，别刚爬完楼、别刚生完气就量。\n"
               "第二遍还这么高，今天就给医生打个电话问一句。" % pair)
        act = []
    elif lvl == "1":
        say = ("%s，偏高了。\n"
               "先坐五分钟再量一遍 —— 刚走完路、刚生完气，数会虚高。\n"
               "两遍都过 140，就记下来，复查时给医生看。" % pair)
        act = []
    elif lvl == "low":
        say = ("%s，偏低了。\n"
               "起身慢一点，先坐下，喝口温水。\n"
               "要是眼前发黑、站不住，就躺着把腿垫高，让人过来看看。" % pair)
        act = []
    else:
        say = ("%s，这个数还行。\n"
               "记下了。您每天差不多时候量，数才好比。" % pair)
        act = []

    out = {
        "kind": "vitals", "id": "bp_" + lvl, "cat": "health",
        "hit": "血压读数", "say": say, "speak": say.replace("\n", "").replace("**", ""),
        "options": [], "over": ("fallback", "comfort", "bp"),
        "src": dict(_SRC),
    }
    if act:
        out["actions"] = act
    return out


def count():
    """材料里报一句「血压这一层管几档」。"""
    return 6
