#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""跨天上下文（2026-12-05 晚，拍板③）

## 为什么要这一层

会话存在 kv 里，Redis 的 TTL 是 **24 小时**（`kv._TTL = 60*60*24`）。
也就是说老人今天说完、明天这个点儿之后再来说话，**从头到尾什么都不剩** ——
他昨天说的「我有糖尿病」「我闺女半个月没来看我」，一句都带不过来。

`main.py` 里本来就有「档案跟着会话走」的两行（hl / kin），
那两行只管**同一个会话内**，跨不过 24 小时。这不是漏写，是当时没设计。

## 但「记得」不等于「全部留着」

这里最容易做错的一步：把昨天的 ctx 原样搬过来，看着像「有记忆」，
实际是让昨天的**进行中状态**压住今天的第一句话。三处会出事：

  ① `last_ask` —— 昨天最后一句是「疼了几天了？」。今天他一张嘴，
     守卫拿这句当「上一句已经问过」，于是今天回的全是陈述、一句都不问。
     老人听来就是「它今天怎么不理我」。这是 bug，不是记忆。
  ② `symp` —— 昨天问到一半的症状槽位（部位有了、时长没填）。
     今天他说「我来看看」，症状层会当成「他还在答那个问题」，接着问。
  ③ `cc_*` —— 儿童皮疹那套一问一答的步骤，隔天早该扔了。

## 判据

**跨自然日** 且 **距上次说话 ≥ 3 小时** 才算换天。

为什么还要加那三个小时：老人 23:50 说「我睡不着」，0:20 又说「还是睡不着」——
按自然日算这是两天，一复位就把「当前在聊失眠」清掉了，他会觉得刚说的话掉了。
这一条不给「半夜」开后门，只给「连着说」让路。

## 谁可以被清、谁不能

留：`hl`（病）、`kin`（人）、`turn_n` / `turn_index`（说到第几轮，
     清成 0 会让句子轮换回绕到第一句）、`social_name`（他给它的称呼）。
清：见 `SCOPE` 里 `session` 那一档，全是「进行中的对话」。

## 2026-12-07 改：从「手写清退名单」改成「作用域登记表」

原来 `_DROP` 是一个手写元组，11 个键名。**漏一个就静默失效**——
新增一个对话状态键、忘了往元组里加，那它就跨天活着，症状是
「今天它又提起昨天那件事」，而日志里一个字都不会有。

现在每个键在 `SCOPE` 里登记一档：

    long     跨天保留（病、人、称呼）—— 长期事实
    meta     元信息（日期、轮次、会话号）—— 换天靠它判，不许清
    session  进行中的对话（问句、槽位、步骤）—— 跨天清

`_DROP` 由表推导，不再有第二份名单（同族：D-69 四份归一化）。
漏登记不再静默：`unregistered()` 能当场列出「ctx 里有、表里没有」的键，
`tools/eval_scope.py` 用 AST 扫全库的 ctx/nxt 键逐个比对，不在表里就红。

用法（main.py 里两行）：
    daybreak.roll(ctx, _now_iso())
    ... 算完之后 ...
    daybreak.stamp(nxt, _now_iso())
"""

import datetime

# 距上次说话不足这么久，就算跨了零点也不当隔天。
GAP_HOURS = 3

# ── 作用域登记表 ────────────────────────────────────────────────
# 新增任何 ctx 键，都必须在这里登记一档。顺序有意义：
# session 档的顺序＝清退顺序，`dropped` 列表按它输出（断言钉着）。
SCOPE = {
    # 长期事实：跨天保留。只有这三样，因为它最贵——记错了会一直影响后面。
    "hl": "long",
    "kin": "long",
    "social_name": "long",
    # 元信息：不许清。清了 session_id 会话就断，清了 day 就每轮判一次换天。
    "day": "meta",
    "seen_at": "meta",
    "day_roll": "meta",
    "session_id": "meta",
    "now": "meta",
    "turn_n": "meta",
    "turn_index": "meta",
    # 进行中的对话：跨天清。这一档就是原来的 _DROP，一个不多一个不少。
    "last_ask": "session",          # 昨天的问句，会压住今天的问话（最要紧的一条）
    "pending_symptom": "session",   # 问诊挂起
    "pending_question": "session",
    "symp": "session",              # 症状槽位：部位/时长/伴随
    "cc_rash": "session",           # 儿童皮疹流程
    "cc_rash_step": "session",
    "cc_dev": "session",
    "elf_last": "session",          # 小包昨天最后那句（防复读用的）
    "elf_hist": "session",
    "social_streak": "session",     # 连续同话题计数
    # 陪您办会话（2026-12-11 晚）：走到第几步、用的哪个软件、是不是问过开小窗。
    # 归 session —— 跨天必须清。老人昨天问到「第二步」，今天一进来就接着
    # 「第三步」，他早忘了我们在办什么，只会以为小智在胡言乱语。
    "svc": "session",
    # 同一件事在本会话讲过几次（2026-12-09）。也归 session：
    # 跨天就是新的一天，老人第二天再讲当年的事，应该当第一次听，
    # 不能一进屋就跟他「记得的，您想从哪儿说起」。
    "heard_n": "session",
    # 讲过的原话（每 kind 最近三条），判「是不是同一件事」用（2026-12-09）。
    # 只按次数判，会把「接着讲的新细节」当成「又讲一遍」—— 场次一第 6 轮就这样。
    "heard_q": "session",
    # 最近三轮 social 说出口的那几句原文（防复读，2026-12-09）。session 档：
    # 隔天再聊，同一句再出现不算复读 —— 老人也不会记得昨天那句。
    "social_said": "session",
    "belief_hold": "session",       # 「他坚持的说法」——隔天不该还压着
    # 情绪链条（2026-12-09 补登记）。这三样原来一条都没登记，
    # 后果是跨天还接着算：昨天连着两轮低落，今天一进门就按「他正难受」应对，
    # 见面第一句就把人当病人。隔天清零才对。
    "emotion_hist": "session",      # 最近三轮情绪类别
    "say_hist": "session",          # 最近四句的原话指纹（判重复述说）
    "neg_streak": "session",        # 连续负向轮数（≥2 → 只陪着，不抛新话题）
    # 连续兜底轮数（2026-12-09）：第四层（`kin.recall_last`）靠它判
    # 「连着两轮谁都没接住」。隔天必须清零：昨天接不上话，不代表今天
    # 一进门就提旧事 —— 那会像翻账本。
    "fb_streak": "session",
}

VALID_SCOPES = ("long", "meta", "session")

# 由表推导，不再手写第二份名单。
_DROP = tuple(k for k, v in SCOPE.items() if v == "session")
KEEP_LONG = tuple(k for k, v in SCOPE.items() if v == "long")


def session_keys():
    """要跨天清掉的键（按清退顺序）。"""
    return _DROP


def is_session(key):
    """这个键跨天该不该清。没登记的键**不清**——宁可多留，不许误清。"""
    return SCOPE.get(key) == "session"


def unregistered(ctx):
    """ctx 里出现了没登记作用域的键。返回排序后的列表，空列表＝都登记了。

    这就是「漏一个就静默失效」的出口：调用方能当场看到漏了谁。
    不抛异常（线上不许因为一个未知键就断），只报告。
    """
    if not isinstance(ctx, dict):
        return []
    return sorted(k for k in ctx if k not in SCOPE)



def _parse(s):
    """吃 ISO 字符串，解析不出来就返回 None（不许抛）。"""
    s = str(s or "").strip()
    if not s:
        return None
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", ""))
    except Exception:  # noqa: BLE001
        return None


def roll(ctx, now_iso):
    """判断是否换天；是就当场复位。

    返回 {"new_day": bool, "gap_h": float|None, "dropped": [键名...]}

    **ctx 里没有日期（第一次说话、或是老数据）时什么都不清** ——
    只打戳。第一次进来就把自己的槽位清一遍，那是自己打自己。
    """
    out = {"new_day": False, "gap_h": None, "dropped": [], "unregistered": []}
    if not isinstance(ctx, dict):
        return out

    now = _parse(now_iso)
    if now is None:
        return out

    # 每轮都体检一次：ctx 里有没有没登记作用域的键。
    # 有也不清（宁可多留），只是让调用方看得见——这就是那条「静默失效」的出口。
    out["unregistered"] = unregistered(ctx)

    prev_day = str(ctx.get("day") or "")
    prev_at = _parse(ctx.get("seen_at"))

    today = now.date().isoformat()
    if not prev_day:
        # 头一次。只打戳，不动任何东西。
        ctx["day"] = today
        ctx["seen_at"] = now_iso
        return out

    if prev_day == today:
        ctx["seen_at"] = now_iso
        return out

    # 跨了自然日。再看间隔。
    if prev_at is not None:
        gap = (now - prev_at).total_seconds() / 3600.0
        out["gap_h"] = round(gap, 2)
        if gap < GAP_HOURS:
            # 半夜连着说的那种，不当隔天。
            ctx["day"] = today
            ctx["seen_at"] = now_iso
            return out
    # prev_at 解析不出来（老 ctx）也照样复位 —— 宁可清掉进行中的对话，
    # 也不能拿一句「可能的昨天」去压今天。

    for k in _DROP:
        if k in ctx:
            ctx.pop(k, None)
            out["dropped"].append(k)

    out["new_day"] = True
    ctx["day"] = today
    ctx["seen_at"] = now_iso
    # 留一张「上次换天是什么时候、清了什么」的条子，随 ctx 往下走。
    # 两个用处：
    #   ① 断言能直接看它 —— 不然「复位到底有没有跑」只能靠猜（清掉的东西
    #      本来就会被这一轮重写，看 nxt 根本看不出来）；
    #   ② 线上出事时能答「它今天为什么把昨天那件事忘了」。
    ctx["day_roll"] = {
        "from": prev_day,
        "to": today,
        "gap_h": out["gap_h"],
        "dropped": list(out["dropped"]),
    }
    return out


def stamp(nxt, now_iso):
    """把日期与时间戳写进下一轮的 ctx。main.py 末尾调一次。"""
    if not isinstance(nxt, dict):
        return
    now = _parse(now_iso)
    if now is None:
        # 时间解析不出来就**什么都不写**。写一个空串进去，下一轮
        # `day` 有值而 `seen_at` 是空的，roll 会把它当成「老数据」，
        # 于是每轮都判一次换天 —— 那比不写更糟。
        return
    nxt["day"] = now.date().isoformat()
    nxt["seen_at"] = now.replace(microsecond=0).isoformat()
