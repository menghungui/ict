"""彩蛋词条：句子里出现某个词，小智小包照词条念一句定死的话。

为什么不写进 chatplay，而要单独一个模块 + 一份 JSON：

1. **加一条彩蛋不该动引擎。** 谁提「能不能让 XX 有个专门的回复」，改
   `easter.json` 一个字段就生效，chatplay / guard / elfsay 一行都不用碰。
   这是「算法可扩展」最直接的证据 —— 演示时说「改配置就有，不用改代码」，
   比嘴上说支持自定义有说服力。

2. **词条是「照念」，不推理、不编。** 写进去什么就说什么，所以词条的边界
   由写的人负责：不写侮辱真人、不写政治人物与事件、不编事实、不给医疗建议。
   这三类进了参赛作品，评委看到的是团队素质，不是「技术彩蛋」。

3. **命中后排在最前，但不能排到急症前面。** 彩蛋是「故意点名问」的那一句，
   被闲聊层按词表接走就听不到原话了，所以要在 chatplay 之前；
   但老人说「刘冰旗说我胸口疼」时得先管胸口，所以仍在 guard/symp 之后。

线上改词条要重启服务（uvicorn 不开 reload）—— 部署脚本本来就会重启，跟着走即可。
"""

import json
import os

_TABLE = None          # [(words, smart, elf), ...]
_ERR = ""              # 读表失败时留一句，健康检查能看见，不静默


def _load():
    """读一次缓存住。文件坏了不抛，返回空表 —— 彩蛋挂了不能连累整个对话。"""
    global _TABLE, _ERR
    if _TABLE is not None:
        return _TABLE

    _TABLE = []
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "easter.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for it in (data.get("items") or []):
            if not isinstance(it, dict):
                continue
            # 单字词不要：一个「旗」字会把「国旗」也吃掉
            words = tuple(str(w) for w in (it.get("words") or [])
                          if w and len(str(w)) >= 2)
            smart = str(it.get("smart") or "").strip()
            elf = str(it.get("elf") or "").strip()
            if words and smart:
                _TABLE.append((words, smart, elf))
    except Exception as e:                      # noqa: BLE001
        _ERR = "easter.json: %s" % e
        _TABLE = []
    return _TABLE


def status():
    """给健康检查用：读进来几条、有没有报错。"""
    t = _load()
    return {"n": len(t), "err": _ERR}


def match(text):
    """命中返回 (命中的词, 小智文案, 小包文案)，没有返回 None。"""
    t = (text or "").strip()
    if not t:
        return None
    for words, smart, elf in _load():
        for w in words:
            if w in t:
                return w, smart, elf
    return None


def apply(text, res, ctx):
    """命中就把这一轮的回复换掉。返回 (res, 命中的词 or None)。

    换的是整条 replies（不是拼一句）：彩蛋是「这个问题就这一句答案」，
    留着别层塞的按钮和追问，老人点下去就跑到别的话题去了。
    """
    hit = match(text)
    if not hit:
        return res, None

    word, smart, elf = hit
    replies = res.get("replies")
    if not isinstance(replies, list) or not replies:
        replies = [{}]
    r0 = dict(replies[0])
    r0["text"] = smart
    r0["final_text"] = smart
    # 语音念的时候把波浪号去掉，别让 TTS 念出奇怪的东西
    r0["speak_text"] = smart.replace("~", "，").replace("\n", " ")
    r0["kind"] = "chat"
    r0["priority"] = 30
    r0["options"] = []
    r0["need_confirm"] = False
    r0["source"] = "easter"
    res["replies"] = [r0]

    # 小包那句先放进去。elfsay 在最后跑，认 source=easter 时原样保留，
    # 不会拿日常句把它盖掉。
    if elf:
        res["elf_say"] = elf

    res["easter_word"] = word
    return res, word
