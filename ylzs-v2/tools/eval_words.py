# -*- coding: utf-8 -*-
"""对外文案用词体检：屏幕上不许再出现「街坊」。

为什么单独做一套（2026-12-11）：
    用户 12-10 真机实测后明确说「『街坊』换成『社区』，老人说的是社区／我们小区」。
    当时只改了主入口那张功能卡的五行，其余页面和话术漏了 —— 一扫描 28 处命中，
    散在 7 个文件里。这种「散落的旧词」人眼守不住，只能扫。

判据分两类，不能混（混了就出事）：
    ① 要改的：我们说给老人听的话 —— say / again / options、页面文案、提示语；
    ② 不能改的：老人自己可能说的话 —— terms / block 里的关键词
       （他会说「街坊在哪」，听得懂才能接得住，删了就接不住了）。
所以用 AST 把 terms / block 里的字符串挖出来当白名单，
其余字符串常量只要含「街坊」就报。文档字符串同理放行（里面讲的是历史原因）。

跑法：python tools/eval_words.py
"""
import ast
import glob
import os
import re
import sys

WORD = "街坊"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 这些关键字里的字符串是「老人可能说的话」，不是我们说的话
KEEP_KW = {"terms", "block", "keywords", "aliases", "said", "phrases"}

# 有几个词表不是写在 terms= 里，而是以元组形式散在 RULES / 匹配表里
# （guard.py 的 street 关键词、social.py 的搬家词表）。
# 这些同样是「老人说的话」，整串精确相等才放行 —— 用包含关系放行会把长句也漏掉。
KEEP_LITERALS = {"街坊", "老街坊", "街坊没"}


def blank_comments(s):
    """把注释挖成等量换行，行号不变 —— 行号一变，报出来的位置就是错的。"""
    def keep_lines(m):
        return "\n" * m.group(0).count("\n")
    s = re.sub(r"/\*[\s\S]*?\*/", keep_lines, s)
    s = re.sub(r"<!--[\s\S]*?-->", keep_lines, s)
    return s


def html_hits(text):
    """返回 [(行号, 那一行)]。只看可见文案（注释已挖掉）。"""
    out = []
    for i, ln in enumerate(blank_comments(text).split("\n"), 1):
        if WORD in ln:
            out.append((i, ln.strip()[:90]))
    return out


def py_hits(src):
    """返回 (命中列表, 白名单跳过数, 字符串常量总数)。

    白名单 = terms/block 等关键字里的字符串 + 文档字符串。
    """
    tree = ast.parse(src)
    keep = set()

    for node in ast.walk(tree):
        # 文档字符串：讲历史原因时会提到这个词，不算文案
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                d = body[0].value
                keep.add((d.lineno, d.col_offset))
        # 关键词表：老人说的话
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg in KEEP_KW:
                    for el in ast.walk(kw.value):
                        if isinstance(el, ast.Constant) and isinstance(el.value, str):
                            keep.add((el.lineno, el.col_offset))

    hits, skipped, total = [], 0, 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            total += 1
            if WORD not in node.value:
                continue
            if (node.lineno, node.col_offset) in keep or node.value in KEEP_LITERALS:
                skipped += 1
            else:
                # 报「真正含这个词的那一行」，不是语句首行 ——
                # 否则报出来的位置和要改的位置差两三行，照着改会改错地方。
                line = next((x for x in node.value.split("\n") if WORD in x),
                            node.value.split("\n")[0])
                hits.append((node.lineno, line.strip()[:90]))
    return sorted(hits), skipped, total


def main():
    rows = []
    nfile = 0
    nstr = 0
    nskip = 0

    htmls = [f for f in sorted(glob.glob(os.path.join(ROOT, "web", "*.html")))
             if not os.path.basename(f).startswith("_")]
    for f in htmls:
        nfile += 1
        text = open(f, encoding="utf-8", errors="replace").read()
        for ln, t in html_hits(text):
            rows.append((os.path.relpath(f, ROOT), ln, t))

    for f in sorted(glob.glob(os.path.join(ROOT, "v2api", "*.py"))):
        nfile += 1
        src = open(f, encoding="utf-8", errors="replace").read()
        try:
            hits, skip, total = py_hits(src)
        except SyntaxError as e:
            print("  解析失败：%s（%s）" % (os.path.relpath(f, ROOT), e))
            rows.append((os.path.relpath(f, ROOT), 0, "文件无法解析，等于没检查"))
            continue
        nstr += total
        nskip += skip
        for ln, t in hits:
            rows.append((os.path.relpath(f, ROOT), ln, t))

    print("扫了 %d 个文件（%d 个页面 + 后端模块），字符串常量 %d 条"
          % (nfile, len(htmls), nstr))
    print("其中 %d 条是老人可能说的话（terms/block），按规则放行" % nskip)
    print("对外文案里还剩 %d 处「%s」，应为 0 处" % (len(rows), WORD))
    for f, ln, t in rows:
        print("  %-22s:%-5s %s" % (f, ln, t))

    # ── 自检：判据本身不许「怎么都不响」 ──
    checks = []
    checks.append(("扫描范围够大（≥20 个文件）", nfile >= 20, nfile))
    checks.append(("确实读到了字符串常量（≥800 条）", nstr >= 800, nstr))
    # 正例：一句招人的话必须被抓到
    demo = "点一下就算赞了，街坊那边能看见。\n"
    checks.append(("正例能被抓到", len(html_hits(demo)) == 1, html_hits(demo)))
    # 反例：terms 里的不许报
    demo_py = 'x = dict(kind="a", terms=["街坊在哪"], say="好的")\n'
    h, s, _ = py_hits(demo_py)
    checks.append(("terms 里的放行、say 里的照报", len(h) == 0 and s == 1, (h, s)))
    # 反例：注释里的不许报
    demo_html = "<!-- 老街坊 -->\n<p>社区</p>\n"
    checks.append(("注释里的不报", len(html_hits(demo_html)) == 0, html_hits(demo_html)))
    # 反例：精确白名单只放行整串，带同样字眼的长句必须照报
    demo_py = 'x = "老街坊了，心里惦记。"\n'
    h, _s, _t = py_hits(demo_py)
    checks.append(("精确白名单不放过含同字的长句", len(h) == 1, h))

    bad = [c for c in checks if not c[1]]
    for c in checks:
        if not c[1]:
            print("  ✗", c[0], "→", c[2])

    total = len(checks)
    fail = len(bad) + (1 if rows else 0)
    print("合计 %d 项" % (total + 1))
    print("失败 %d 项" % fail)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
