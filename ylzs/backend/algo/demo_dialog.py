# -*- coding: utf-8 -*-
"""多轮对话演示：跑一遍端到端编排，看主AI与小精灵的实际输出。"""
import json
import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from orchestrator import handle_turn, daily_report


def show(session_name, turns, start_ctx=None):
    print("=" * 66)
    print(f"【{session_name}】")
    print("=" * 66)
    ctx = dict(start_ctx or {})
    for i, u in enumerate(turns, 1):
        r = handle_turn(u, ctx)
        ctx = r.get("next_context", {})
        print(f"\n第{i}轮  老人：{u}")
        for rep in r.get("replies", []):
            who = "小智" if rep.get("speaker") == "main" else "小精灵"
            print(f"  [{who}] 屏幕：{rep.get('final_text')}")
            if rep.get("speak_text") and rep["speak_text"] != rep.get("final_text"):
                print(f"         播报：{rep['speak_text']}")
            if rep.get("options"):
                print(f"         选项：{rep['options']}")
        for a in r.get("actions", []):
            print(f"  <动作> {json.dumps(a, ensure_ascii=False)}")
        if r.get("suppressed"):
            print(f"  <压制> {json.dumps(r['suppressed'], ensure_ascii=False)}")
        print(f"  风险={r.get('risk_level')} 阻断={r.get('blocked')}")
    print()


def main():
    show("场景一：头晕 + 追问", [
        "我头晕",
        "转圈的，从早上开始的",
    ])
    show("场景一·续：追问后答恶心", [
        "我头晕",
        "转圈的",
        "有点想吐",
    ])
    show("场景二：冒充公检法诈骗", [
        "刚有个说是公安局的打电话，让我把钱转到安全账户",
        "他说我涉嫌洗钱，让我别跟家里人说",
        "已经挂掉了",
    ])
    show("场景三：服药提醒", [
        "每天早上八点提醒我吃降压药",
    ])
    show("场景四：报血压", [
        "我今天量了血压，一百六，一百",
    ])
    show("场景五：闲聊", [
        "今天天气不错啊",
    ])
    show("场景六：生活办事（口语说法）", [
        "家里没电了",
    ])
    show("场景七：首启引导", [
        "你好",
        "我叫张桂兰",
        "有高血压",
        "有时候忘",
    ], start_ctx={"onboarding": {"step": "greet", "done": False}})

    # 日报：先把一天的记录攒起来
    ctx = {}
    for u in ("我头晕", "帮我交电费", "我头晕", "今天天气不错"):
        ctx = handle_turn(u, ctx)["next_context"]
    print("=" * 66)
    print("【小精灵日报】")
    print("=" * 66)
    rep = daily_report(ctx)
    print(f"  [{rep['tone']}] {rep['text']}")
    print()


if __name__ == "__main__":
    main()
