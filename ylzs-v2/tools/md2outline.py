#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把规整的 Markdown 底稿转成 make_docx.py 用的 outline JSON。

只认这几种写法（底稿就是按这几种写的）：
  # / ## / ###   标题
  ``` 围栏       代码块（等宽）
  | a | b |      表格（第二行是 |---| 分隔线，自动跳过）
  - 开头         无序列表
  ---            分页
  其余非空行      正文
行内 **粗体** 去掉星号（Word 里由标题样式承担加粗）。
"""
import json
import re
import sys


def parse(md_path, out_path, meta):
    lines = open(md_path, encoding="utf-8").read().split("\n")
    blocks = []
    i, n = 0, len(lines)
    in_code = False
    code_buf = []
    table_buf = []

    def flush_table():
        nonlocal table_buf
        if not table_buf:
            return
        rows = []
        for r in table_buf:
            # 单元格也要过 clean：表格里的 **粗体** 不洗会带着星号印进 Word
            cells = [clean(c) for c in r.strip().strip("|").split("|")]
            rows.append(cells)
        # 第二行是 |---|---| 分隔线
        if len(rows) >= 2 and all(re.fullmatch(r":?-{2,}:?", c) for c in rows[1] if c != ""):
            headers, body = rows[0], rows[2:]
        else:
            headers, body = rows[0], rows[1:]
        # 列数对齐，防止某行少一格时 Word 里错位
        w = len(headers)
        body = [(r + [""] * w)[:w] for r in body]
        blocks.append({"type": "table", "headers": headers, "rows": body})
        table_buf = []

    while i < n:
        line = lines[i]

        # 代码围栏
        if line.strip().startswith("```"):
            if in_code:
                blocks.append({"type": "code", "text": "\n".join(code_buf)})
                code_buf = []
                in_code = False
            else:
                flush_table()
                in_code = True
            i += 1
            continue
        if in_code:
            code_buf.append(line.rstrip("\n"))
            i += 1
            continue

        # 表格行
        if line.strip().startswith("|") and line.strip().endswith("|"):
            table_buf.append(line)
            i += 1
            continue
        else:
            flush_table()

        s = line.strip()

        if not s:
            i += 1
            continue

        if s == "---":
            blocks.append({"type": "pagebreak"})
            i += 1
            continue

        m = re.match(r"^(#{1,3})\s+(.*)$", s)
        if m:
            lv = len(m.group(1))
            blocks.append({"type": "h%d" % lv, "text": clean(m.group(2))})
            i += 1
            continue

        if s.startswith("- "):
            items = []
            while i < n and lines[i].strip().startswith("- "):
                items.append(clean(lines[i].strip()[2:]))
                i += 1
            blocks.append({"type": "bullets", "items": items})
            continue

        # 有序列表：1. 2. 3.（不识别的话会被并进同一段，挤成一行）
        if re.match(r"^\d+\.\s+", s):
            items = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                items.append(clean(re.sub(r"^\d+\.\s+", "", lines[i].strip())))
                i += 1
            blocks.append({"type": "numbered", "items": items})
            continue

        # 正文段落：连续非空行合成一段
        buf = []
        while i < n:
            s2 = lines[i].strip()
            if (not s2 or s2 == "---" or s2.startswith("|")
                    or s2.startswith("```") or s2.startswith("- ")
                    or re.match(r"^\d+\.\s", s2)
                    or re.match(r"^#{1,3}\s", s2)):
                break
            buf.append(clean(s2))
            i += 1
        if buf:
            blocks.append({"type": "p", "text": "".join(buf)})

    flush_table()

    # 封面必须排第一块
    blocks.insert(0, {"type": "cover"})

    # 目录：从实际的 h1/h2 生成，不手写，避免改了章节忘了改目录
    toc = [{"type": "h1", "text": "目录"}]
    for b in blocks:
        if b["type"] == "h1" and b.get("text") != "目录":
            toc.append({"type": "p", "text": b["text"]})
        elif b["type"] == "h2":
            toc.append({"type": "p", "text": "　　" + b["text"]})
    if len(toc) > 1:
        toc.append({"type": "pagebreak"})
        blocks[1:1] = toc

    doc = {"meta": meta, "blocks": blocks, "page_number": True}
    json.dump(doc, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return blocks


def clean(s):
    """去掉行内 Markdown 标记，Word 里不需要这些符号。"""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"`(.+?)`", r"\1", s)
    s = re.sub(r"\[(.+?)\]\((.+?)\)", r"\1", s)
    return s.strip()


if __name__ == "__main__":
    meta = {
        "title": "银龄智声 · 项目实施计划书",
        "subtitle": "面向独居老人的语音陪伴与办事入口",
        "author": "郑州西亚斯学院 · 扫皇大队 · 舒雅茹",
        "date": "2026-12-10",
    }
    bs = parse(sys.argv[1], sys.argv[2], meta)
    from collections import Counter
    print("块数 %d" % len(bs), dict(Counter(b["type"] for b in bs)))
