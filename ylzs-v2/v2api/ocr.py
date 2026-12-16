# -*- coding: utf-8 -*-
"""
华为云 OCR 通用文字识别：老人发来的截图 / 照片 → 文字。

为什么这件事必须做（2026-11-24 用户实测点名）：
    老人不会打字，最常做的是**直接把手机截图甩过来** —— 缴费单、银行短信、
    「中奖通知」、化验单、药盒。原来我们只回一句「照片我收着了」，
    等于把一张写着诈骗话术的图当成风景照。老人发图就是要你看，
    看不见就等于这个产品在他最需要的时候哑了。

为什么用通用文字识别，不用「图像理解」：
    · 老人发的图九成是**文字**（截图、单据、短信），认出字就够了；
    · MaaS 那个模型是纯文本的（deepseek 系列不接受图片输入），走不通；
    · 通用文字识别按次计费、最便宜，且不编内容 —— 认不出就说认不出，
      不会像多模态模型那样「看图说话」编一个不存在的诊断。

设计原则和 sis.py / db.py 一致：连不上不能把产品弄坏。
    · 没装 SDK、没配 AK/SK → available() 返回 False，调用方给老人一句人话
    · 调用失败 → 返回 (None, 原因)，绝不抛异常往上冒
    · 成功 → 返回 (文字, "")

凭证复用 SIS 那一套 AK/SK（同一个 IAM 用户，同一个区域 cn-north-4）。
若以后想用单独的 IAM 子用户，在 .env 里加 OCR_AK / OCR_SK 即可覆盖。
"""
import io
import json
import os
import socket
import threading
import urllib.request

import sis          # 借它的 .env 读取（只捞 SIS_*，但 OCR 用的就是这组）与内网判断

# 和 SIS 一样只在北京四：区域不匹配时 SDK 会连到没有 OCR 服务的端点，
# 报的是「接口不存在」，比「没权限」更难查。
_REGION = "cn-north-4"
_HOST = "ocr.cn-north-4.myhuaweicloud.com"

_SDK = False
_SDK_ERR = ""
OcrClient = None
OcrRegion = None
RecognizeGeneralTextRequest = None
GeneralTextRequestBody = None
BasicCredentials = None
ClientRequestException = None

try:
    from huaweicloudsdkcore.auth.credentials import BasicCredentials as _BC
    from huaweicloudsdkcore.exceptions import exceptions as _EX
    from huaweicloudsdkocr.v1.region.ocr_region import OcrRegion as _RG
    from huaweicloudsdkocr.v1 import (
        OcrClient as _OC,
        RecognizeGeneralTextRequest as _RQ,
        GeneralTextRequestBody as _BD,
    )

    BasicCredentials = _BC
    ClientRequestException = _EX.ClientRequestException
    OcrRegion = _RG
    OcrClient = _OC
    RecognizeGeneralTextRequest = _RQ
    GeneralTextRequestBody = _BD
    _SDK = True
except Exception as e:  # noqa: BLE001
    _SDK_ERR = "%s: %s" % (type(e).__name__, e)

_client = None
_lock = threading.Lock()
_last = {"ok": None, "why": "", "at": ""}

# 内网 DNS 的坑（和 sis.py 同一个，只是换了域名）：
# ECS 在 VPC 里，域名可能被解析成 100.125.x.x 这类内网地址，
# 请求被 APIG 当成「内网客户端」拒掉，报 inner network。
# 和 SIS 不同的是：我不知道 OCR 这个域名对应的公网 APIG IP，
# 所以不预置常量，而是在真遇到时用阿里 DoH 现查一次再钉。
# 查不到就如实失败（health 里能看到原因），不静默降级成「认不出字」——
# 那会让老人以为是自己拍糊了。
_DOH = "https://dns.alidns.com/resolve?name=%s&type=A"
_pin = {"done": False, "ip": "", "why": ""}
_orig_gai = None


def _pick_ip():
    """用 DoH 查这个域名的公网 A 记录。拿不到返回空串。"""
    try:
        req = urllib.request.Request(
            _DOH % _HOST,
            headers={"Accept": "application/dns-json", "User-Agent": "ylzs/1.0"},
        )
        with urllib.request.urlopen(req, timeout=4) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        for ans in (data.get("Answer") or []):
            ip = str(ans.get("data") or "").strip()
            if ip and ":" not in ip and not sis._not_public(ip):
                return ip
    except Exception:  # noqa: BLE001
        pass
    return ""


def _pin_if_inner():
    """解析一次；拿到内网地址就用 DoH 查到的公网 IP 顶上去。"""
    global _orig_gai
    if _pin["done"]:
        return
    _pin["done"] = True
    try:
        infos = socket.getaddrinfo(_HOST, 443, 0, socket.SOCK_STREAM)
        addrs = sorted({i[4][0] for i in infos if i[4]})
    except OSError as e:
        _pin["why"] = "dns-fail: %s" % e
        return
    if not [a for a in addrs if sis._not_public(a)]:
        _pin["why"] = "dns-public"
        return

    ip = (os.environ.get("OCR_PUBLIC_IP") or "").strip() or _pick_ip()
    if not ip:
        _pin["why"] = "dns-inner-no-ip"     # 内网且查不到公网 IP，只能失败
        return
    _orig_gai = socket.getaddrinfo

    def _patched(host, port, *args, **kwargs):
        name = host.decode("ascii", "ignore") if isinstance(host, bytes) else host
        if name == _HOST:
            return _orig_gai(ip, port, *args, **kwargs)
        return _orig_gai(host, port, *args, **kwargs)

    socket.getaddrinfo = _patched
    _pin["ip"] = ip
    _pin["why"] = "dns-inner->%s" % ip


def _cred():
    """返回 (ak, sk, project_id)；缺任何一个都算没配。

    2026-11-25 补 project_id —— 这一条是「手机发了图还是认不出来」的真凶之一：
    只给 AK/SK 时，SDK 在第一次调用前会**先去 IAM 查一次 project id**
    （`Failed to get project id of region 'cn-north-4'`），凭空多一次外网往返；
    在 ECS 的 VPC 里这一步和 SIS 踩过的是同一个坑（内网 DNS 把 IAM 指到
    100.125.x.x，APIG 直接 401），于是「建客户端」就失败，老人那边看到的是
    「图我认不出来」。sis.py 早就把 project_id 显式传进去了，OCR 漏了这一步。
    本机实测对比：不带 pid → 报 Failed to get project id / 401 IAM；
    带上 pid → 只发一次请求、直接打到 ocr 端点（返回签名不对的 400，说明路通了）。
    """
    sis._ensure_env()
    ak = (os.environ.get("OCR_AK") or os.environ.get("SIS_AK") or "").strip()
    sk = (os.environ.get("OCR_SK") or os.environ.get("SIS_SK") or "").strip()
    pid = (os.environ.get("OCR_PROJECT_ID")
           or os.environ.get("SIS_PROJECT_ID") or "").strip()
    if not ak or not sk:
        return "", "", ""
    return ak, sk, pid


def available():
    if not _SDK:
        return False
    ak, sk, pid = _cred()
    return bool(ak and sk and pid)


def status():
    """给 /api/v2/health 的现场证据：别看控制台，看这里。"""
    ak, sk, pid = _cred()
    return {
        "backend": "ocr" if (_SDK and ak and sk and pid) else "off",
        "sdk": _SDK,
        "sdk_error": _SDK_ERR,
        "ak": bool(ak),
        "sk": bool(sk),
        "project_id": bool(pid),
        "region": _REGION,
        "dns": _pin["why"],
        "dns_ip": _pin["ip"],
        "last_ok": _last["ok"],
        "last_why": _last["why"],
        "last_at": _last["at"],
    }


def _client_or_none():
    global _client
    if _client is not None:
        return _client
    ak, sk, pid = _cred()
    if not ak or not sk:
        _last["why"] = "缺 AK/SK"
        return None
    if not pid:
        # 不传 pid 也能用，但会先去 IAM 查一次 project id —— 服务器上
        # 这一步就是「认不出图」的最常见原因，所以宁可明说。
        _last["why"] = "缺 project_id（.env 里加 SIS_PROJECT_ID 或 OCR_PROJECT_ID）"
        return None
    with _lock:
        if _client is not None:
            return _client
        _pin_if_inner()
        try:
            # 注意：region 挂在 builder 上，不在 BasicCredentials 上。
            # 写成 BasicCredentials(...).with_region(...) 会报
            # AttributeError: 'BasicCredentials' object has no attribute 'with_region'
            # —— 2026-11-24 第一次就踩在这里，SDK 文档的示例是 builder 写法。
            # 第三个参数 project_id 一定要给：不给就得先去 IAM 查一次。
            cred = BasicCredentials(ak, sk, pid)
            _client = (OcrClient.new_builder()
                       .with_credentials(cred)
                       .with_region(OcrRegion.CN_NORTH_4)
                       .build())
        except Exception as e:  # noqa: BLE001
            _last["ok"] = False
            _last["why"] = "client: %s: %s" % (type(e).__name__, e)
            return None
    return _client


def _bare(image_b64):
    """剥掉 data:image/png;base64, 前缀 —— SDK 只收裸 base64。

    单独抽出来是为了能测：前端发来的一定带前缀，这一句要是哪天被删掉，
    表现是每张图都 400，而错误码只会说「图不合规」，根本查不到这儿。
    """
    s = (image_b64 or "").strip()
    if s.startswith("data:") and "," in s:
        s = s.split(",", 1)[1]
    return s


def read(image_b64, quick=False):
    """
    识别一张图。返回 (文字, 错误原因)；失败时文字为空串。

    **quick 默认改成 False 了（2026-12-01）**。原来默认 True 走「快速模式」，
    当时写下的理由是「老人不会等 —— 一张图识别超过 3 秒，他就以为卡死了」。
    但用户真机实测把这个理由推翻了：
      一张 430 KB 的整屏手机截图（图里有几十个汉字），快速模式只认出「中春」两个字。
    原因是 quick_mode 只找图里最显眼的一两处文字，对「整屏密集排版」几乎等于没认。
    慢 1–2 秒换认得全，这个交换对老人是值的 ——
    **认出半句错话，比慢两秒糟得多**（下面那句「认出错了您直接说」也是白写的）。

    detect_direction=True 一起开：老人截图常常是横着拿手机截的，
    不开这个，竖排的字会读成乱码。
    """
    img = _bare(image_b64)
    if not img:
        return "", "没收到图片"
    if not _SDK:
        return "", "识别服务没装（缺 huaweicloudsdkocr）"
    cli = _client_or_none()
    if cli is None:
        return "", _last["why"] or "识别服务没配上（缺 AK/SK）"

    try:
        body = GeneralTextRequestBody(image=img, quick_mode=bool(quick),
                                      detect_direction=True)
        req = RecognizeGeneralTextRequest(body=body)
        resp = cli.recognize_general_text(req)
        text = _join(resp)
        if not text:
            _mark(False, "图里没认出字")
            return "", "图里没认出字"
        _mark(True, "")
        return text, ""
    except Exception as e:  # noqa: BLE001
        detail = ""
        if ClientRequestException is not None and isinstance(e, ClientRequestException):
            detail = getattr(e, "error_msg", "") or str(e)
            code = getattr(e, "error_code", "")
            if code:
                # 先按码翻成人话，再把人话和原始码一起留下 —— health 里给的是这一条，
                # 队长看一眼就知道该去控制台点哪个开关，不用去猜 APIG.0602 是什么。
                detail = "%s（%s）" % (_human(code, detail), code)
        else:
            detail = "%s: %s" % (type(e).__name__, e)
        _mark(False, detail[:300])
        return "", detail[:300]


def _human(code, msg):
    """把华为云的错误码翻成「该干什么」。

    只翻我们真可能撞上的几个 —— 翻错比不翻更糟（会把人引到错的开关上）。
    翻译表里的每一句都指向一个具体动作：去控制台开通、换张图、等一分钟。
    """
    c = (code or "").strip()
    table = {
        # 密钥 / 签名（这两条是我们在本机用假密钥真打到华为云时看到的原文：
        #   APIGW.0301 Incorrect IAM authentication information）
        "APIGW.0301": "密钥不对（AK/SK 与这个区域不匹配）",
        "APIG.0301": "密钥不对（AK/SK 与这个区域不匹配）",
        "APIGW.0302": "AK 为空或格式不对",
        # 权限 / 开通（4204 是「这个接口没有订阅」的标准码）
        "ModelArts.4204": "OCR 服务还没开通（控制台 → 文字识别 OCR → 开通）",
        "APIGW.0304": "这个账号没有 OCR 的权限",
        # 图本身
        "AIS.0102": "这张图的格式不支持（换 JPG/PNG）",
        "AIS.0103": "这张图的尺寸不合适（太大或太小）",
        "AIS.0104": "这张图里有 OCR 处理不了的内容",
        # 频率 / 额度
        "APIG.0308": "调用太频繁了，等一分钟再试",
        "APIGW.0308": "调用太频繁了，等一分钟再试",
    }
    # 表里没有的一律原样回（带码）。不硬翻：翻错会把队长引到错的开关上，
    # 比如 APIG.0602 到底是「图不合规」还是「签名不对」，我们没验过，就不写死。
    return table.get(c) or (msg or "调用失败")


def _mark(ok, why):
    _last["ok"] = bool(ok)
    _last["why"] = why
    try:
        import datetime
        _last["at"] = datetime.datetime.now().strftime("%H:%M:%S")
    except Exception:  # noqa: BLE001
        pass


def _join(resp):
    """
    把 SDK 返回的识别结果拼成一段文字。

    结构：resp.result.words_block_list[*].words，按行给。
    空白块丢掉；行与行之间用换行 —— 单据的「项目 / 金额」分两行时，
    粘成一行就看不出哪笔钱对哪一项了。
    """
    try:
        blocks = getattr(getattr(resp, "result", None), "words_block_list", None) or []
    except Exception:  # noqa: BLE001
        return ""
    lines = []
    for b in blocks:
        w = (getattr(b, "words", "") or "").strip()
        if w:
            lines.append(w)
    return "\n".join(lines)
