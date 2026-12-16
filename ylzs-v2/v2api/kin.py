# -*- coding: utf-8 -*-
"""人物与医嘱记忆（2026-12-04 新建）

用户原话：「需重点记住用户历史发言，收集重点关键词即可，
『如我儿子是…』『我闺女前日…』『之前大夫说我有…』」。

为什么不塞进 healthlog：
  healthlog 记的是**他身上有什么**（糖尿病、吃降压药），语义是「病历」；
  本文件记的是**他身边有什么人、这些人干了什么**，语义是「家常」。
  引用时机完全不同：病历用在问诊，家常用在陪聊。
  混在一起就会出「我儿子在深圳上班」被记成一条慢性病的荒唐事。

而且 healthlog 有一条明确的排除：句子里出现「我儿子」「我闺女」时**整句不记**，
因为那多半是别人的病（「我妈糖尿病」不能记成他有糖尿病）。
那条排除是对的，但它把「家属本人」这件事也一并挡掉了。
本文件专门补这一半：**病不记，人记。**

四条纪律（比 healthlog 更严，因为人物记忆说错最伤人）：
  ① **只记原话片段**。`fact` 必须是输入句的**子串**，一个字都不改写。
     改写就是替他说话；说错一个细节，他会认定「这机器瞎编」。
     `_ok()` 里对每条都做子串校验，抽不准就整条丢掉 —— 宁可不记。
  ② **不许补时间**。原话里没有「前天」，引用时绝不能说「前天」。
     这是这类功能最容易犯的错：为了显得记得牢，自动加上「上回」「前几天」。
     需要「那天」这类词时，只在原话确实带时间词时才给（见 `has_time()`）。
  ③ **同一件事只说一次**。说了就打 `said` 标记，之后不再主动提。
     反复提同一件事，比不记得更像机器 —— 老人会以为它只会这一句。
  ④ **不评价他的子女**。不说「孩子不懂事」「太不应该了」「真可惜」。
     老人抱怨儿子不常来，我们只接他的情绪，不替他判孩子的错。

本模块只管记、查、拼一句引用。**怎么说得暖**由 social / elfsay 决定。
"""

# 人物词：最长优先（「外孙女」不能被当成「外孙」+「女」）
_KIN = (
    ("外孙女", "外孙女"),
    ("外孙子", "外孙"),
    ("外孙", "外孙"),
    ("孙女", "孙女"),
    ("孙子", "孙子"),
    ("儿媳妇", "儿媳"),
    ("儿媳", "儿媳"),
    ("女婿", "女婿"),
    ("闺女", "闺女"),
    ("女儿", "女儿"),
    ("儿子", "儿子"),
    ("老伴", "老伴"),
    ("老姐妹", "老姐妹"),
    ("老哥们", "老哥们"),
)

# 事实类型 → 锚点词。**顺序即优先级**：
# 「我儿子在深圳上班」同时命中 away 和 job，先认 job —— 语义上「做什么」
# 比「在哪儿」更值得记，而且句子里往往两项都在，取第一个命中的即可。
_FACTS = (
    ("job", ("开出租", "跑运输", "送外卖", "跑外卖", "当兵", "当老师", "是老师",
             "当医生", "是医生", "在银行", "在单位", "在厂里", "在工厂",
             "做买卖", "做生意", "卖菜", "上班", "打工", "工作",
             "退休", "下岗", "开车", "开厂")),
    ("gift", ("给我买", "送我", "给我带", "捎来", "拿来", "寄来",
              "给我寄", "给我拿")),

    ("news", ("考上", "上大学", "毕业", "结婚", "生了个", "生了",
              "买房", "搬", "住院", "做手术", "出国", "参军", "上班了")),
    ("busy", ("忙", "没空", "不常来", "不常回", "很少来", "回不来", "来不了",
              "顾不上")),
    ("visit", ("来看我", "来看过", "来看", "回来", "打电话", "给我打",
               "带我", "陪我", "接我", "送我去")),
    ("away", ("在外地", "在深圳", "在北京", "在上海", "在广州", "在杭州",
              "在成都", "在武汉", "在西安", "在省城", "在城里", "在老家",
              "在国外", "在南方", "在北方", "住得远", "离得远", "不在身边",
              "不在一块")),
    # 名字放最后：它只在别的类型都不命中时才生效 ——
    # 「我儿子叫小军开车」说的是干活，不是名字。
    ("name", ("叫", "名叫")),
)

# 名字里出现这些字就不是名字，是「叫我去看病」这类使役句
_NAME_BAD = "去来给看说吃走买让叫送拿过想用做"

# 医嘱转述的锚点。老人说「之前大夫说我有…」时，这句里的「病」healthlog 会记，
# 但「大夫让我少吃盐」「大夫说三个月复查」这类**嘱咐**它不认，全落兜底。
_DOC = ("大夫说", "大夫讲", "大夫让", "大夫叫", "大夫嘱咐", "大夫交代",
        "医生说", "医生讲", "医生让", "医生叫", "医生嘱咐", "医生交代",
        "医院说", "护士说", "药师说", "药房说")

# 小句切分：只按标点切，不按「还」「又」切 —— 那些是连词，不是句界
_SEP = "，。！？!?；;、\n"

# 以这些词开头的第二小句，算「还是说这个人」
_MORE = ("还", "又", "顺便", "另外", "并且", "而且")

# 时间词：只有原话里确实有，才允许引用时说「那天」
_TIME = ("前天", "昨天", "今天", "上午", "下午", "晚上", "上回", "上次",
         "上周", "上个月", "去年", "前几天", "刚才", "昨天", "前两天")

MAX_PER = 5        # 每个人最多留几条
MAX_ALL = 20       # 总共最多


def _revoice(fact):
    """转述用的人称：原话「来看我」→「来看您」。

    只动一个「我」字，别的都不碰。人称不换就是错话 ——
    老人听到「上回您说闺女来看我」会以为机器把自己当成了闺女。
    """
    return (fact or "").replace("我", "您")


def has_time(fact):
    """这句原话里有没有明确时间。决定引用时能不能说「那天」。"""
    return any(w in (fact or "") for w in _TIME)


# 这些说法说明他不是在闲聊，是在**考我们记不记得**
_ASK_MEM = ("记得", "叫什么", "叫啥", "干啥的", "干什么的", "做什么的",
            "来着", "是谁", "什么样的人", "说过", "提过", "还记得")


def asking(text):
    """他是不是在问「你记不记得」。"""
    s = text or ""
    return any(w in s for w in _ASK_MEM)


def who_in(text):
    """这句话在说谁。返回规范称呼，没有就空串。

    「我儿子」「大儿子」「老二」都按「儿子」算 —— 我们不猜排行，
    猜错比不认更糟（把他说的老二当成老三，他会立刻不信这个机器）。
    """
    s = text or ""
    best = ""
    pos = len(s) + 1
    for word, name in _KIN:
        i = s.find(word)
        if i >= 0 and i < pos:
            pos = i
            best = name
    return best


def _clauses(s):
    """按标点切成小句，保留原样（不去语气词 —— 去了就不是子串了）。"""
    out, buf = [], ""
    for ch in s:
        if ch in _SEP:
            if buf.strip():
                out.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        out.append(buf.strip())
    return out


def _after(s, idx, min_len=2):
    """取 idx 位置的小句后半段：从 idx 起到这个小句结束。

    第一段太短（「儿子忙」只取到「忙」一个字）就**并上下一句**：
    单字没有信息量，长度闸会把它整条挡掉，结果「儿子忙，不常来看我」
    一句都不记。并句仍取原样子串，不加工。
    """
    tail = s[idx:]
    cut = len(tail)
    for j, ch in enumerate(tail):
        if ch in _SEP:
            cut = j
            break
    piece = tail[:cut].strip()
    if len(piece) >= min_len:
        return piece
    # 太短：跳过当前分隔，继续吃到下一个分隔
    rest = tail[cut:]
    k = 0
    while k < len(rest) and rest[k] in _SEP:
        k += 1
    rest = rest[k:]
    nxt = len(rest)
    for j, ch in enumerate(rest):
        if ch in _SEP:
            nxt = j
            break
    more = rest[:nxt].strip()
    return (piece + "，" + more) if more and (piece + "，" + more) in s else piece


def _type_of(fact):
    """这一小句属于哪一类。都不命中返回空串（空串就不记）。"""
    for kind, words in _FACTS:
        if any(w in fact for w in words):
            if kind == "name" and not _real_name(fact):
                continue
            return kind
    return ""


def _real_name(fact):
    """「叫小军」是名字，「叫我去看病」不是。宁可不记，不能记错。"""
    f = (fact or "").strip()
    for lead in ("名叫", "叫"):
        if f.startswith(lead):
            nm = f[len(lead):]
            if 2 <= len(nm) <= 3 and not any(c in _NAME_BAD for c in nm):
                return True
    return False


def _ok(fact, text):
    """最后一道闸：抽出来的必须是原句子串，且够长、不是纯语气。"""
    f = (fact or "").strip()
    if len(f) < 2:
        return False
    if f not in (text or ""):
        return False
    # 纯语气/纯代词，没有任何信息量
    if f in ("了", "啊", "呢", "吧", "的", "他", "她", "这个", "那个"):
        return False
    return True


def absorb(text, ctx):
    """把这一句里的「人」和「医嘱」记下来。返回**这次新增的**条目。

    只读语义、不改写：同一件事记过就不再返回，避免每轮复述。
    """
    raw = (text or "").strip()
    if not raw:
        return []

    box = (ctx or {}).get("kin")
    if not isinstance(box, dict):
        box = {}
    items = [i for i in (box.get("items") or []) if isinstance(i, dict)]
    have = {(str(i.get("k")), str(i.get("who")), str(i.get("fact"))) for i in items}

    new = []

    def add(kind, who, fact, ftype=""):
        fact = (fact or "").strip()
        if not _ok(fact, raw):
            return
        key = (kind, who, fact)
        if key in have:
            return
        # 同一个人的条目上限：多了说明抽偏了
        if sum(1 for i in items if i.get("who") == who) >= MAX_PER:
            return
        have.add(key)
        item = {"k": kind, "who": who, "fact": fact, "t": ftype or "", "said": 0}
        items.append(item)
        new.append(item)

    # ── 医生的话 ──────────────────────────────────────────────
    # 优先判：句子里既有「大夫」又有「我儿子」时（「大夫说儿子血压高」），
    # 那是儿子的事，不是医嘱 —— 所以要求「大夫说」后面不出现其他人物词。
    doc_at, doc_w = -1, ""
    for w in _DOC:
        i = raw.find(w)
        if i >= 0 and (doc_at < 0 or i < doc_at):
            doc_at, doc_w = i, w
    if doc_at >= 0:
        tail = _after(raw, doc_at + 2)
        # 人称必须抹掉：引用时不能替大夫说「您有糖尿病」（那是我们在下诊断），
        # 只能替老人复述「您提过大夫说…」。抹「我」是去字，仍是原句子串。
        for lead in ("我", "您"):
            if tail.startswith(lead):
                tail = tail[1:]
        if who_in(tail) == "":
            add("doctor", "大夫", tail, "doctor")

    # ── 人物 ──────────────────────────────────────────────────
    who = who_in(raw)
    if who:
        # 找到这个词在句中的位置和**长度**。长度必须算对：
        # 第一版写 `pos + 1`，把「儿子」只跳了一个字，
        # 抽出来的 fact 全是「子是开出租的」「女前天来看我了」——
        # 第一个字被吃掉，还照样通过子串校验（子串只保证不作假，不保证完整）。
        pos, word_len = -1, 0
        for word, name in _KIN:
            if name != who:
                continue
            i = raw.find(word)
            if i >= 0 and (pos < 0 or i < pos):
                pos, word_len = i, len(word)
        if pos >= 0:
            first = _after(raw, pos + word_len)
            # 人物词后面太短（「我儿子啊」）就不记 —— 没信息
            kind = _type_of(first)
            if kind:
                add("kin", who, first, kind)
            else:
                # 第一小句没信息（「儿子的车卖了，现在跑外卖」里「车卖了」不算），
                # 往后看一句 —— 只要后面没换人，就还是说他。
                cls0 = _clauses(raw)
                for n0, c0 in enumerate(cls0):
                    if first and first in c0:
                        for c1 in cls0[n0 + 1:n0 + 3]:
                            k1 = _type_of(c1)
                            if k1 and who_in(c1) in ("", who):
                                add("kin", who, c1, k1)
                                break
                        break

            # 第二件事：以「还／又／顺便」开头的下一小句，仍属于这个人
            cls = _clauses(raw)
            for n, c in enumerate(cls):
                if first and first in c:
                    for c2 in cls[n + 1:n + 3]:
                        if not c2.startswith(_MORE):
                            continue
                        k2 = _type_of(c2)
                        if k2:
                            add("kin", who, c2, k2)
                        break
                    break

    if new:
        try:
            box["items"] = items[-MAX_ALL:]
        except Exception:  # noqa: BLE001
            box["items"] = items
        if isinstance(ctx, dict):
            ctx["kin"] = box
    return new


def items_of(box, who=None):
    """取某个人的条目（who 为空 = 全部）。"""
    if not isinstance(box, dict):
        return []
    out = []
    for i in (box.get("items") or []):
        if not isinstance(i, dict):
            continue
        if who and str(i.get("who")) != who:
            continue
        out.append(i)
    return out


def fresh(box, who=None, kinds=None):
    """取还没主动说过的条目。引用只能从这里挑 —— 说过的再提就是复读。"""
    out = []
    for i in items_of(box, who):
        if i.get("said"):
            continue
        if kinds and str(i.get("k")) not in kinds:
            continue
        out.append(i)
    return out


def mark_said(box, item):
    """标记「这条已经提过了」。"""
    if not isinstance(box, dict) or not isinstance(item, dict):
        return
    for i in (box.get("items") or []):
        if (isinstance(i, dict)
                and i.get("k") == item.get("k")
                and i.get("who") == item.get("who")
                and i.get("fact") == item.get("fact")):
            i["said"] = 1
            return


def brief(box, who=None, limit=2):
    """把这个人的事说成一句话（给小智引用用）。

    只拼原话片段，不加任何时间、程度、评价词：
        「儿子 · 在深圳上班；一年回来一趟」
    拼不出来就返回空串 —— 空串=不说，比硬凑一句「我记着呢」强。
    """
    rows = items_of(box, who)
    if not rows:
        return ""
    facts = []
    for i in rows:
        f = str(i.get("fact") or "").strip()
        # 「叫小军」在句子里要读成「小军」：去掉「叫」仍是原句子串（只去头不去尾）
        if str(i.get("k")) == "name":
            for lead in ("名叫", "叫"):
                if f.startswith(lead):
                    f = f[len(lead):]
                    break
        if f and f not in facts:
            facts.append(f)
    if not facts:
        return ""
    head = (who + " · ") if who else ""
    return head + "；".join(facts[:limit])


# ── 小智怎么接 ────────────────────────────────────────────────────────
#
# 调子：二十几岁的人，办事利落、话不多、不评价他的家事。
# 三件事必须做到：① 把他说的那个人和那件事**原样重复一遍**（证明听见了）；
#                ② 给一个他答得上来的具体话头；③ 不判孩子的对错。
#
# 为什么第一句要用 `who + fact` 拼：老人原话就是「我 + 儿子 + 在深圳上班」，
# 去掉那个「我」正好是一句完整的话。拼出来的句子**永远和他说的一致**，
# 这是这件事唯一不会出错的做法 —— 换个说法就可能改了他的意思。

# 有具体时间词时才敢说「那天」；没有就只说「这」。见 has_time()。
_TAIL = {
    "job":   ("现在还这样吗？", "这行当累不累，您比我清楚。"),
    # 「待了多久？」原来在这，2026-12-09 改掉：老人说「闺女说这周末也回来」，
    # 人**还没回来**，问「待了多久」时态错了，他立刻知道你根本没听懂。
    # 换成问将来的事：回来能待几天。真回来了的（带时间词）另有分支。
    "visit": ("这回能待几天？", "这您高兴吧。"),
    "gift":  ("用着顺手吗？", "他挑的，您舍得用吗？"),
    "news":  ("这可是件大事。", "这阵子您走路都带风吧。"),
    "away":  ("那见一面不容易。平时打电话多吗？", "隔着这么远，您惦记也正常。"),
    # 抱怨的那一类：不接「孩子不懂事」（挑拨），也不接「您多体谅」（教训他）
    "busy":  ("忙起来就是这样。您心里闷，跟我说说他也行。",
              "顾不上就是顾不上，这不是您的错。"),
    "name":  ("我记住了。往后您提他，我就知道是说谁。",),
    "doctor": ("这句我记着。往后您说不舒服，我先想着它。",
               "大夫的话我记下来，不替您拿主意。"),
}

# 名字这一类第一句要换个拼法：「儿子叫小军」读起来别扭，要说「小军，我记着了」
_NAME_SAY = (
    "{nm}，我记着了。往后您提{who}，我就知道是说谁。",
    "{nm}这个名字我记下了。",
)


def _pick(pool, n):
    """确定性轮换 —— 不用 random，同一串输入跑两遍结果一样，评测才可复现。"""
    if not pool:
        return ""
    return pool[int(n or 0) % len(pool)]


# 喜事后面跟一句「就我一个高兴」时，得单独接 —— 那不是喜事，是孤单
_ALONE = ("就我一个", "只有我一个", "就我一个人", "没人跟我一块")


def ack(new, n=0, text=""):
    """刚记下新东西时，小智说的那一句。

    `new` 是 absorb() 的返回值。返回空串 = 不说（由调用方决定要不要回兜底）。
    """
    if not new:
        return ""
    it = new[0]
    who = str(it.get("who") or "")
    fact = str(it.get("fact") or "").strip()
    t = str(it.get("t") or "")
    if not fact:
        return ""

    if t == "name":
        nm = fact
        for lead in ("名叫", "叫"):
            if nm.startswith(lead):
                nm = nm[len(lead):]
                break
        if nm:
            return _pick(_NAME_SAY, n).format(nm=nm, who=who)

    tail = _pick(_TAIL.get(t) or _TAIL["job"], n)

    if it.get("k") == "doctor":
        # 医嘱一律用「您提过」起头：责任挂在老人和大夫身上，
        # 我们只是复述。直接说「大夫说您有糖尿病」就是我们替他下了诊断（红线五）。
        return "您提过大夫%s。\n%s" % (_revoice(fact), tail)

    head = "%s%s。" % (who, fact)
    # 他把喜事和孤单说在同一句里（「全家就我一个最高兴」），
    # 只回「这可是件大事」就是把后半句丢了。
    if t == "news" and any(w in (text or "") for w in _ALONE):
        return head + "\n这是好事。您一个人乐，这高兴也是真的。"
    # 「来看我」这类，原话带了时间词才敢说「那天」
    if t == "visit" and has_time(fact):
        tail = _pick(("那天您高兴吧。", "那天待了多久？"), n)
    return head + "\n" + tail


def recall_line(box, who, n=0, again=False):
    """老人又提起某个人、这一轮没有新东西可说时，引一句他以前说过的。

    只从 `fresh()` 里挑（没主动提过的），并且**原样引用 fact**。
    挑不到就返回空串 —— 空串=不说，比硬凑一句「我记着呢」强得多。
    """
    if not who:
        return ""
    rows = fresh(box, who)
    if not rows and again:
        # 他在**考**我们（「我儿子干什么的来着」），这时候旧事重提才是对的：
        # 沉默比重复更伤人 —— 他会以为我们根本没记。
        rows = items_of(box, who)
    if not rows:
        return ""
    # 优先挑有温度的（来看我、买东西、喜事），其次才是干活、远、忙
    order = {"visit": 0, "gift": 0, "news": 0, "name": 1, "job": 2,
             "away": 2, "busy": 2, "doctor": 3}
    rows.sort(key=lambda i: order.get(str(i.get("t") or ""), 4))
    it = rows[0]
    # 挑中就标「说过了」：引用是一次性的，反复提同一件事比不记得更像机器。
    mark_said(box, it)
    fact = str(it.get("fact") or "").strip()
    if it.get("k") == "doctor":
        return "上回您说大夫%s。\n现在还照着做吗？" % _revoice(fact)
    if str(it.get("t")) == "name":
        for lead in ("名叫", "叫"):
            if fact.startswith(lead):
                fact = fact[len(lead):]
                break
        return "%s，我一直记着。\n最近见着了吗？" % fact
    return "上回您说%s%s。\n%s" % (who, _revoice(fact), _pick(
        ("现在还是这样吗？", "这阵子还这样吗？", "最近有信儿吗？"), n))


def recall_last(box, n=0):
    """兜底第四层：连着两轮没接住，主动提一句他最近说过的事（2026-12-09）。

    为什么需要它：`recall_line` 只在「他这句话里出现了某个人」时才会引旧事。
    可老人接不上话的时候，往往**一个人名都不带** —— 他就说「那个东西我放哪儿了呢」、
    「嗯……」。这时候只剩「嗯，我听着呢」，两轮下来他自己就不说了。

    三条限制，缺一句都不说：
      ① 只挑**最后一条**记录 —— 他刚才说的是这件事，我们却翻出半小时前的，
         那不叫记得，叫乱翻账；
      ② 只引用 `fact` 原文，一个字不加评价（改了就是说错）；
      ③ 提过就标 `said`，同一句不提第二遍。

    挑不到、或者根本没有记录 → 返回空串。**宁可不说，不许编。**
    """
    rows = items_of(box)
    if not rows:
        return ""
    # 从最后一条往前找「还没主动提过」的 —— 提过的不再提第二遍（复读比不记得更像机器）。
    it = None
    for cand in reversed(rows):
        if cand.get("said"):
            continue
        if str(cand.get("fact") or "").strip():
            it = cand
            break
    if it is None:
        return ""
    fact = str(it.get("fact") or "").strip()
    who = str(it.get("who") or "").strip()
    if len(fact) > 18:
        fact = fact[:18]
    fact = _revoice(fact)
    mark_said(box, it)
    if who:
        return "您刚才说到%s%s。\n这会儿怎么样了？" % (who, fact)
    return "您刚才说%s。\n这会儿怎么样了？" % fact
