# -*- coding: utf-8 -*-
"""归一化的基线探针（2026-12-07）

为什么要它：project 里有四份「全角转半角、去空格标点」的实现
（`social._norm` / `guard._normalize` / `belief._n` / `intent._base`），
AST 比对证明四份语义一致。合并成一份时，**必须证明行为一字不差**——
不能靠「我看了，一样」这句话。

用法（两个动作，先存后比）：
    python tools/probe_norm.py --baseline   # 改之前跑，存基线
    python tools/probe_norm.py --check      # 改之后跑，逐字比对

判据：`--check` 打印「40 句全部一字不差」才算等价。
任何一句不同，它会同时打出四份各自的输出，指得出是哪一份变了。

注意：这里只比「输出」，不比「实现」——合并的正当性在于行为不变，
不在于代码长得像。
"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "v2api"))

BASE = os.path.join(HERE, "_norm_baseline.json")

# 语料：真实老人说法 + 四份实现的分歧点（全角、空格、各类标点、非字符串）
CASES = [
    # 真实语料（从 39 句实测里抽，和探针共用同一批味道）
    "我今天早上起来头有点晕",
    "我闺女半个月没来看我了",
    "这个码我不会扫",
    "我睡不着",
    "我怕摔着",
    "我活着有啥意思",
    "谁让我不痛快，他也别想好过",
    "好几个月了",
    "我儿子是开出租的",
    "药我天天吃",
    # 全角字母数字（老人输入法常出）
    "ＡＢＣ１２３",
    "５点",
    "１３８００１３８０００",
    # 全角空格与半角空格混用
    "不　舒　服",
    "你 好 世 界",
    "\t换行\n也去掉\r",
    # 各类标点（实现里那条字符类要全覆盖）
    "好。", "好，", "好！", "好？", "好、", "好…", "好~", "好；", "好：",
    "好.!?~…;,:", "你好！！！", "，。！？",
    # 需要保留的东西
    "😀",
    "我糖尿病１２年",
    "abc DEF",
    "3.5 万",
    "一半，一半",
    # 边界与非字符串
    "",
    " ",
    "\u3000",
    None,
    123,
    12.5,
    [],
    {},
    True,
    "身体不舒服",
    "身體不舒服",
    "不 舒 服",
    "ＡＢＣ　１２３，测试。",
]

# 四份实现：(模块名, 属性名)
FOUR = [("social", "_norm"), ("guard", "_normalize"),
        ("belief", "_n"), ("intent", "_base")]


def collect():
    """把四份实现对同一批句子的输出抓下来。"""
    out = {}
    for mod_name, fn_name in FOUR:
        mod = __import__(mod_name)
        fn = getattr(mod, fn_name)
        rows = []
        for c in CASES:
            try:
                rows.append(fn(c))
            except Exception as e:            # 非字符串以外的意外，也要记下来
                rows.append("<<异常:%s>>" % e)
        out["%s.%s" % (mod_name, fn_name)] = rows
    return out


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("--baseline", "--check"):
        print("用法：python tools/probe_norm.py --baseline | --check")
        return 2

    cur = collect()

    if sys.argv[1] == "--baseline":
        io.open(BASE, "w", encoding="utf-8").write(
            json.dumps(cur, ensure_ascii=False, indent=1))
        print("基线已存：%s" % BASE)
        print("四份实现 × %d 句 = %d 个输出" % (len(CASES), len(CASES) * len(FOUR)))
        # 顺带报一句：四份之间现在是否互相一致（合并不该改变这一点）
        first = list(cur.values())[0]
        same = all(v == first for v in cur.values())
        print("存基线时四份互相是否一致：%s" % ("一致" if same else "不一致（下面列出）"))
        if not same:
            for i, c in enumerate(CASES):
                vals = {k: v[i] for k, v in cur.items()}
                if len(set(vals.values())) > 1:
                    print("  句[%02d] %r → %s" % (i, c, vals))
        return 0

    if not os.path.exists(BASE):
        print("没有基线文件，先跑 --baseline")
        return 2
    old = json.loads(io.open(BASE, encoding="utf-8").read())

    bad = 0
    for key in old:
        if key not in cur:
            print("少了这一份：%s" % key)
            bad += 1
            continue
        for i, c in enumerate(CASES):
            if old[key][i] != cur[key][i]:
                bad += 1
                print("变了：%s 句[%02d] %r" % (key, i, c))
                print("   改前 %r" % old[key][i])
                print("   改后 %r" % cur[key][i])

    n = len(CASES) * len(old)
    if bad == 0:
        print("%d 句 × %d 份 = %d 个输出，全部一字不差" % (len(CASES), len(old), n))
        return 0
    print("有 %d 处不同" % bad)
    return 1


if __name__ == "__main__":
    sys.exit(main())
