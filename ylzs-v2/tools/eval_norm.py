#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""归一化「只有一份」的断言（2026-12-07，用户拍板合并）

管的是：全角转半角／去空格／去标点这套规则，**全站只有一个实现**。

为什么要有这一套
----------------
合并之前有四份拷贝：`social._norm`、`guard._normalize`、`belief._n`、
`intent._base`。四份的注释都写着「和另一处同一套规则」，
靠人眼维持一致 —— 用语法树比过，当时确实一致（只差临时变量与形参名）。

真正危险的不是「当时不一致」，而是**以后不一致**：哪天改规则
（比如判问句要保留问号），只改一处，另外三处不报错、不报警，
症状是「同一句话在不同模块判成两样」。这与 D-43（变量名不存在）、
D-66（同一页另写一份解析）是同一个家族，本项目已经犯过两次。

三组：
  ① 结构 —— 四份指向同一个函数对象，且四个文件里不再有自己的循环实现；
  ② 不成环 —— `norm.py` 不许 import 任何项目内模块（当年各写一份就是为了躲环）；
  ③ 行为 —— 逐条钉住当前行为，含一条**已知取舍**（小数点半角点会被吃掉）。

用法：
    python tools/eval_norm.py
"""

import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
V2 = os.path.join(ROOT, "v2api")
sys.path.insert(0, V2)

import norm     # noqa: E402

N = [0]
BAD = []


def ok(cond, name, detail=""):
    N[0] += 1
    if cond:
        print("  OK  " + name)
    else:
        print("  FAIL " + name + ("   ← " + str(detail) if detail else ""))
        BAD.append(name)


def val(x):
    """调 norm.norm，异常不往上抛，变成一段字符串。

    为什么要这一层（2026-12-07 栽的一次）：行为断言原来是直接写
    `ok(norm.norm(None) == "", ...)`。一旦被测函数改成抛异常，
    整个脚本在第一句就崩了、没有打出任何 FAIL —— 而我按「FAIL 数」判反证，
    于是把「崩了」当成了「绿了」。**报全绿之前要先证明脚本跑完了。**
    """
    try:
        return norm.norm(x)
    except Exception as e:
        return "<<异常:%s>>" % type(e).__name__


def src_of(name):
    return io.open(os.path.join(V2, name), encoding="utf-8").read()


print("=== ① 结构：只有一份实现 ===")

# 四个模块（可能有两个都叫 norm 的解析），逐个确认拿到的是同一个函数对象
import social     # noqa: E402
import guard      # noqa: E402
import belief     # noqa: E402
import intent     # noqa: E402

ok(social._norm is norm.norm, "social._norm 就是 norm.norm")
ok(guard._normalize is norm.norm, "guard._normalize 就是 norm.norm")
ok(belief._n is norm.norm, "belief._n 就是 norm.norm")
ok(intent._base is norm.norm, "intent._base 就是 norm.norm")

# 「没有第二份实现」：全角平移那一步的特征常量 0xFEE0 只许出现在 norm.py。
# 这一条是防「以后为了躲 import 又抄一份」——抄了必然要写这行减法。
for f in ("social.py", "guard.py", "belief.py", "intent.py"):
    s = src_of(f)
    ok("0xFEE0" not in s and "0xff5e" not in s.lower(),
       f + " 里没有自己的全角平移实现", "又抄了一份")

print("")
print("=== ② 不成环：norm.py 不 import 项目内模块 ===")

nsrc = io.open(os.path.join(V2, "norm.py"), encoding="utf-8").read()

# 只看**真的 import 语句**，不看到注释里提到的字。
# 第一版这里是 `("import " + m) in nsrc`，结果 norm.py 的说明里那句
# 「`guard` 要 `import social`，反过来再 `import guard` 会成环」
# 把它判成了「引了 social 和 guard」—— 断言被自己的注释骗了。
# 与 check_ets 那次同一个毛病：字符串包含查代码，注释也算数。
import ast      # noqa: E402
_tree = ast.parse(nsrc)
_real = []
for _n in ast.walk(_tree):
    if isinstance(_n, ast.Import):
        _real += [a.name for a in _n.names]
    elif isinstance(_n, ast.ImportFrom):
        _real.append(_n.module or "")
_loops = [m for m in _real if m in ("social", "guard", "belief", "intent",
                                    "main", "kv", "orchestrator", "elfsay", "symp")]
ok(not _loops, "norm.py 只依赖 re，不引项目内模块（引了就会成环）", _loops)
ok(_real == ["re"], "norm.py 的全部 import 只有 re", _real)

print("")
print("=== ③ 行为：逐条钉住 ===")

ok(val("ＡＢＣ１２３") == "ABC123", "全角字母数字转半角", val("ＡＢＣ１２３"))
ok(val("不　舒　服") == "不舒服", "全角空格去掉", val("不　舒　服"))
ok(val("不 舒 服") == "不舒服", "半角空格去掉", val("不 舒 服"))
ok(val("好，。！？") == "好", "全角标点去掉", val("好，。！？"))
ok(val("好.!?~") == "好", "半角标点去掉", val("好.!?~"))
ok(val("好…") == "好", "省略号去掉（… 在字符类里）", val("好…"))
ok(val("好；：") == "好", "分号冒号去掉", val("好；："))
ok(val("\t换行\n也去\r") == "换行也去", "制表/换行/回车都去掉", val("\t换行\n也去\r"))
ok(val("😀") == "😀", "表情符号原样保留（不当标点删）", val("😀"))
ok(val("我闺女半个月没来看我了") == "我闺女半个月没来看我了",
   "正常中文一个字不动", val("我闺女半个月没来看我了"))
ok(val(None) == "", "None 返回空串，不抛异常", val(None))
ok(val(123) == "", "数字返回空串", val(123))
ok(val("") == "", "空串返回空串", val(""))

# 这一条不是「对」，是「当前就是这样」。写下来是为了：哪天有人改了，
# 断言会红，改的人知道这是一次有意的变更，而不是顺手改坏了。
ok(val("3.5 万") == "35万",
   "已知取舍：小数点半角点被吃掉（3.5 万 → 35万），改它要单独一轮",
   val("3.5 万"))

print("")
print("=== ④ 与改前基线逐句一致（改过 norm.py 就该重跑一次 --baseline）===")

base_path = os.path.join(HERE, "_norm_baseline.json")
if os.path.exists(base_path):
    sys.path.insert(0, HERE)
    from probe_norm import CASES      # 与探针共用同一批句子
    old = json.loads(io.open(base_path, encoding="utf-8").read())["social._norm"]
    diff = []
    for i, c in enumerate(CASES):
        got = val(c)
        if got != old[i]:
            diff.append((c, old[i], got))
    ok(not diff, "%d 句与基线逐字一致" % len(CASES), diff[:3])
else:
    print("  （没有基线文件，跳过这一组；先跑 tools/probe_norm.py --baseline）")

print("")
print("归一化：%d 项，失败 %d 项" % (N[0], len(BAD)))
sys.exit(0 if not BAD else 1)
