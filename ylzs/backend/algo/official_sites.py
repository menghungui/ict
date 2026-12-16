"""官网白名单：老人说要办某家的事时，小智只能从这里取链接。

为什么不问模型
--------------
模型给 URL 是幻觉高发区。中国医院和政务网站的域名毫无规律可循：
301 医院是 `301hospital.com.cn`，北京协和是 `pumch.cn`，北大医院是 `pkufh.com`，
北京儿童医院是 `bch.com.cn`。模型按「名字像什么」去拼，拼出来的域名往往
**真实存在**，只是注册人不是它说的那家 —— 这类站专门等着接这种流量。
对老人来说，一个能挂号、能填身份证的假医院网站，损失的就不只是时间。

所以：链接一律查表。查不到就明说查不到，不给替代品（尤其是各类第三方
挂号/代缴平台，它们中间加价、退款无门，本文件一条都不收）。

覆盖到哪一层，为什么不是全量
----------------------------
全国执业登记的医院三万多家，其中有独立官网的是少数 —— 大量二级医院、
县医院的挂号入口在省市政务 App 或微信公众号里，根本没有可跳转的网址。
官方名单（卫健委执业登记、医保局定点机构）只给名称、地址、等级，
**没有「官网」这一栏**。所以「所有被官方承认的医院 + 网址」这个东西不存在。

本文件的做法是两层：
1. 部委/市卫健委的统一门户（PORTALS）—— 没点名具体哪家时兜底；
2. 具体医院（SITES）—— 手工核实的口语别名放前面，其余来自国家卫健委
   《先天性结构畸形救助项目定点医疗机构名单》，256 家有网址，见
   official_hospitals.py 的出处说明。
查不到就是查不到，落到「打 114 / 到医院窗口」，不给猜的。

每条都带 source
---------------
材料里要能指着出处说话：「本白名单的机构网址取自国家卫健委公开文件、
域名变更取自北京市卫健委公告」。新增条目必须先核实再写进来，
凭印象补一条，等于把风险从这个文件本身引进来。
"""

import re

import official_hospitals as _nhc

# ── 医疗语境词 ─────────────────────────────────────────────────
# 纯数字别名（301、999）必须同时出现这些词才认，否则「301 路车」
# 「999 感冒灵」都会命中，那就成了乱跳。
_MEDICAL_HINT = re.compile(r"医院|挂号|看病|门诊|大夫|医生|就诊|住院|复查|体检")

# ── 口语别名（手工核实，优先于名单） ───────────────────────────
# 名单里的机构名是书面全称，老人不这么说。这一层专收口语。
# 注意：这里**不许出现泛称**。「儿童医院」「人民医院」「中心医院」在全国
# 各有几十家，裸简称必然指错 —— 名单里有 39 家儿童医院、50 家人民医院，
# 拿泛称当键等于随机送一家。
SITES_MANUAL = (
    {
        # 「解放军医院」是老人的常说法，实际指的就是解放军总医院。
        # 军队医院里 302、306 也常被这么叫，但口语里裸说「解放军医院」
        # 默认是 301；真指别家时老人一般会带院名，那种情况本表不认（宁可不给）。
        "keys": ("301医院", "301 医院", "301", "解放军总医院", "解放军总院",
                 "中国人民解放军总医院", "解放军医院", "北京解放军医院", "军总"),
        "name": "中国人民解放军总医院（301医院）",
        "url": "https://www.301hospital.com.cn/",
        "kind": "hospital",
        "source": "国家卫健委《先天性结构畸形救助项目定点医疗机构名单》所载机构网址",
    },
    {
        # 裸「协和」默认北京协和：公众语境里就是这个默认。说「福建协和」
        # 会命中名单里的福建医科大学附属协和医院（更长，优先）。
        "keys": ("北京协和医院", "协和医院", "协和"),
        "name": "北京协和医院",
        "url": "https://www.pumch.cn/",
        "kind": "hospital",
        "source": "国家卫健委《先天性结构畸形救助项目定点医疗机构名单》所载机构网址",
    },
    {
        "keys": ("北京大学第一医院", "北大第一医院", "北大医院", "北大一院"),
        "name": "北京大学第一医院",
        "url": "https://www.pkufh.com/",
        "kind": "hospital",
        "source": "国家卫健委《先天性结构畸形救助项目定点医疗机构名单》所载机构网址",
    },
    {
        # 裸「儿童医院」不收：全国 39 家都叫这个，指错就等于把老人送到
        # 另一个城市的挂号系统里。必须带城市名。
        "keys": ("北京儿童医院", "首都医科大学附属北京儿童医院"),
        "name": "首都医科大学附属北京儿童医院",
        "url": "http://www.bch.com.cn/",
        "kind": "hospital",
        "source": "国家卫健委《先天性结构畸形救助项目定点医疗机构名单》所载机构网址",
    },
    {
        "keys": ("首都儿科研究所", "儿研所", "首都儿研所"),
        "name": "首都儿科研究所附属儿童医院",
        "url": "http://www.shouer.com.cn/",
        "kind": "hospital",
        "source": "国家卫健委《先天性结构畸形救助项目定点医疗机构名单》所载机构网址",
    },
    {
        "keys": ("整形外科医院", "八大处整形", "医科院整形"),
        "name": "中国医学科学院整形外科医院",
        "url": "http://www.zhengxing.com.cn/",
        "kind": "hospital",
        "source": "国家卫健委《先天性结构畸形救助项目定点医疗机构名单》所载机构网址",
    },
)


def _host(url):
    """归一化到主机名，用来判重。

    名单和手工条目是同一个站但协议不同（http/https）或结尾斜杠不同，
    按整个 URL 去重会漏掉，按主机名去重才对。
    """
    return re.sub(r"^https?://", "", (url or "").strip().rstrip("/")).lower()


def _merge_sites():
    """手工别名在前，名单在后；同一个站只保留先出现的那条。

    再做一次全表键冲突清理：一个别名只能指向一家。名单自动生成的简称
    会撞上手工别名（「协和医院」既属于北京协和也属于福建协和），
    撞了就保留先出现的那条（手工优先），后出现的条目丢掉这个键。

    宁可少一个别名，不能让一个别名同时指向两家 —— 那就是随机送一家。
    """
    out = list(SITES_MANUAL)
    seen = {_host(item["url"]) for item in out}
    for keys, addr, url in _nhc.HOSPITALS:
        if _host(url) in seen:
            continue
        seen.add(_host(url))
        out.append({
            "keys": tuple(keys),
            "name": keys[0],
            "url": url,
            "kind": "hospital",
            "source": _nhc.SOURCE,
            "addr": addr,
        })

    first_owner = {}
    for item in out:
        for key in item["keys"]:
            first_owner.setdefault(key, item)
    for item in out:
        kept = tuple(k for k in item["keys"] if first_owner[k] is item)
        if not kept:
            raise ValueError("键冲突清理后 %s 没有可用别名" % item["name"])
        item["keys"] = kept
    return tuple(out)


SITES = _merge_sites()

# ── 官方统一平台 ───────────────────────────────────────────────
# 没点名具体哪家、但目的很明确时用这些。都是部委/市卫健委/市级公立医院
# 管理机构的门户，不是第三方代办。
#
# cities：该平台只覆盖这个城市时填城市词，全国性的留空。
# 老人说「我要挂号」却没说城市时**不能**给北京平台 —— 成都的老人
# 照着填身份证，白约一场。宁可让他说一句城市。
PORTALS = (
    {
        "keys": ("挂号", "挂个号", "预约挂号", "约个号", "预约个号", "看病", "去医院", "门诊"),
        "name": "北京市预约挂号统一平台",
        "url": "https://www.114yygh.com/",
        "kind": "portal",
        "cities": ("北京",),
        "source": "北京市卫健委公告：2019-04-01 起原 bjguahao.gov.cn 迁移至 114yygh.com",
        "note": "北京 147 家二级以上公立医院都在这上面，不收预约费",
    },
    {
        "keys": ("挂号", "预约挂号", "约个号", "约专家", "看病", "去医院", "门诊"),
        "name": "上海市级医院医联预约平台",
        "url": "https://yuyue.shdc.org.cn/",
        "kind": "portal",
        "cities": ("上海", "沪"),
        "source": "上海申康医院发展中心（上海市级公立医院管理运营机构）医联预约平台",
        "note": "中山、瑞金、华山、仁济、六院、九院等市级医院都能约",
    },
    {
        "keys": ("医保", "医保卡", "医保报销", "医保账户"),
        "name": "国家医保服务平台",
        "url": "https://fuwu.nhsa.gov.cn/",
        "kind": "portal",
        "cities": (),
        "source": "国家医保局公开提醒：官方网站域名均以 nhsa.gov.cn 结尾，其他均属仿冒",
        "note": "查医保、办异地就医备案都用这个",
    },
    {
        "keys": ("社保", "社保卡", "养老保险", "退休金", "养老金", "社保查询"),
        "name": "国家社会保险公共服务平台",
        "url": "https://si.12333.gov.cn/",
        "kind": "portal",
        "cities": (),
        "source": "人社部公告：si.12333.gov.cn 为国家社会保险公共服务平台门户",
        "note": "查缴费、打参保证明、做待遇资格认证",
    },
)


def find_site(utterance: str):
    """在白名单里找具体机构。返回条目或 None —— 找不到就是找不到，不猜。

    多个别名同时命中时取最长的那个：「北京协和医院」比「协和」更具体。
    """
    text = utterance or ""
    best = None
    for item in SITES:
        for key in item["keys"]:
            if key not in text:
                continue
            if key.isdigit() and not _MEDICAL_HINT.search(text):
                continue
            if best is None or len(key) > best[0]:
                best = (len(key), item)
            break
    return best[1] if best else None


def find_portal(utterance: str):
    """找官方统一平台。只在没点名具体机构时兜底用。

    城市性平台要求话里出现该城市名：老人说「我想挂号」而没说在哪，
    给北京平台等于让他白跑。
    """
    text = utterance or ""
    best = None
    for item in PORTALS:
        need = item.get("cities") or ()
        if need and not any(city in text for city in need):
            continue
        for key in item["keys"]:
            if key in text and (best is None or len(key) > best[0]):
                best = (len(key), item)
    return best[1] if best else None


def all_sites():
    """给材料/自检用：列出全部白名单条目。"""
    return list(SITES) + list(PORTALS)
