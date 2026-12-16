# -*- coding: utf-8 -*-
"""陪您办的反证：把实现一处一处改坏，看 eval_service 会不会当场报红。

为什么单独留一份：这一层的错法全是「看着通顺、其实答错事」
（把「我胸口疼」当「没装软件」、把支付宝指到微信的入口）。
那种错断言不红，就等于没写。
跑法：python tools/proof_service.py
"""
import io
import os
import subprocess

P = 'v2api/service.py'
orig = io.open(P, encoding='utf-8').read()
env = dict(os.environ)
env["PYTHONPATH"] = "D:/ylzs-v2;D:/ylzs-v2/tools/_fakestack"

cases = [
    ("整组求助词删掉", '''STUCK = ("不会", "不太会", "不会弄", "弄不了", "看不懂", "看不着", "看不见",
         "找不着", "找不到", "点哪儿", "点哪", "怎么点", "弄不来", "弄不明白",
         "不明白", "太麻烦", "字太小", "没有这个", "点不进去", "卡住", "进不去",
         "在哪儿点", "哪个是", "帮帮我")''', 'STUCK = ()'),
    ("支付宝入口改成微信那句", '("pay", "支付宝"): "支付宝首页，中间那一排找「生活缴费」，找不到就点「更多」再找。"',
     '("pay", "支付宝"): "微信底下点「我」，再点「服务」，里头有个「生活缴费」，水电气都在里面。"'),
    ("去掉身体让路", '    if _sick(body):\n        return None, None', '    if False:\n        return None, None'),
    ("答应开窗时不给 pip=yes", '                    pip="yes")', '                    pip=None)'),
    ("推荐里改成「最热门」", 'lines = ["那我给您说几个常见的，不是排行榜，就是大家用得多的几个："]',
     'lines = ["这几个是最热门的："]'),
    # 2026-12-11 加了公交之后补的三条
    ("车来了的入口指成交费那句",
     '("bus", "车来了"): "车来了打开就是一页线路，顶上搜索框直接打「几路」，按一下搜索就出来。"',
     '("bus", "车来了"): "微信底下点「我」，再点「服务」，里头有个「生活缴费」，水电气都在里面。"'),
    ("推荐时不念官网地址（老人还是不知道去哪儿下）",
     "    if off:", "    if False:"),
    ("「装好了」这一格不接（指过去的门，下一句答不上）",
     "            pick = _app_of(body) or _default_app(fam)",
     "            return None, None"),
]

for name, a, b in cases:
    if a not in orig:
        print("!! 反证锚点没找到：", name)
        continue
    io.open(P, 'w', encoding='utf-8').write(orig.replace(a, b, 1))
    out = subprocess.run(["python", "tools/eval_service.py"],
                         capture_output=True, text=True, env=env).stdout
    fails = [l for l in out.split("\n") if l.strip().startswith("✗")]
    print("【%s】失败 %d 项" % (name, len(fails)))
    for f in fails[:3]:
        print("     ", f.strip()[:96])

io.open(P, 'w', encoding='utf-8').write(orig)
print("已恢复原样")
