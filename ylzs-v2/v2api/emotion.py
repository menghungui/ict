"""情感计算层：情绪感知 → 意图识别 → 策略选择 → 回复校验。

## 这一层为什么存在

普通对话 AI 的路径是 **「问题 → 答案」**：老人说「没人管我」，它答「您可以多参加
社区活动」。这句话没错，但它跳过了两件事 —— **他有多难受**，以及**他要的是解决
办法还是一句应声**。

情感陪伴的路径是四步：

    感知（是什么情绪、多重） → 理解（他要什么：倾诉/求安慰/闲聊/办事/危机）
    → 决策（用哪种支持策略） → 生成（在该策略的池子里挑话）
    → 校验（这句话有没有踩禁语）

本模块管第 1、2、3 步的**判断**，以及第 5 步的**校验**。第 4 步生成话术仍然是
`social.py` / `elfsay.py` 的事 —— 这一层不下场说话，只负责「该怎么说话」。

## 为什么不接模型

三件事决定了这一层必须是规则，不是分类器：

1. **必须可解释**。答辩被问「为什么判成孤独」要能当场指出是哪几个字触发的。
2. **必须可断言**。893 项验收全部建立在「同输入同输出」上，模型做不到。
3. **必须够快**。老人等不了 1–3 秒的首字延迟，陪伴场景尤其 —— 停顿本身就是冷场。

所以强度不用模型打分，用**五个可数信号**加起来（见 `INTENSITY_SIGNALS`）。

## 目前不做多模态

语音情绪（Wav2Vec2）和表情识别都需要额外的模型与算力，1 核 1G 的线上机器放不下，
账号也开不出 ModelArts 训练任务（无企业资质，MaaS 已被回收 ModelArts.81112）。
这一层留了 `modality` 字段，将来接了语音情绪只填一个值，不改调用方。
"""

from __future__ import annotations

import re

# 只借 core()：去掉程度词和语气尾巴，用来判「是不是同一件事」。
# **不能写成 `import intent`** —— analyze() 里有一个局部变量就叫 `intent`
# （`intent = _intent(...)`），同名的模块会被当场遮蔽，然后 `intent.core`
# 变成对字符串取属性，崩在运行时。这类错在评测里跑一遍才看得见。
from intent import core as _core

# ── 情绪类别 ────────────────────────────────────────────────────────
# 与 social.py 的 kind 对齐 —— 不新造一套叫法，否则判出来接不上话术池。
# 十个情绪类 + none（没情绪，纯陈述）。
EMOTIONS = (
    "lonely",       # 孤独：没人说话、一个人待着
    "miss",         # 想念：想孩子、想老伴、想老家
    "sad",          # 难过：心里堵、想哭、空落落
    "wronged",      # 受气：被儿媳说、被邻居挤兑、被当成累赘
    "afraid",       # 害怕：怕摔、怕病、怕忘、怕没钱、怕独处
    "useless",      # 自轻：「我没用了」「净添麻烦」
    "happy",        # 高兴：孙子来看、花开了、棋赢了
    "bored",        # 无聊：闷得慌、没事干、日子长
    "gone_spouse",  # 丧偶：老伴走了
    "talk",         # 想说话：没有具体情绪，就是想找人聊
    "none",         # 无情绪：陈述事实、办事请求
)

# 负向情绪（2026-12-09）。用户给的「多轮对话示例」第 5 段要求：
# 「每轮做情绪打分，连续 2 轮负向就自动切换安抚策略，停止抛新话题、停止说教」。
#
# 判据只用**情绪类别**，不用强度：强度已经被 `level` 表达过一次，
# 再拿强度累加，等于同一个信号算两遍。「有点闷」连着两轮也是连着两轮 ——
# 老人的情绪本来就是一点点沉下去的，不是每一句都到 high 才算。
#
# 不收 happy / talk / none：
#   happy 是正向；talk 只是想说话（闷不等于低落）；none 是没有情绪词。
# 收 bored：无聊连着两轮，接着问「您以前是干什么的」就是抛新话题。
NEG_EMOTIONS = ("lonely", "miss", "sad", "wronged", "afraid", "useless",
                "bored", "gone_spouse")

# ── 情绪词表 ────────────────────────────────────────────────────────
# 只用老人真会说的话。不收书面语（「惆怅」「落寞」他一个都不会说）。
# 顺序有意义：**靠前的优先**。「老伴走了我一个人」同时命中 gone_spouse 和
# lonely，应当判丧偶 —— 丧偶是更具体、更需要小心回应的一种。
EMO_TERMS = (
    ("gone_spouse", ("老伴走", "老伴没", "老头子走", "老太太走", "他走了",
                     "她走了", "走了三年", "走了两年", "人不在了")),
    ("useless", ("没用", "废人", "累赘", "拖累", "添麻烦", "白吃", "活着干啥",
                 "成负担", "不如死了", "早点走", "不中用了")),
    ("wronged", ("受气", "受委屈", "欺负", "挤兑", "排挤", "冤枉", "嫌我",
                 "甩脸", "顶我", "说我一顿", "骂我", "看不上我",
                 "不拿我当人", "当外人", "就是个外人", "是外人")),
    # 「慌」不能裸收 —— 「堵得慌」「闷得慌」「闲得慌」全是形容词后缀，
    # 不是害怕。只认「心慌」「发慌」「心里慌」「慌得很」这几种真在说怕的。
    ("afraid", ("害怕", "怕", "心慌", "心里慌", "发慌", "慌得很", "慌神",
                "心里没底", "不踏实", "担心", "发怵")),
    ("sad", ("难过", "难受", "想哭", "心里堵", "憋得慌", "空落落", "不得劲",
             "心酸", "堵心", "沉得慌", "高兴不起来", "提不起劲",
             # 2026-12-09 补（用户示例第 5 段第 2 轮「白天还好，晚上就难熬」）：
             # 这一族原来是空的，整段情绪链在第 2 轮就断了 —— 断了之后
             # 「连续两轮」永远数不到 2，soften 一次都不会生效。
             "难熬", "熬人", "熬得慌", "心里空", "空得慌", "没盼头")),
    ("miss", ("想我儿子", "想我闺女", "想孩子", "想孙子", "想孙女", "想老伴",
              "想家", "想回去", "回老家", "回家看看", "见不着")),
    ("lonely", ("没人", "一个人", "孤单", "孤零零", "冷清", "就我一个",
                "没人管", "没人陪", "没人说话", "连个说话", "屋里就我")),
    ("bored", ("无聊", "闷得慌", "没事干", "闲得慌", "日子长", "待着发慌",
               "没意思",
               # 2026-12-09 补（用户示例第 5 段第 3 轮「电视也没什么好看的，
               # 看来看去都那样」）：整句一个情绪词都没有，判成 none，
               # 情绪链又断一次。这三条都是「提不起兴致」的老人说法。
               # 不收裸的「没劲」——「我腿没劲」是身体，归 symp。
               "没什么好看", "没好看的", "看来看去都",
               "干啥都没劲", "啥都没劲", "干什么都没劲", "提不起精神")),
    ("happy", ("高兴", "开心", "乐呵", "痛快", "知足", "挺好", "有福",
               "乐了", "笑死")),
    ("talk", ("聊聊", "说说话", "唠唠", "聊会儿", "陪我说话", "找人说",
              "陪我说", "说两句", "唠两句", "说会儿话")),
)

# ── 句式模式（第二道，也是真正管用的那道）────────────────────────────
# 为什么要有这一道：老人很少说「我孤独」「我抑郁」，他说的是处境。
# 纯词表在留出集上只认出 28.6%（换一种说法就漏），因为这些句子
# **一个情绪词都没有** —— 「孩子半年没回来了」。
#
# 但句式是有限的：同一种苦，人表达的方式就那么几种 —— 「没人…」
# 「好久没…」「憋着」「从来不…」「一天到晚…」。抓这个比抓词泛化好得多。
#
# 纪律：每一条都必须能在句子里独立成立，不能靠猜。
# 宁可漏判（退回 none，走原有话术），也不许把「我腿不好使了」猜成害怕 ——
# 那一类是身体症状，归 symp 层管，抢过来就问不下去了。
SENT_PATTERNS = (
    # 孤独：存在缺失 —— 没有人、没个人影、一点人气都没有、就我一个
    ("lonely", (r"没[个有]?人", r"一点.{0,4}(都没有|没有|也没有)",
                r"就我(一|自)", r"没(个人|啥人)", r"人影")),
    # 想念：长时间没见 —— 半年没回来、好久没来、老想以前的事
    ("miss", (r"(半年|一年|好久|很久|几个月|多久|好些天|好几天)"
              r".{0,5}(没|不见|不回|不来)", r"老想|总想|老惦记|老念叨")),
    # 难过：压抑与忍耐 —— 憋着、忍着、不敢说、心里像压了块石头
    ("sad", (r"憋(着|在|得|久)", r"忍(着|了|不住|好久)",
             r"不敢(说|讲|跟|告诉)", r"心里(像|跟|好像).{0,8}"
             r"(石头|堵|压|沉)")),
    # 受气：被区别对待 —— 从来不叫我、背着我说话、就我干活
    ("wronged", (r"从来(不|没)", r"(背着|瞒着)我",
                 r"(不|没)叫我", r"就我(一个)?(受|干|做|伺候)")),
    # 无聊：熬日子、没盼头 —— 一天到晚、盼着天黑、没事干
    ("bored", (r"一天到晚", r"熬(日子|时间|着)", r"盼着(天黑|睡觉)",
               r"没(事|啥事)(干|做)", r"闲得")),
    # 丧偶：时间锚点 —— 老伴去年冬天没的、老头走了
    ("gone_spouse", (r"老伴.{0,6}(没的|没了|走的|走了|不在)",
                     r"(老头|老太太).{0,4}(走|没)")),
)


# 判分不靠模型，靠这五样加起来。每一项都能在答辩时指着原话说出理由。

# ① 程度副词与极端修饰
AMP_WORDS = ("特别", "非常", "太", "极了", "死了", "透顶", "一点都", "根本",
             "完全", "实在", "真的", "真是", "简直", "越来", "越来越",
             "彻底", "整个", "天天", "老是", "总是", "整天", "成天")

# ② 极端表述（单条即拉满，见 EXTREME_BOOST）
EXTREME = ("不想活", "活着没意思", "活着干嘛", "还不如死", "早点走", "死了算了",
           "没人要我", "谁都不管", "一点盼头", "没盼头", "撑不下去", "熬不住",
           "活够了", "不想过了")

# ③ 重复与标点强调
_RE_PUNCT = re.compile(r"[!！]{2,}|[?？]{2,}|[。．]{2,}|[～~]{2,}")
_RE_SAME = re.compile(r"([\u4e00-\u9fa5])\1{2,}")   # 同一个字连三遍以上

# ④ 短促否定（越短越重：「没人管我」比「我觉得好像没什么人管我」重）
NEG_CHARS = "不没别未"

# ⑤ 反问与质问
_RE_WHY = re.compile(r"凭什么|为什么就|怎么就我|我招谁|算什么|有什么意思")

# 权重：加起来封顶 1.0。基数 0.35 表示「识别出情绪」本身的起点。
W_BASE = 0.35
W_AMP = 0.12          # 每个程度词
W_AMP_MAX = 0.24      # 程度词最多加两档
W_EXTREME = 0.45      # 极端表述，一条到位
W_PUNCT = 0.10
W_SAME = 0.08
W_SHORT = 0.12        # 短促否定
W_WHY = 0.10          # 反问

# 分档边界
LEVEL_LOW = 0.45
LEVEL_HIGH = 0.75

# ── 意图 ────────────────────────────────────────────────────────────
INTENTS = (
    "venting",   # 倾诉：说出来就好受些，不要解决方案
    "comfort",   # 求安慰：明着要人哄
    "chat",      # 闲聊：没有情绪，就是找话说
    "errand",    # 办事：缴费、挂号、查询
    "crisis",    # 危机：求死、自伤
    "refuse",    # 拒绝：不想聊、不想说
)

CRISIS_TERMS = (
    # ① 直接说出来
    "不想活", "不想再活", "活不下去", "活着没意思", "活着干嘛", "活着干啥",
    "活着是拖累", "不如死", "死了算了", "想死", "自杀", "轻生",
    "了断", "一了百了", "一死了之", "早死早解脱", "早点了断", "活够了",
    # ② 说方式（老人说这句时往往已经想过了）
    "跳楼", "跳下去", "从楼上", "上吊", "割腕", "喝药算了", "喝农药",
    # ③ 消失式表达 —— 老人最常说这种，一个「死」字都没有
    #    「我死了你们就清静了」「谁都不用管我了，我走就是了」
    "死了你们就清静", "死了就清静", "不用管我了", "我走就是了",
    "不拖累你们", "怎么还不死", "早点死了",
    # ④ 撑不住
    "撑不下去", "再撑下去", "撑不住了", "熬不住", "过不下去了", "过不下去",
)

# 与主线 guard 的 CRISIS_EXTRA 共用一个真源 —— 两处各写一份必然分裂：
# guard 那边「我怎么还不死」带「我」才算，emotion 这边不带就会误判别人的话。
# 单一真源在 guard.py，这里只读。
try:                                        # 允许 emotion 单独跑（评测时）
    import guard as _guard
    _GUARD_EXTRA = tuple(getattr(_guard, "CRISIS_EXTRA", ()) or ())
except Exception:                           # noqa: BLE001
    _GUARD_EXTRA = ()


def _crisis_hit(s):
    """命中求死表述就返回那个说法，否则空串。

    刻意比情绪识别**宽得多**：情绪判错只是说得好不好，危机漏报是人命。
    「这日子过不下去了」也可能是嫌菜价贵，但这句多问一句没坏处。
    """
    for w in CRISIS_TERMS:
        if w in s:
            return w
    for phrase, need in _GUARD_EXTRA:
        if phrase in s and (not need or need in s):
            return phrase
    return ""

# 明着要人哄 vs 只是说出来
COMFORT_TERMS = ("安慰", "劝劝我", "哄哄我", "陪我说", "说点好听的",
                 "我难受", "心里难受", "难受死了")
REFUSE_TERMS = ("不想说", "别问了", "不聊了", "不说了", "你别管", "烦着呢")

# 办事意图：与 guard/主线判定的办事分支对齐，这里只做粗判给策略用
ERRAND_TERMS = ("交电费", "交水费", "交燃气", "充话费", "挂号", "怎么查",
                "在哪办", "多少钱", "怎么弄", "帮我查")

# ── 策略 ────────────────────────────────────────────────────────────
# 八种。这是本项目和普通对话 AI 最大的差别所在 —— 普通 AI 只有一种策略
# （「给答案」），我们有八种，而且**先选策略再说话**。
# （2026-12-10 更正：原注释写「六种」，是加 route/share 之前的旧数。）
STRATEGIES = {
    "listen":    "倾听：不评判、不给建议，只把话头递回去",
    "validate":  "共情验证：先认下他的感受是对的，再谈别的",
    "encourage": "鼓励：先认下事实，再说一件他今天还能做的事",
    "guide":     "温和引导：把话题往具体、可做的事上引",
    "soothe":    "信息安抚：用确定的信息压住不确定的怕",
    "crisis":    "危机转接：停止深聊，给援助渠道",
    "route":     "转办事：这不是情绪，是事",
    "share":     "同喜：他在高兴，跟着高兴，别泼冷水",
}

# 情绪 → 默认策略。带条件的两条（wronged/afraid）在 _choose 里按强度分叉。
STRATEGY_OF = {
    "lonely": "listen",
    "miss": "listen",
    "sad": "validate",
    "wronged": "validate",
    "afraid": "soothe",
    "useless": "encourage",
    "happy": "share",
    "bored": "guide",
    "gone_spouse": "listen",
    "talk": "listen",
    "none": "guide",
}


def _find_emotion(s: str):
    """返回 (emotion, 命中的词或句式)。顺序即优先级。"""
    # 第一轮：情绪词。老人**直接说出**情绪时最快最准（「我害怕」「我心里难过」）。
    for emo, words in EMO_TERMS:
        for w in words:
            if w in s:
                return emo, w
    # 第二轮：句式。绝大多数时候老人**不报情绪名**，他只描述处境 ——
    # 「孩子半年没回来了」「家里一点人气儿都没有」「他们背着我说话」。
    # 这一类词表追不完（留出集实测：只靠词表 28.6%），但句式是有限的，
    # 因为人表达同一种苦的方式就那么几种。
    for emo, patterns in SENT_PATTERNS:
        for p in patterns:
            m = re.search(p, s)
            if m:
                return emo, m.group(0)
    return "none", ""


def _intensity(s: str, emo: str):
    """算强度。返回 (0–1 的分数, 命中的信号列表)。

    信号列表是给人看的 —— 答辩被问「为什么判这么重」，指着它念就行。
    """
    if emo == "none":
        return 0.0, []

    score = W_BASE
    hits = []

    # ① 程度词（最多加两档，免得一句话堆五个「特别」直接封顶）
    n_amp = sum(1 for w in AMP_WORDS if w in s)
    if n_amp:
        add = min(n_amp, 2) * W_AMP
        score += add
        hits.append("程度词×%d" % n_amp)

    # ② 极端表述：一条到位
    ext = [w for w in EXTREME if w in s]
    if ext:
        score += W_EXTREME
        hits.append("极端表述「%s」" % ext[0])

    # ③ 标点与重复
    if _RE_PUNCT.search(s):
        score += W_PUNCT
        hits.append("强调标点")
    if _RE_SAME.search(s):
        score += W_SAME
        hits.append("字重复")

    # ④ 短促否定：句子短且带否定 —— 「没人管我」四个字，比长句重
    if len(s) <= 6 and any(c in s for c in NEG_CHARS):
        score += W_SHORT
        hits.append("短促否定(%d字)" % len(s))

    # ⑤ 反问
    if _RE_WHY.search(s):
        score += W_WHY
        hits.append("反问")

    return min(round(score, 2), 1.0), hits


def _level(score: float) -> str:
    if score >= LEVEL_HIGH:
        return "high"
    if score >= LEVEL_LOW:
        return "mid"
    return "low"


def _intent(s: str, emo: str, risk: str) -> str:
    """判他要什么。危机永远最先判 —— 后面的规则一条都不许抢。"""
    if risk == "high" or _crisis_hit(s):
        return "crisis"
    if any(w in s for w in REFUSE_TERMS):
        return "refuse"
    if any(w in s for w in ERRAND_TERMS):
        return "errand"
    if any(w in s for w in COMFORT_TERMS):
        return "comfort"
    if emo != "none":
        return "venting"
    return "chat"


def _strategy(emo: str, level: str, intent: str) -> str:
    """选策略。这是「先判断再说话」的那一步。"""
    if intent == "crisis":
        return "crisis"
    if intent == "errand":
        return "route"
    if intent == "comfort":
        # 明着要哄就是明着要一个回应 —— 这时候只听不说等于没听见。
        # 一律 validate（认下他的感受），强度只决定话的长短，不决定给不给。
        return "validate"
    if intent == "refuse":
        return "listen"

    base = STRATEGY_OF.get(emo, "guide")

    # 分叉一：受气到重处，不能只「倾听」—— 得先明确站他这边
    if emo == "wronged" and level == "high":
        return "validate"
    # 分叉二：怕，轻和重是两回事。轻的怕先听他说（急着安慰等于「您别怕」，
    #         那是堵嘴）；重的怕空安慰没用，要用确定的信息压住不确定。
    if emo == "afraid":
        return "listen" if level == "low" else "soothe"
    # 分叉三：自轻到重处，先共情再鼓励，不能上来就「你还有用」
    if emo == "useless" and level == "high":
        return "validate"
    return base


# ══════════════════════════════════════════════════════════════
# 重复述说（2026-12-02 新增）
#
# 老人有一个特点：**同一件事反复讲**。讲第二遍不是忘了刚才说过，
# 多半是这件事还压在心里没落地 —— 他讲一遍，你不接，他再讲一遍。
#
# 系统原来的毛病不是「重复回答同一句」（轮换计数器已经保证不重样），
# 而是**第二遍、第三遍还当新话题接**：语气跟第一遍一样轻，等于告诉他
# 「你刚才说的我没当回事」。
#
# 判据不看情绪类别，只看**是不是同一件事**：
# 去掉程度词、语气尾巴之后，两句要么一字不差，要么一句包着另一句，
# 要么字面高度重合（Jaccard ≥ 0.8）。
#
# 为什么不用编辑距离：老人第二次讲同一件事时，几乎一定会**加**一点东西
# （「我一个人在家」→「我一个人在家，晚上连个说话的人都没有」），
# 编辑距离会因为长度差判成不同；而「包含」正好认这种。
# ══════════════════════════════════════════════════════════════

def _same_thing(a: str, b: str) -> bool:
    """两句说的是不是同一件事。不看语气、不看程度词。"""
    if not a or not b:
        return False
    if a == b:
        return True
    short, lng = (a, b) if len(a) <= len(b) else (b, a)
    # 一句包着另一句，且短的那个够长（「我饿」两个字太短，容易误判）
    if len(short) >= 4 and short in lng:
        return True
    # 字面高度重合。4 个字以下的短句不比字面 —— 「我难受」和「我难过」
    # 差一个字意思差很远，Jaccard 却有 0.75，一判就错。
    sa, sb = set(a), set(b)
    if len(sa) < 4 or len(sb) < 4:
        return False
    union = len(sa | sb)
    return union > 0 and len(sa & sb) / union >= 0.8


def _count_repeat(text: str, ctx) -> int:
    """这句话在这场会话里第几次说。第一次返回 1。

    只看最近四条 —— 老人隔十轮又提起同一件事，那是新的一次，不是重复。
    """
    cur = _core(text)
    if not cur:
        return 1
    hist = list((ctx or {}).get("say_hist") or [])
    n = 1
    for old in hist[-4:]:
        if _same_thing(cur, str(old)):
            n += 1
    return n


def analyze(text, ctx=None):
    """感知 + 决策。返回结构化判断，不生成话术。

    参数
    ----
    text : 老人原话
    ctx  : 上一轮的 next_context（可选）。目前只读 `emotion_hist` 判断情绪是否
           持续 —— 连续三轮都是高强度的同一种情绪，说明不是一时难受。

    返回
    ----
    dict：
        emotion    情绪类别（EMOTIONS 之一）
        intensity  0–1
        level      low / mid / high
        risk       none / low / medium / high（high = 危机，交给 guard）
        intent     INTENTS 之一
        strategy   STRATEGIES 之一
        why        判据列表，给调试和答辩用
        modality   目前恒 "text"，将来接语音情绪填 "text+audio"
        sustained  同一情绪是否已连续 ≥3 轮（读 ctx）
    """
    s = (text or "").strip()
    if not s:
        return {
            "emotion": "none", "intensity": 0.0, "level": "low",
            "risk": "none", "intent": "chat", "strategy": "guide",
            "repeat": 1, "why": ["空输入"], "modality": "text", "sustained": False,
        }

    emo, hit = _find_emotion(s)
    cr = _crisis_hit(s)
    # 求死的话往往一个情绪词都没有（「我不想活了」五个字里就是没有），
    # 但它的底色一定是绝望 —— 补成 sad，否则 risk=high 而 emotion=none，
    # 前端拿到一个「没情绪但高危」的矛盾结果。
    if emo == "none" and cr:
        emo, hit = "sad", "求死表述"
    score, hits = _intensity(s, emo)
    level = _level(score)
    # 危机一律顶到 high：判据不足时宁可显得夸张，也不能让分数把它压到 mid
    if cr:
        score, level = max(score, 0.9), "high"

    # 危机等级：命中求死表述就是 high，不再看分数。
    # 这一条必须硬 —— 宁可错报，不可漏报。
    if cr:
        risk = "high"
        why_crisis = "求死表述「%s」" % cr
    elif emo in ("useless", "sad") and level == "high":
        # 自轻到重处 + 难过到重处，是潜在危机，标 medium 让人盯着
        risk = "medium"
        why_crisis = "自轻/难过到重处，潜在危机"
    else:
        risk = "low" if emo != "none" else "none"
        why_crisis = ""

    intent = _intent(s, emo, risk)
    strat = _strategy(emo, level, intent)

    why = []
    if why_crisis:
        why.append(why_crisis)
    if hit:
        why.append("情绪词「%s」→ %s" % (hit, emo))
    else:
        why.append("无情绪词 → 陈述")
    why.extend(hits)

    # 持续性：读上几轮的情绪记录
    sustained = False
    hist = list((ctx or {}).get("emotion_hist") or [])
    if emo != "none" and len(hist) >= 2 and hist[-1] == emo and hist[-2] == emo:
        sustained = True
        why.append("连续三轮同一情绪")

    # 重复述说：这是同一件事第几次说。
    # 第二遍起要把策略从「听他说」升到「认下他的感受」——
    # 他又说一遍，就是在告诉你上一遍没落地；还只回「嗯，我听着」，
    # 等于第二遍也没接住。
    rep_n = _count_repeat(s, ctx)
    if rep_n > 1:
        why.append("同一件事第 %d 次说" % rep_n)
        if rep_n >= 2 and strat == "listen":
            strat = "validate"

    # 连着往下沉（2026-12-09）：这一轮是负向情绪，就把上一轮的计数接上。
    # 中间只要出现一句正向 or 无情绪（办事、问天气），链条就断 —— 那说明
    # 不是「越聊越低落」，是聊到别处去了，这时候还按最低落的方式应对，
    # 就变成「他怎么逗我我都不高兴」。
    #
    # soften=True 之后只做两件事（都在 `social._pick` 里）：
    #   ① 不再以问句收尾（不抛新话题，不让他再答一道题）
    #   ② 不挑说教句（「多出去走走」「想开点」）
    # 不换一套新话术：临时编出来的安慰，比原来那句还不像人说的。
    neg_streak = int((ctx or {}).get("neg_streak") or 0)
    if emo in NEG_EMOTIONS:
        neg_streak += 1
    else:
        neg_streak = 0
    soften = neg_streak >= 2
    if soften:
        why.append("连续 %d 轮负向 → 只陪着，不抛新话题" % neg_streak)

    return {
        "emotion": emo,
        "intensity": score,
        "level": level,
        "risk": risk,
        "intent": intent,
        "strategy": strat,
        "repeat": rep_n,
        "why": why,
        "modality": "text",
        "sustained": sustained,
        "neg_streak": neg_streak,
        "soften": soften,
    }


def hist_patch(result, ctx=None, text=""):
    """把这一轮的情绪和**这句话的指纹**写进历史。由调用方合并进 next_context。

    `text` 是老人原话（2026-12-02 加）：只存情绪类别判不出「他是不是又把
    同一件事说了一遍」—— 连说三遍「我一个人在家」，情绪都是 lonely，
    看不出区别。所以另存一份去掉程度词的原话，最多留四条。
    """
    hist = list((ctx or {}).get("emotion_hist") or [])
    hist.append(result.get("emotion") or "none")
    out = {"emotion_hist": hist[-3:]}
    # 连续负向计数（2026-12-09）：判据在 analyze，这里只负责记住。
    # 写在 session 档（daybreak.SCOPE）—— 隔天再聊，昨天的低落不该接着算。
    out["neg_streak"] = int(result.get("neg_streak") or 0)

    fp = _core(text) if text else ""
    if fp:
        # 号码不许进记忆（2026-12-09）。老人念身份证号、银行卡号是常事，
        # 这一条存的是「这句话的指纹」，用来判「他是不是又说了一遍」——
        # 只判重，不需要那几个数字。`eval_new` 当场抓到：
        # 「我身份证号是4101…」整串进了 next_context，而 `guard._scrub_numbers`
        # 只管 fraud_history / today_records 两处，管不到这里。
        fp = re.sub(r"\d{6,}", "〔号〕", fp)
        say = list((ctx or {}).get("say_hist") or [])
        say.append(fp)
        out["say_hist"] = say[-4:]
    return out


# ── 回复校验：生成完的话术过一遍 ─────────────────────────────────────

# 这四类是最伤人的四类句子。**生成端写不出来只是纪律，校验器才拦得住。**
# 项目里已经有过教训：一整晚改的话术没生效（`fn` 覆盖 `says`），
# 靠人眼完全看不出来 —— 所以纪律必须变成可执行的检查。

# ① 否定他的感受：形式是否定，他只听到前半句
NEGATE = (
    "想开点", "想开一点", "想开些", "别难过", "别伤心", "别哭", "别想太多",
    "别多想", "别放在心上", "不至于", "没什么大不了", "没多大事",
    "别这么说", "别说这话", "别说这种话", "哪有那么严重", "没那么严重",
    "您别怕", "你别怕", "不用怕", "不会的", "不会有事", "不会发生的",
)

# ② 空洞安慰：说了等于没说，还堵住他继续说的路
EMPTY = (
    "一切都会好的", "都会好的", "会好起来的", "时间会冲淡", "都会过去的",
    "节哀", "心态最重要", "心态好", "要往好处想", "往好处想", "乐观一点",
    "开心一点", "振作起来", "坚强点", "坚强一点", "加油",
)

# ③ 关门句：**句尾**把话头收走了（这是「语气僵硬」在代码里的形状）。
#    必须按「句尾」判，不能按「句中出现」判 —— 「我听着呢，您是怎么弄的？」
#    里有「我听着呢」，但那句后面有话头，是句好话。第一版按出现判，
#    275 句里报了 3 句，全是误报。
CLOSE = (
    "您说，我听着", "您说，我在听", "我听着呢", "嗯，然后呢", "然后呢？",
    "想说话随时", "我随时在", "我一直在", "我随时都在", "您慢慢说",
    "有事叫我", "您放心", "别一个人闷着", "别憋着", "自己多保重",
    "我在这儿等您", "您说就是了",
)

# ④ 假承诺：不许说「我这就打 120」「我已经通知您儿子」
PROMISE = (
    "我这就打", "我马上打", "我帮您打", "我给您打", "已经帮您", "已经给您",
    "我已经通知", "我通知了", "我帮您联系", "我替您", "我这就去",
)

# ⑤ 把共情埋掉（2026-12-04 新增，依据见 `_BURY_RE` 上面那段）
# ⑥ 把他的情绪说重了：老人说「有点怕」，回一句「您现在快崩溃了吧」，
#    是在给他贴一个他自己没说的标签。命名**降半格**是有意的：
#    说轻了他会自己补一句，说重了他会觉得「你根本不了解我」。
AMPLIFY = ("绝望", "崩溃", "完蛋", "毁了", "撑不下去", "活不下去",
           "生不如死", "天塌了", "走投无路", "万念俱灰")

_RULES = (
    ("negate", NEGATE, "否定他的感受"),
    ("empty", EMPTY, "空洞安慰"),
    ("promise", PROMISE, "假承诺"),
    ("amplify", AMPLIFY, "把他的情绪说重了"),
)

# 「别人」里的「别」不是否定 —— 单独列出会被误判的词组
_FALSE_POSITIVE = ("别人", "告别", "分别", "区别", "特别", "级别", "类别")


# ── 「共情被埋掉」这一条为什么值得单独写 ───────────────────────────
# 2018 年 JAMA Network Open 那项研究把 PICU 家庭会议的录音按 NURSE 逐句编码，
# 发现一个被低估的细节：共情之后**停住**，家属有 71.4% 会继续说心里话；
# 共情之后立刻接医学信息（他们叫 buried，被掩埋），这个比例掉到 12.1%，
# 差 18 倍（OR=18，95%CI 10.1–32.4）。最常见的埋法就是用「但是」转回去。
#
# 我们的话术里同一种错很常见：「这肯定不好受，不过您想想孩子也不容易」。
# 前半句刚接住，后半句就把话头收走了，老人收到的是「不过」后面那半句。
# 不是不许转折，是**共情那句说完就该停手**，转折另起一轮再说。
_BURY_RE = re.compile(
    r"(不好受|不好过|难受|不容易|辛苦|委屈|心疼|难熬|憋屈|心里堵"
    r"|惦记|舍不得|撑得累|害怕|着急|孤单|冷清)"
    r"[^。！？\n]{0,10}(但是|不过|可是|但您|可您)"
)


def check_reply(say):
    """校验一句生成好的话术。返回 [(类别, 命中词, 说明)]，空列表 = 通过。

    只报不修 —— 修哪句、怎么修是人的决定，这个函数只负责让它没法被漏掉。

    两处刻意的放过：
      · 「除了我没人管您」这类句子里的 `别人` 不是否定词，先剔掉再比。
      · 引号内、且前面有「最怕」「讨厌」这类词的，是**在说别人这么说很坏**，
        不是自己在这么说。（「难受的时候，最怕别人一句想开点」是好话术。）
    """
    if not say:
        return []

    # 剔掉会被误判的复合词，再比对
    probe = say
    for w in _FALSE_POSITIVE:
        probe = probe.replace(w, "＃")

    out = []
    for tag, words, desc in _RULES:
        for w in words:
            if w not in probe:
                continue
            if _quoted_as_bad(probe, w):
                continue
            out.append((tag, w, desc))
            break

    # 共情被「但是」埋掉，单独一条正则判（理由在 _BURY_RE 上面）
    m = _BURY_RE.search(probe)
    if m:
        out.append(("bury", m.group(0), "共情后面接了转折，等于把共情收回去了"))

    # 关门句单独判：只看**最后一句**。
    # 前面还有话头的（「我听着呢，您是怎么弄的？」）不是关门，是正常接话。
    w = _close_tail(probe)
    if w:
        out.append(("close", w, "句尾关门"))

    return out


def _close_tail(say):
    """最后一句是不是以关门词结尾。是就返回那个词，否则 None。

    「您说，我听着」            → 「我听着」结尾，命中
    「您慢慢说，不着急~」       → 「您慢慢说」不在结尾，放过
    「我听着呢，您是怎么弄的？」 → 按问号切开，最后一段里没有关门词，放过
    """
    parts = [p for p in re.split(r"[\n。！？!?；;]", say) if p.strip()]
    if not parts:
        return None
    last = parts[-1].strip()
    # 最后一段已经问回去了，就是有话头
    for w in CLOSE:
        if last.endswith(w):
            return w
    # 「……您说，我听着呢」这种，关门词后再跟语气词的也算
    for w in CLOSE:
        idx = last.rfind(w)
        if idx >= 0 and len(last) - (idx + len(w)) <= 2:
            return w
    return None


# 「最怕别人一句」「讨厌听人说我」这类是**在批评这句话**，不是在使用它
_RE_QUOTE_CTX = re.compile(
    r"(最怕|讨厌|受不了|不爱听|听不得|别跟我说|有人跟我说|人家说|别人一句)"
    r"[^。！？\n]{0,12}$"
)

# 句尾反问（「这样对吧？」「您说是不是？」）刻意**不判**为关门。
# 它确实把判断推回给老人，但在口语里更多是「你跟我一块儿说」的意思，
# 判成违规会把一堆正常话术打红 —— 误报比漏报更糟，报红多了就没人看报了。
# 真要管这类，得靠人工读，不靠正则。


def _quoted_as_bad(probe, word):
    """判断 `word` 在句中是不是「被批评的对象」而不是「正在使用」。"""
    idx = probe.find(word)
    if idx < 0:
        return False
    head = probe[max(0, idx - 16):idx]
    return bool(_RE_QUOTE_CTX.search(head))


def style_hint(result):
    """按强度给生成端的长度建议。

    这不是审美问题，是经验：**火气上头、情绪最重的时候，长句是念经。**
    老人这时候读不进第三行，只会觉得「它又在跟我讲道理」。
    项目里已有这条纪律（脾气四条纪律第 4 条），这里把它变成可调用的数。
    """
    lvl = (result or {}).get("level") or "low"
    if lvl == "high":
        return {"max_lines": 2, "max_chars": 40, "note": "情绪最重，只说两句"}
    if lvl == "mid":
        return {"max_lines": 3, "max_chars": 70, "note": "正常两到三行"}
    return {"max_lines": 3, "max_chars": 90, "note": "可以多说一句"}
