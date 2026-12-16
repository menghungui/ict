#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""联网层的反证：把实现一处一处改坏，看 eval_netinfo 会不会当场报红。

为什么必须单独跑这一套：这一层的错法全是「看着通顺、其实答错事」——
拿事故新闻当闲聊素材、拿旧新闻当今天、把「胸口疼」接成新闻查询。
那种错断言不红，就等于没写（MEMORY 第 9、13 条）。

跑法：python tools/proof_netinfo.py
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "v2api", "netinfo.py")

CASES = [
    ("去掉新鲜度校验（旧闻照念）",
     "    return ( _today() - d).days <= 1",
     "    return True"),
    ("去掉事故/纪检过滤（拿去当闲聊）",
     "    if any(w in s for w in _AVOID):\n        return False",
     "    if False:\n        return False"),
    ("去掉身体让路（胸口疼被当成查新闻）",
     "    if any(w in t for w in _BODY):\n        return None",
     "    if False:\n        return None"),
    ("去掉账单排除（问电费多少钱被当成问政策）",
     "        if any(w in t for w in _BILL):\n            return None",
     "        if False:\n            return None"),
    # 改坏的位置要是 **_say_news** 那一处：断言测的是新闻那条路，
    # 改 _say_topic 里同名的那一行不会响（2026-12-11 就是这么失效一次的）。
    ("去掉小包口吻（两个角色说同一句）",
     '    head0 = "我给您瞅了一眼 —— " if who == "elf" else ""',
     '    head0 = ""'),
    ("网不通时假装查到了（编一条出来）",
     '    return {"ok": False, "say": say, "items": [], "kind": "news", "why": why,',
     '    return {"ok": True, "say": say, "items": ["今天没什么大事"], "kind": "news", "why": why,'),
    # 2026-12-11 服务器实测 429 之后补的四条
    ("把 429 当网不通（让老人去拔路由器）",
     '        return None, ("busy" if code in _BUSY_CODE else "error")',
     '        return None, "error"'),
    ("只试第一个源（限流就整层瘫掉）",
     "    for url in SRC_LIST:",
     "    for url in SRC_LIST[:1]:"),
    ("全被限流时把存下的也扔掉（干说查不着）",
     "    if old:",
     "    if False:"),
    ("旧数据冒充今天（不念日期）",
     '        if d.get("old"):',
     "        if False:"),
]


def run():
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT + os.pathsep + os.path.join(ROOT, "tools", "_fakestack")
    p = subprocess.run([sys.executable, os.path.join(HERE, "eval_netinfo.py")],
                       capture_output=True, text=True, env=env, cwd=ROOT)
    out = p.stdout or ""
    fails = len([l for l in out.split("\n") if l.strip().startswith("✗")])
    # 脚本没跑完就当没测过 —— 崩了报「0 失败」是最常见的假绿（MEMORY 第 10 条）
    finished = "跑完" in out
    return fails, finished, out


def main():
    orig = io.open(SRC, encoding="utf-8").read()
    base_fails, base_fin, _ = run()
    print("基线：失败 %d 项，跑完=%s" % (base_fails, base_fin))
    if base_fails or not base_fin:
        print("基线就不绿，反证没有意义")
        return 2

    bad_hits = 0
    for name, a, b in CASES:
        if a not in orig:
            print("【%s】找不到要改的那段 —— 代码已经变了，这条反证失效" % name)
            bad_hits += 1
            continue
        io.open(SRC, "w", encoding="utf-8").write(orig.replace(a, b, 1))
        fails, fin, out = run()
        io.open(SRC, "w", encoding="utf-8").write(orig)
        flag = "红 %d 项" % fails if fails else "**没红 —— 这条断言是摆设**"
        print("【%s】%s" % (name, flag))
        if not fails or not fin:
            bad_hits += 1
            for l in out.split("\n"):
                if l.strip().startswith("✗"):
                    print("     ", l.strip()[:90])

    io.open(SRC, "w", encoding="utf-8").write(orig)
    print("\n反证共 %d 条，失效 %d 条" % (len(CASES), bad_hits))
    return 1 if bad_hits else 0


if __name__ == "__main__":
    sys.exit(main())
