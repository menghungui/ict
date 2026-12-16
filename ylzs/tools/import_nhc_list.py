# -*- coding: utf-8 -*-
"""把国家卫健委《先天性结构畸形救助项目定点医疗机构名单》导入为白名单数据。

为什么用这份名单
----------------
它是国家卫健委官网公开发布的附件（附件2，279 家），**表格里带「机构网址」一栏**。
这是目前能拿到的最硬的批量来源：出处是部委文件本身，不是我按名字去搜出来的。
全国执业登记的医院有三万多家，任何一份名单都不是全量；这份名单的价值不在覆盖，
在于它给了一个可引用的起点，且每条都能在材料里指向原始文件。

复现步骤
--------
1. 下载原始附件（.doc）：
   https://www.nhc.gov.cn/fys/c100077/202110/7f59beaba4f141429da59f9e2969f638/files/1732845337608_10617.doc
2. 用 Word 转成纯文本（UTF-16 / GBK 均可，本脚本自动试）：
   PowerShell:
     $w = New-Object -ComObject Word.Application; $w.Visible = $false
     $d = $w.Documents.Open("<src>.doc", $false, $true)
     $d.SaveAs2("<dst>.txt", 7); $d.Close(0); $w.Quit()
3. 运行本脚本：
   python tools/import_nhc_list.py <dst>.txt

输出
----
backend/algo/official_hospitals.py —— 每行一条 (省份, 全名, 别名, 网址)。
别名只放「全名去掉市/省字」「括号里的别称」两种，不做模糊缩写：
「人民医院」这种短键会同时命中上百家，宁可匹配不到，也不能匹配错。

本脚本不联网、不调用模型。名单里网址为空的行直接丢弃 —— 没有网址就没有可跳的页面。
"""

import io
import os
import re
import sys

ORG = re.compile(r"医院|保健院|保健所|中心|卫生院|防治所|研究所|门诊部|疗养院|医学中心")
ADDR_HINT = re.compile(r"号|路|街|区|院区|镇|村|道")
PUNCT = re.compile(r"[（）()【】\[\]\s]")
# 泛称：整串只有「人民/儿童/中心/中医/第 N」+「医院」这种，没有地名或品牌。
# 「武汉大学人民医院」截出来的简称就是「人民医院」—— 全国几十家都叫这个，
# 拿它当键等于把老人随机送到一家。整串保留地名或品牌的（华西、西京、湘雅二）才留。
GENERIC = re.compile(
    r"^(第[一二三四五六七八九十百\d]+)?"
    r"(人民|儿童|中心|中医|中西医结合|妇产|妇幼|肿瘤|口腔|眼科|骨科|传染|精神|康复|附属|职工)?"
    r"(医院|保健院|卫生院|门诊部)$"
)


def read_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-16", "gbk", "utf-8"):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        if "医院" in text:
            return text
    raise SystemExit("读不出中文，确认一下是不是 Word 转出来的纯文本")


def parse(text):
    """按「网址行」锚定，往前找机构名称和地址。

    纯文本里表格被拆成一行一字段，偶尔名称会跨两行（主名一行、括号别称一行），
    地址也会跨行。这里用内容特征回推，不按固定行距，避免整体错位。
    """
    lines = [l.strip() for l in text.splitlines()]
    rows = []
    for i, line in enumerate(lines):
        if not line.startswith("http"):
            continue
        name = ""
        alias = ""
        addr = ""
        # 从网址行往前最多看 4 行
        window = [lines[j] for j in range(max(0, i - 4), i)]
        # 地址行通常是紧挨网址的上一行
        if window and ADDR_HINT.search(window[-1]):
            addr = window[-1]
            window = window[:-1]
        if window:
            tail = window[-1]
            if tail.startswith(("（", "(")):
                # 名称跨行：主名在上一行，括号里是别称
                name = window[-2] if len(window) >= 2 else tail
                alias = PUNCT.sub("", tail)
            elif ORG.search(tail):
                name = tail
            elif len(window) >= 2 and ORG.search(window[-2]):
                # 上一行不是机构名（多数是被挤到上一格的内容），再往上一行找
                name = window[-2]
        name = PUNCT.sub("", name)
        if not name or not ORG.search(name):
            continue
        rows.append((name, alias, addr, line))
    return rows


def make_entry(name, alias):
    """生成 (全名, 别名串)。别名宁缺勿滥。

    老人不会说「中南大学湘雅二医院」，只会说「湘雅二医院」。
    所以从「大学/学院」之后截一段当简称；但截出来如果是「第一医院」
    「儿童医院」这种泛称，靠后面的唯一性过滤自然会被丢掉。
    """
    keys = [name]
    if alias and alias != name and len(alias) >= 5:
        keys.append(alias)

    # 「中南大学湘雅二医院」→「湘雅二医院」「上海交通大学医学院附属新华医院」→「新华医院」
    pos = max([name.rfind(m) for m in ("大学", "学院")] + [-1])
    if pos > 0:
        rest = name[pos + 2:]
        if rest.startswith("附属"):
            rest = rest[2:]
        if len(rest) >= 4 and ORG.search(rest):
            keys.append(rest)

    # 「天津市儿童医院」→「天津儿童医院」：老人说话常把「市」省掉。
    # 只认开头的区划（前 4 个字以内），不动「市中心医院」这种词中间的「市」。
    for prefix_len in (3, 4):
        head = name[:prefix_len]
        if head.endswith(("市", "省")) and len(name) > prefix_len + 3:
            keys.append(name[: prefix_len - 1] + name[prefix_len:])
            break
    # 去重且保序
    out = []
    for k in keys:
        if k not in out:
            out.append(k)
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit("用法：python tools/import_nhc_list.py <名单.txt>")
    rows = parse(read_text(sys.argv[1]))

    merged = {}
    for name, alias, addr, url in rows:
        if name in merged:
            continue
        merged[name] = (alias, addr, url)

    # 别名唯一性：同一个键指向两家就丢掉这个键
    key_owner = {}
    for name, (alias, _, _) in merged.items():
        for k in make_entry(name, alias):
            key_owner.setdefault(k, set()).add(name)

    out = []
    for name in merged:
        alias, addr, url = merged[name]
        keys = [k for k in make_entry(name, alias) if len(key_owner[k]) == 1]
        # 全名一定留；简称如果是纯泛称就丢（「人民医院」不指向任何一家）
        keys = [k for k in keys if k == name or not GENERIC.match(k)]
        out.append((keys, addr, url))

    out.sort(key=lambda x: x[0][0])

    here = os.path.dirname(os.path.abspath(__file__))
    target = os.path.join(here, "..", "backend", "algo", "official_hospitals.py")
    target = os.path.normpath(target)

    buf = io.StringIO()
    buf.write('# -*- coding: utf-8 -*-\n')
    buf.write('"""国家卫健委《先天性结构畸形救助项目定点医疗机构名单》导入结果。\n\n')
    buf.write("本文件由 tools/import_nhc_list.py 生成，不要手工改；要改请改脚本后重新生成。\n")
    buf.write("每行：(别名元组, 地址, 官网网址)。别名已做过唯一性过滤 ——\n")
    buf.write("同一个别名指向两家机构时该别名被丢弃，宁可匹配不到也不匹配错。\n\n")
    buf.write("局限（材料里必须如实写）：\n")
    buf.write("1. 名单是 2021-10 版，网址未逐条实测连通性，可能有个别已改域名；\n")
    buf.write("2. 名单只有 %d 家（带网址），不是全国医院全量，全国医院三万多家；\n" % len(out))
    buf.write("3. 名单机构以妇幼、儿童专科为主，这是项目性质决定的，不代表综合医院覆盖。\n")
    buf.write('"""\n\n')
    buf.write("SOURCE = (\n")
    buf.write('    "国家卫健委《先天性结构畸形救助项目定点医疗机构名单》"\n')
    buf.write('    "（附件2，2021-10，nhc.gov.cn 公开发布）"\n')
    buf.write(")\n\n")
    buf.write("HOSPITALS = (\n")
    for keys, addr, url in out:
        k = ", ".join('"%s"' % x for x in keys)
        if len(keys) == 1:
            k += ","
        buf.write('    ((%s), "%s", "%s"),\n' % (k, addr.replace('"', ""), url))
    buf.write(")\n")

    with open(target, "w", encoding="utf-8") as f:
        f.write(buf.getvalue())
    print("写入 %s，共 %d 家" % (target, len(out)))


if __name__ == "__main__":
    main()
