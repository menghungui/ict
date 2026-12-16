# -*- coding: utf-8 -*-
"""
华为云 SIS 一句话识别（语音转文字，含方言）。

**方言只在北京四支持**：四川话 / 粤语 / 上海话。换区域就只有普通话。
我们的 ECS 也在北京四，同区调用延迟几十毫秒。

设计原则和 db.py 完全一致 —— 连不上不能把产品弄坏：
    · 没装 SDK、没配 AK/SK  → available() 返回 False，调用方给老人一句人话
    · 调用失败（欠费/超时/音频格式错）→ 返回 (None, 原因)，绝不抛异常往上冒
    · 成功 → 返回 (文字, "")
这样 SIS 出任何问题，只会退化成「请用键盘打字」，不会让整个客服白屏。

为什么用官方 SDK 而不是手写 HTTP：
    SIS 的 Header 要 X-Auth-Token（IAM 临时 Token），不是 AK/SK 直接签名。
    自己算这套要先把 AK/SK 换成 securitytoken，再拿 token 调业务接口，
    几十行签名代码 + 时钟偏差处理，出错还看不出错在哪。
    官方 SDK 把这层封了，代价只是多两个 pip 包。
"""
import base64
import io
import ipaddress
import os
import socket
import threading

# 方言 → SIS 的模型特征串（语种_采样率_领域）
# 官方口径：mandarin 用 chinese_16k_common；三种方言各有独立模型串
PROP = {
    "mandarin": "chinese_16k_common",
    "sichuan": "sichuan_16k_common",
    "cantonese": "cantonese_16k_common",
    "shanghai": "shanghai_16k_common",
}

# SDK 是可选的：装不上就整体降级，不让后端起不来
_SDK = False
_SDK_ERR = ""
BasicCredentials = None
ClientRequestException = None
SisRegion = None
SisClient = None
RecognizeShortAudioRequest = None
Config = None
PostShortAudioReq = None
# 语音合成（2026-12-01 加）：有些安卓浏览器的 speechSynthesis 直接是 undefined，
# 前端念不出声时改成向服务器要一段音频，靠的就是这三个。
RunTtsRequest = None
PostCustomTTSReq = None
TtsConfig = None

try:
    from huaweicloudsdkcore.auth.credentials import BasicCredentials as _BC
    from huaweicloudsdkcore.exceptions import exceptions as _EX
    from huaweicloudsdksis.v1.region.sis_region import SisRegion as _RG
    from huaweicloudsdksis.v1 import (
        SisClient as _SC,
        RecognizeShortAudioRequest as _RQ,
        Config as _CF,
        PostShortAudioReq as _BD,
        RunTtsRequest as _TQ,
        PostCustomTTSReq as _TB,
        TtsConfig as _TC,
    )

    BasicCredentials = _BC
    ClientRequestException = _EX.ClientRequestException
    SisRegion = _RG
    SisClient = _SC
    RecognizeShortAudioRequest = _RQ
    Config = _CF
    PostShortAudioReq = _BD
    RunTtsRequest = _TQ
    PostCustomTTSReq = _TB
    TtsConfig = _TC
    _SDK = True
except Exception as e:  # noqa: BLE001
    _SDK_ERR = "%s: %s" % (type(e).__name__, e)

_client = None
_lock = threading.Lock()

# ── 华为云内网调 SIS 的坑（2026-11-21 实测踩到）─────────────────
# 现象：ECS 和 SIS 都在北京四，代码没错、AK/SK 没错，接口却回
#   401 {"error_code":"SIS.0035",
#        "error_msg":"inner network client should use VPC endpoint to call SIS."}
# 原因：VPC 里的 DNS 把 sis-ext.* 解析成内网地址（192.168.x.x），APIG 认出
#       源地址是内网客户端，就不许走公网入口，要求改用 VPC 终端节点（VPCEP）。
# 官方两条解法：买 VPCEP（按小时计费、要配终端节点和 DNS），或改 ECS 的
#       resolv.conf 让它走公网 DNS（动系统文件，可能连带影响 REDIS_HOST 这类
#       内网域名解析）。
# 我们走第三条：只在进程内把这个域名钉到 APIG 公网入口 IP。域名不变，所以
#       TLS 的 SNI 与证书校验都不受影响；请求从 EIP 出去后，APIG 看到的是
#       公网源地址，检查自然通过。
# 只在「解析结果是私有地址」时才钉 —— 本机、评委的手机、任何公网机器都不受影响。
# 万一以后这个 IP 变了：在 .env 里加一行 SIS_PUBLIC_IP=新IP 即可，不用改代码。
_SIS_HOST = "sis-ext.cn-north-4.myhuaweicloud.com"
_FALLBACK_IP = "119.3.251.87"          # 2026-11-21 用公共 DNS 解析所得
_net = {"checked": False, "pinned": "", "seen": "", "reason": ""}
_orig_gai = None


def _pin_dns():
    """
    解析一次 SIS 域名；如果拿到的是内网地址，就把 getaddrinfo 钉到公网 IP。
    返回 (是否钉了, 说明)。任何异常都当作「不用钉」，绝不让它影响调用。
    """
    global _orig_gai
    if _net["checked"]:
        return bool(_net["pinned"]), _net["reason"]
    _net["checked"] = True
    _ensure_env()
    try:
        infos = socket.getaddrinfo(_SIS_HOST, 443, 0, socket.SOCK_STREAM)
        addrs = sorted({info[4][0] for info in infos if info[4]})
    except OSError as e:
        _net["reason"] = "dns-fail: %s" % e
        return False, _net["reason"]

    _net["seen"] = ",".join(addrs)
    private = [a for a in addrs if _not_public(a)]
    if not private:
        # 全是公网地址，说明这个环境没有被劫持，不动它
        _net["reason"] = "dns-public"
        return False, _net["reason"]

    ip = (os.environ.get("SIS_PUBLIC_IP") or "").strip() or _FALLBACK_IP
    _orig_gai = socket.getaddrinfo

    def _patched(host, port, *args, **kwargs):
        name = host.decode("ascii", "ignore") if isinstance(host, bytes) else host
        if name == _SIS_HOST:
            return _orig_gai(ip, port, *args, **kwargs)
        return _orig_gai(host, port, *args, **kwargs)

    socket.getaddrinfo = _patched
    _net["pinned"] = ip
    _net["reason"] = "dns-inner->%s" % ip
    return True, _net["reason"]


def _not_public(ip):
    """
    True = 这个地址不是公网，请求发不出去（或会被当成内网客户端）。

    判据用 is_global 而不是 is_private —— 这是 2026-11-21 第一版踩的坑：
    线上解析出来是 100.125.9.88 / 100.125.9.99，
    这是华为云内网的服务地址段（100.64.0.0/10，运营商级 NAT 段）。
    Python 的 is_private 对它返回 False（它只认 10/172/192 那几段），
    于是被判成「公网，不用改」，修复静默失效，仍然 401。
    is_global 才是「这个地址能不能从公网直达」的正确判据：
        100.125.9.88   → is_private=False, is_global=False  ← 内网
        119.3.251.87   → is_private=False, is_global=True   ← 公网
    """
    try:
        return not ipaddress.ip_address(ip).is_global
    except ValueError:
        return True          # 解析不出地址就按「不可用」处理，去钉公网 IP


_HERE = os.path.dirname(os.path.abspath(__file__))
_ENV_CANDIDATES = (
    os.path.join(_HERE, ".env"),
    os.path.join(os.path.dirname(_HERE), "backend", ".env"),
)
_ENV_KEYS = ("SIS_AK", "SIS_SK", "SIS_PROJECT_ID", "SIS_REGION", "SIS_PUBLIC_IP")


def _ensure_env():
    """
    从 .env 里把 SIS_* 捞进 os.environ。

    为什么要自己读（而不是像别的模块那样等别人加载）：
        kv.py 的 _ENV_KEYS 只有 REDIS_*，db.py 的只有 RDS_*，
        两组白名单都不含 SIS_。不自己读的话，.env 里写四行等于白写，
        health 永远显示 backend=off，而控制台上服务明明开着 —— 极难排查。
        这个坑 2026-11-21 踩过一次，写在这里防止再犯。
    """
    if (os.environ.get("SIS_AK") or "").strip():
        return
    for path in _ENV_CANDIDATES:
        if not os.path.isfile(path):
            continue
        try:
            with io.open(path, "r", encoding="utf-8", errors="ignore") as handle:
                for line in handle:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    if key in _ENV_KEYS:
                        os.environ[key] = value.strip().strip('"').strip("'")
        except OSError:
            continue


def _env():
    _ensure_env()
    return dict(
        ak=os.environ.get("SIS_AK", "").strip(),
        sk=os.environ.get("SIS_SK", "").strip(),
        pid=os.environ.get("SIS_PROJECT_ID", "").strip(),
        region=os.environ.get("SIS_REGION", "cn-north-4").strip() or "cn-north-4",
    )


def available():
    """SDK 在 + 三个必填都配了，才算可用。"""
    if not _SDK:
        return False
    c = _env()
    return bool(c["ak"] and c["sk"] and c["pid"])


def status():
    """给 /healthz 看的：现场一眼知道 SIS 到底能不能用。

    net 字段是给 11-21 那个「ECS 内网调不通」准备的：
        unchecked          —— 还没发过请求（health 本身不联网，这是正常的）
        dns-public         —— 域名本来就解析到公网，直连即可
        dns-inner->x.x.x.x  —— 解析到内网，已改钉公网入口（说明修生效了）
        dns-fail: 原因      —— 域名都解析不出来，检查 VPC 的 DNS
    """
    c = _env()
    return {
        "backend": "sis" if available() else "off",
        "region": c["region"],
        "ak": "set" if c["ak"] else "",
        "project_id": "set" if c["pid"] else "",
        "sdk": "ok" if _SDK else _SDK_ERR,
        "net": _net["reason"] if _net["checked"] else "unchecked",
        "dns": _net["seen"],
    }


def _get_client():
    global _client
    if _client is not None:
        return _client
    c = _env()
    with _lock:
        if _client is not None:
            return _client
        # 必须在建连之前钉 DNS —— 一旦 requests 的连接池缓存了坏地址，
        # 后面再改 getaddrinfo 也没用。
        _pin_dns()
        cred = BasicCredentials(c["ak"], c["sk"], c["pid"])
        _client = (
            SisClient.new_builder()
            .with_credentials(cred)
            .with_region(SisRegion.value_of(c["region"]))
            .build()
        )
        return _client


def recognize(b64_audio, fmt="wav", dialect="mandarin"):
    """
    识别一段 base64 音频。

    返回 (文字, 错误)。任何一个失败都返回 (None, 原因)，不抛。
    调用方拿到文字就直接用；拿不到就把原因塞给老人看不懂也没关系，
    前端只显示「没听清，您再说一遍」。
    """
    if not available():
        return None, "SIS 未配置（缺 SIS_AK / SIS_SK / SIS_PROJECT_ID）"
    if not b64_audio:
        return None, "空音频"

    prop = PROP.get((dialect or "mandarin").strip().lower(), PROP["mandarin"])
    try:
        client = _get_client()
        # 注意：SDK 的构造参数叫 _property（property 是 Python 内置名，SDK 用下划线避开），
        # 但发出去的 JSON 字段名仍然是 property。这是华为云 Python SDK 的历史包袱。
        cfg = Config(audio_format=(fmt or "wav"), _property=prop, add_punc="yes")
        body = PostShortAudioReq(config=cfg, data=b64_audio)
        req = RecognizeShortAudioRequest(body=body)
        resp = client.recognize_short_audio(req)
        result = getattr(resp, "result", None)
        text = getattr(result, "text", "") if result is not None else ""
        if not text:
            return None, "识别结果为空（可能是静音，或采样率不是 16k）"
        return text, ""
    except Exception as e:  # noqa: BLE001
        if ClientRequestException is not None and isinstance(e, ClientRequestException):
            code = getattr(e, "status_code", 0)
            msg = getattr(e, "error_msg", "") or str(e)
            return None, "SIS %s %s" % (code, msg)
        return None, "%s: %s" % (type(e).__name__, e)


# ── 语音合成（2026-12-01 加，用户手机实测「念不出声」之后）───────────
# 起因：用户手机上的浏览器 `window.speechSynthesis` 是 undefined，
# 前端只能弹一句「这个浏览器不能朗读，您换手机自带的浏览器试试」——
# 可他已经用的就是手机浏览器，老人不会为了听一句话去挑浏览器。
#
# 做法：前端先试浏览器自带的合成；发现念不出来，就改成向服务器要一段 mp3。
# 这样「念得出」不再取决于装了什么浏览器。
#
# 采样率 16k —— 说话用不着 48k，1 Mbps 的出口带宽能省一半。
#
# 音色：**不显式指定，用服务端默认音色**。这个决定是实测逼出来的，别改回去。
# 2026-12-02 用户开通语音合成后仍一直返 400 "SIS 'property' is invalid"，
# 在服务器上把 TtsConfig 拆开看才发现：
#     to_dict() 吐出的 key 是 "_property"（不是 "property"），
#     而华为云服务端只认 "property" —— 收到的是个陌生字段，于是判定「音色无效」。
#     四个音色名（chinese_xiaoyan / chinese_xiaoyu / xiaoyan / xiaoyu）报的是
#     同一句错，正因为服务端压根没读到我们给的值。
#     同一段代码，**不传这个字段**（服务端用默认音色）→ 一次成功，出 3744 字节 mp3。
# 也就是说：这不是参数写错，是 SDK 的字段映射 bug。升级 SDK 也许能修，
# 但升级要动整个依赖树、风险比收益大。等真要指定音色时再回来看这里。
# VOICE 留着是备将来修好后直接用；当前 synth() 不读它。
VOICE = "xiaoyan"


def synth(text, voice=None, speed=0):
    """
    合成一段 mp3。返回 (音频 bytes, 错误)。

    和 recognize 一样：失败只返回原因、不抛异常。
    念不出声是体验问题，不能让整条对话链路跟着 500。

    `voice` 参数保留只为兼容调用方，**当前不生效**（一律用服务端默认音色，
    原因见上面 VOICE 那段注释）。
    """
    if not available():
        return None, "SIS 未配置（缺 SIS_AK / SIS_SK / SIS_PROJECT_ID）"
    if RunTtsRequest is None or TtsConfig is None:
        return None, "当前 SDK 版本没有语音合成（跑 pip install -U huaweicloudsdksis）"
    text = (text or "").strip()
    if not text:
        return None, "空文本"
    try:
        client = _get_client()
        # 不传 _property。原因见上面 VOICE 那段注释：
        # SDK 会把它序列化成 "_property"，服务端只认 "property"，
        # 一传就必然 400 "'property' is invalid"。
        cfg = TtsConfig(audio_format="mp3", sample_rate="16000", speed=int(speed or 0))
        body = PostCustomTTSReq(text=text, config=cfg)
        resp = client.run_tts(RunTtsRequest(body=body))
        result = getattr(resp, "result", None)
        data = getattr(result, "data", "") if result is not None else ""
        if not data:
            return None, "合成结果为空"
        return base64.b64decode(data), ""
    except Exception as e:  # noqa: BLE001
        if ClientRequestException is not None and isinstance(e, ClientRequestException):
            code = getattr(e, "status_code", 0)
            msg = getattr(e, "error_msg", "") or str(e)
            return None, "SIS %s %s" % (code, msg)
        return None, "%s: %s" % (type(e).__name__, e)
