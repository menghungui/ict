"""双角色仲裁：在主 AI（小智）和小精灵之间做发言选择。

本模块对应需求文档里的这些要求：
- 一屏只说一件事：小精灵的补充不能带 options、不能带 action；
- 安全优先：防骗 medium/high 或事务性内容（缴费、用药）时，小精灵必须闭嘴；
- 主 AI 有任务/健康回复时，小精灵最多补一句温暖话，且不超过 15 字；
- 最终回复最多 2 条，顺序固定：主 AI 在前，小精灵在后，不看 priority。

只使用 Python 标准库。
"""

from __future__ import annotations

__all__ = ["arbitrate"]

_KIND_SECURITY = "security"
_KIND_HEALTH = "health"
_KIND_TASK = "task"
_KIND_COMFORT = "comfort"
_KIND_CHAT = "chat"

_MAIN_SPEAKER = "main"
_ELF_SPEAKER = "elf"


def _deep_copy_reply(reply: dict) -> dict:
    """浅拷贝一条候选回复，避免修改原对象。"""
    return {k: v for k, v in reply.items()}


def _speaker_order(speaker: str) -> int:
    """固定排序：main 优先，elf 其次。"""
    return 0 if speaker == _MAIN_SPEAKER else 1


def _char_count(text: str) -> int:
    """计算中文字符串的字数（不含空白和换行）。"""
    return len(text.replace(" ", "").replace("\n", "").replace("\r", ""))


def _pick_best_main_by_priority(replies: list[dict]) -> list[dict]:
    """主 AI 有多条候选时，只保留 priority 最高的那一条。"""
    main_replies = [r for r in replies if r["speaker"] == _MAIN_SPEAKER]
    if len(main_replies) <= 1:
        return replies
    best = max(main_replies, key=lambda r: r.get("priority", 0))
    other = [r for r in replies if r["speaker"] != _MAIN_SPEAKER]
    return [best] + other


def _is_transactional(context: dict) -> bool:
    """判断是否是事务性场景：need_confirm 或内容含缴费/用药关键词。"""
    if context.get("is_transactional"):
        return True
    # 兜底：从 context 中检查常见事务性关键词。
    transactional_words = (
        "缴费", "缴费金额", "挂号", "药", "吃药", "服药",
        "验证码", "密码", "元", "转账", "金额",
    )
    text = (context.get("main_text") or "") + (context.get("elf_text") or "")
    return any(word in text for word in transactional_words)


def arbitrate(candidates: list[dict], context: dict) -> dict:
    """双角色仲裁，按六条规则决定最终发言。

    参数:
        candidates: 候选回复列表，每条含 speaker / text / speak_text / kind / options 等。
        context: 包含 risk_level / is_transactional / turn_index / scene 等信息。

    返回:
        {"replies": [...], "suppressed": [{"speaker": ..., "reason": ...}]}
    """
    if not isinstance(candidates, list):
        candidates = []
    if not isinstance(context, dict):
        context = {}

    # 深拷贝一份，不修改传入的 candidates（硬规则 12）。
    working = [_deep_copy_reply(c) for c in candidates]
    replies: list[dict] = []
    suppressed: list[dict] = []

    risk_level = context.get("risk_level", "none")
    is_transactional_flag = _is_transactional(context)
    scene = context.get("scene", "main")

    # 规则 1：risk_level medium/high 或 kind=security → 只保留主 AI，小精灵压制。
    has_security = any(
        c.get("kind") == _KIND_SECURITY for c in working if c.get("speaker") == _MAIN_SPEAKER
    )
    if risk_level in ("medium", "high") or has_security:
        elf_items = [c for c in working if c.get("speaker") == _ELF_SPEAKER]
        for item in elf_items:
            suppressed.append({"speaker": item["speaker"], "reason": "security_guard"})
        working = [c for c in working if c.get("speaker") != _ELF_SPEAKER]

    # 规则 2：is_transactional=True → 只保留主 AI，小精灵压制。
    if is_transactional_flag:
        elf_items = [c for c in working if c.get("speaker") == _ELF_SPEAKER]
        for item in elf_items:
            suppressed.append({"speaker": item["speaker"], "reason": "transactional_guard"})
        working = [c for c in working if c.get("speaker") != _ELF_SPEAKER]

    # 分离主 AI 和小精灵的候选。
    main_items = [c for c in working if c.get("speaker") == _MAIN_SPEAKER]
    elf_items = [c for c in working if c.get("speaker") == _ELF_SPEAKER]

    # 规则 5：两个角色都没有候选，返回空。
    if not main_items and not elf_items:
        return {"replies": [], "suppressed": suppressed}

    # 规则 3：主 AI 有 task 或 health 回复。
    main_has_task_or_health = any(
        c.get("kind") in (_KIND_TASK, _KIND_HEALTH) for c in main_items
    )

    if main_has_task_or_health:
        # 主 AI 保留 priority 最高的那一条。
        main_best = max(main_items, key=lambda c: c.get("priority", 0))
        replies.append(main_best)

        # 小精灵最多补一句，必须满足三个条件。
        for elf in elf_items:
            if elf.get("kind") != _KIND_COMFORT:
                suppressed.append({"speaker": elf["speaker"], "reason": "elf_kind_mismatch"})
                continue
            text_len = _char_count(elf.get("text", ""))
            if text_len > 15:
                suppressed.append({"speaker": elf["speaker"], "reason": "elf_too_long"})
                continue
            if elf.get("options"):
                suppressed.append({"speaker": elf["speaker"], "reason": "elf_has_options"})
                continue
            # 小精灵的补充不得包含 action 字段（一屏只说一件事）。
            if "action" in elf:
                suppressed.append({"speaker": elf["speaker"], "reason": "elf_has_action"})
                continue
            replies.append(elf)
            break  # 只补一句，不再看其他小精灵候选。

    else:
        # 规则 4：主 AI 没有 task/health 回复。
        if main_items:
            # 主 AI 只有 chat 之类的候选，保留 priority 最高的那条。
            main_best = max(main_items, key=lambda c: c.get("priority", 0))
            replies.append(main_best)

        # 小精灵有 comfort 或 chat 时可以成为唯一发言者。
        elf_comfort = [c for c in elf_items if c.get("kind") in (_KIND_COMFORT, _KIND_CHAT)]
        if not main_items and elf_comfort:
            elf_best = max(elf_comfort, key=lambda c: c.get("priority", 0))
            # 小精灵不能带 options（硬规则：一屏只说一件事）。
            if elf_best.get("options"):
                suppressed.append({"speaker": elf_best["speaker"], "reason": "elf_has_options"})
            else:
                replies.append(elf_best)
        elif elf_items:
            # 主 AI 有回复时，小精灵的候选全部丢弃（没有 task/health 时不补）。
            for elf in elf_items:
                suppressed.append({"speaker": elf["speaker"], "reason": "no_task_to_supplement"})

    # 规则 6：最终 replies 最多 2 条，顺序固定 main 在前、elf 在后。
    if len(replies) > 2:
        # 保留 main 优先，再补一条 elf。
        main_r = [r for r in replies if r["speaker"] == _MAIN_SPEAKER]
        elf_r = [r for r in replies if r["speaker"] == _ELF_SPEAKER]
        replies = main_r[:1] + elf_r[:1]

    replies = sorted(replies, key=lambda r: _speaker_order(r["speaker"]))

    # 主 AI 有多条时只保留 priority 最高的（兜底）。
    replies = _pick_best_main_by_priority(replies)

    return {"replies": replies, "suppressed": suppressed}