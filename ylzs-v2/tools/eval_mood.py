"""情绪陪伴与医院指路体检（2026-12-02 新建）

用户在这一轮把方向拨了：

> 我们不是给老人做医疗咨询的地方，能力有限，常见的小病大病写上就行。
> 老人真想知道、真害怕，应该给对应医院的官网，让他按流程进去问官网的 AI。
> 现在应该主攻情绪陪伴。AI 语气还是太僵硬，说话要有让老人继续聊下去的意愿。

所以这个脚本测四件事，全部可以自动判：

  ① **医院指路**：问「会不会是癌」必须给真入口，不许给诊断；
     说「我肚子疼」不许被它抢走（那是问诊的事）。
  ② **不许关门**：兜底七句和小包通用池里，不许再出现「我一直在」
     「我都在」「您说，我听着」这类——说了等于把话头收走。
  ③ **不许语病**：输出里不许出现「您您」「您咱」。
  ④ **池子够厚**：十条最常触发的情绪各 ≥6 句，否则聊两轮就复读。

跑法：python tools/eval_mood.py
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, r"D:/ylzs/backend/algo")

import guard          # noqa: E402
import hospital       # noqa: E402
import orchestrator   # noqa: E402
import social         # noqa: E402
import elfsay         # noqa: E402

PASS = 0
FAIL = 0


def ok(cond, name, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + ("   ← " + str(detail) if detail else ""))


def _res(text):
    """走主线 + guard + hospital + social，拿回复。不依赖 http。"""
    ctx = {"turn_n": 1, "session_id": "mood-eval"}
    res = orchestrator.handle_turn(text, ctx)
    res, hit = guard.apply(text, res)
    hosp = None
    if not hit:
        res, hosp = hospital.apply(text, res, ctx)
    # 情绪层直接问 social，省得重复整条链
    return res, hit, hosp


def main():
    print("════ ① 医院指路：该接的必须接，给的必须是真的")
    for t in ("我胃疼两个月了，这会不会是癌啊",
              "这病要不要紧",
              "我该挂哪个科",
              "能治好吗"):
        res, hit, hosp = _res(t)
        r0 = (res.get("replies") or [{}])[0]
        src = str(r0.get("source") or "")
        body = str(r0.get("text") or "")
        ok(src == "hospital", "问「%s」归医院层" % t, src)
        ok("河南省人民医院" in body, "  └ 给了真医院名", body[:40])
        ok("不给下诊断" in body or "不能替医生说" in body,
           "  └ 说清了不做诊断", body[:40])

    print("\n════ ② 医院指路：不许抢症状主诉")
    for t in ("我肚子疼", "我腰疼", "我腿肿了", "我咳嗽", "我头晕"):
        _res_txt, hit, hosp = _res(t)
        ok(hosp is None, "「%s」不被医院层抢走" % t, hosp)

    print("\n════ ③ 兜底句不许关门")
    _CLOSED = ("我一直在", "我都在", "我随时在", "您说，我听着", "然后呢")
    for s in guard._FALL_INVITE:
        bad = [w for w in _CLOSED if w in s]
        ok(not bad, "兜底句不关门：%s" % s[:18], bad)

    print("\n════ ④ 小包通用池不许是旁白")
    for s in elfsay._SAD:
        bad = [w for w in ("我听着呢", "我不打断您", "我在~") if w in s]
        ok(not bad, "小包通用句有内容：%s" % s[:18], bad)

    print("\n════ ⑤ 不许语病")
    _src = io.open(os.path.join(ROOT, "v2api", "elfsay.py"), encoding="utf-8").read()
    _lines = _src.split("\n")
    import re
    bad = []
    for m in re.finditer(r"\{call\}(您|咱|我)", _src):
        ln = _src[:m.start()].count("\n") + 1
        if _lines[ln - 1].lstrip().startswith("#"):
            continue
        bad.append("第 %d 行 {call}%s" % (ln, m.group(1)))
    ok(not bad, "elfsay 模板里没有「您您」「您咱」", bad)

    print("\n════ ⑥ 十条核心情绪各 ≥6 句")
    want = ("lonely", "sad", "happy", "gone_spouse", "useless",
            "wronged", "afraid", "miss", "talk", "nudge")
    for k in want:
        n = 0
        for r in social.RULES:
            if r.get("kind") == k:
                s = r.get("says") or []
                n = len(s) if isinstance(s, (list, tuple)) else 1
        # 有 fn 的规则句子在函数里，按生效的那个表数
        if k == "lonely":
            n = len(social._ALONE_PLAIN)
        elif k == "useless":
            n = len(social._SELF_DIM_PLAIN)
        elif k == "wronged":
            n = len(social._WRONGED_PLAIN)
        ok(n >= 6, "%s 有 %d 句" % (k, n))

    print("\n合计 %d 项，未通过 %d 项" % (PASS + FAIL, FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
