# -*- coding: utf-8 -*-
"""分层命中计数（2026-12-05）

为什么要有这一层
----------------
1,269 项断言证明的是「同一个输入永远同一个输出」，它证明不了
**线上到底哪一层在接话**。老人说的十句话里，几句被规则接住、
几句掉到兜底、几句是禁忌分支 —— 只有计数能回答。
材料里「规则层接住 X%、兜底 Z%」这句话，没有这张表就是形容词。

刻意不做的事
------------
- **不联网、不上传**：老人说的话一个字都不出去，这里只加一。
- **不落盘**：进程内一张表，重启归零。要写文件就得管权限、管磁盘满，
  而这张表的价值在「这一段连续运行期内的分布」，不在「历史累计」。
- **不记原话**：只记层名。记了原话就等于把老人的话留在了服务器上，
  和「记忆不给家里人看」是同一类风险。

计数口径
--------
每处理一句 `POST /api/v2/chat` 记一次，且只记一次，层名取**最后说话的那一层**：

    guard      急症前哨 / 防骗 / 轻生 / 常识库 / 社交规则（guard.apply 接住）
    hospital   医院指路
    symp       症状追问
    easter     彩蛋词条
    chatplay   闲聊（棋牌、兵法、出主意）
    model      主线编排（模型 + 主线规则）给了正题
    fallback   谁都没接住，说的是「您说，我听着呢」

`model` 与 `fallback` 的区别就是 `guard.is_fallback()` 那一条判据 ——
**判结构不判文案**（kind=chat 且 priority<=10），改了兜底话术也不会把统计打歪。
"""

import threading

_LOCK = threading.Lock()
_COUNT = {}
_TOTAL = 0

# 层名的中文，给 /api/v2/stats 返回时用。前端和材料直接读这个，不再翻译一次。
NAMES = {
    "guard": "急症前哨 / 防骗 / 常识与社交规则",
    "hospital": "医院指路",
    "symp": "症状追问",
    "easter": "彩蛋词条",
    "chatplay": "闲聊",
    # 「模型」这个名字原来写成「主线编排（模型 + 主线规则）」，
    # 会让人以为这一轮模型参与了 —— 实际上模型只在回复 ≥60 字时过一道改写，
    # 日常一句话根本走不到。**名字像做过，读的人就不去查了**（D-46 同族）。
    # 这里改成它真实的样子；真接生成层那天再单开一个 gen，不要把两件事挤一个名字。
    "model": "主线规则（模型只在长回复时改写）",
    "memory": "记忆确认（「记下了，您有糖尿病」）",
    "fallback": "兜底（他说的那类事都没接住）",
}


def layer_of(res, hits, is_fallback):
    """这一轮最后是谁接住的 —— 纯函数，不读全局、不写文件。

    为什么做成纯函数：这段判据要是写在接口里，就只能起服务才测得动；
    做成纯函数，`tools/eval_v2.py` 能直接喂八种假结果进去，
    不用起 fastapi 也能证明「层名没判错」。

    hits 是各层的命中标记（guard / hospital / symp / easter / chatplay），
    顺序就是链路顺序：谁在前面谁优先，所以从前往后问，第一个非空就是答案。
    """
    hits = hits or {}
    for name in ("guard", "hospital", "symp", "easter", "chatplay"):
        if hits.get(name):
            return name
    r0 = ((res or {}).get("replies") or [{}])[0]
    # 记忆确认（「记下了，您有糖尿病」）不是兜底，也不是模型 —— 单算一层。
    # 不单算的话，「老人告知病史」会被算成主线，看统计的人会以为模型接住了，
    # 其实是我们自己写死的一句确认。
    if str(r0.get("source") or "") in ("healthlog_ack", "kin_ack"):
        return "memory"
    return "fallback" if is_fallback(r0) else "model"


def record(layer):
    """记一次。层名不认识也照样记 —— 宁可统计里多一个怪名字，
    也不要因为写错一个字符串就静默丢一次计数。"""
    global _TOTAL
    layer = str(layer or "unknown")
    with _LOCK:
        _COUNT[layer] = _COUNT.get(layer, 0) + 1
        _TOTAL += 1


def get():
    """给接口用的一份快照。百分比按总数算，保留一位。"""
    with _LOCK:
        total = _TOTAL
        by = dict(_COUNT)
    rows = []
    for k, v in sorted(by.items(), key=lambda kv: -kv[1]):
        rows.append({
            "layer": k,
            "name": NAMES.get(k, k),
            "n": v,
            "pct": round(100.0 * v / total, 1) if total else 0.0,
        })
    fb = by.get("fallback", 0)
    return {
        "total": total,
        "by_layer": rows,
        # 兜底率单独拎出来：它是这一层最该被盯住的数字，别让人自己去 rows 里找
        "fallback_rate": round(100.0 * fb / total, 1) if total else 0.0,
        "note": "进程内计数，重启归零；不记原话、不上传。",
    }


def reset():
    """只给内部调试用（评测脚本跑完清一次），线上没有入口。"""
    global _TOTAL
    with _LOCK:
        _COUNT.clear()
        _TOTAL = 0
