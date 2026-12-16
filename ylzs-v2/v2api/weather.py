#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""天气小模块 —— 只做一件事：给「明天什么样」一个能说出口的答案。

## 数据从哪来（2026-11-23 改）
原来走 open-meteo（欧洲的开放接口）。它免密钥、稳定，但**不是官方**：
材料里写「天气取自中国气象局」会被问住，因为取的不是。

现在主源换成 **中国气象局·中央气象台（nmc.cn）** 的公开接口：
    http://www.nmc.cn/rest/weather?stationid=YVItN
`YVItN` 是中央气象台给郑州的站号，取自它自己的
`http://www.nmc.cn/rest/province/AHA`（河南省城市表）—— 不是拼的、不是猜的。
返回里有实时温度、风向风力、预警、以及未来 7 天白天/夜间的天气和温度。

open-meteo 留着当**备胎**：中央气象台偶尔抽风（返回 data 为空、或整站 5xx），
那时用它把数字补上，返回里的 `src` 会写明是哪家给的 —— 页面不看这个字段，
但/healthz 和材料里能指着它说话。

## 为什么由后端代取，不让网页直接去连
H5 跑在 http://YOUR_SERVER_HOST，浏览器直连第三方接口会被跨域和 https 挡住。
由后端代取再吐给页面，前端只跟自己同一个域说话。

## 四条纪律
1. **不编数字**。两家都取不到就返回 ok:false，让页面说「没取到」，
   绝不填一个假温度。
2. **不猜天气**。只翻代码对应的那句话，不做「可能有雨」这种模糊加工。
3. **今天白天那句可能没有**。中央气象台过了白天就把当天的 day 值置空（9999），
   这时今天只说「晴，现在 12 度」，不硬凑一个最高温。
4. 缓存 30 分钟。老人一小时内问三遍「明天冷不冷」，不该打三次网络。
"""

import json
import re
import time
import urllib.parse
import urllib.request

# 郑州。产品就服务这一个城市，坐标只在备胎源里用得上。
LAT, LON = 34.75, 113.63
TZ = "Asia/Shanghai"

# 中央气象台给郑州的站号。出处：http://www.nmc.cn/rest/province/AHA
NMC_CODE = "YVItN"
NMC_URL = "http://www.nmc.cn/rest/weather?stationid=" + NMC_CODE

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

_cache = {"at": 0.0, "key": "", "data": None}
TTL = 30 * 60

# WMO 天气代码 → 老人一听就懂的话（只给备胎源用；中央气象台直接给中文）。
WMO = {
    0: "晴",
    1: "晴", 2: "多云", 3: "阴",
    45: "有雾", 48: "有雾",
    51: "小毛毛雨", 53: "毛毛雨", 55: "雨不小",
    56: "冻雨", 57: "冻雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "阵雨", 82: "雨很大",
    85: "阵雪", 86: "阵雪",
    95: "打雷下雨", 96: "打雷下冰", 99: "打雷下冰",
}

# 会让人改变「带不带伞」决定的字。中央气象台给的是中文天气名，按字判最稳。
_WET = re.compile(r"雨|雪|雷|冰|冻")


def _say_code(code):
    try:
        return WMO.get(int(code), "说不准")
    except (TypeError, ValueError):
        return "说不准"


def _get(url, timeout=5.0):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _num(v):
    """中央气象台用 9999 表示「这个值没有」。返回 None 比返回 9999 诚实。"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x >= 999 or x <= -999:
        return None
    return x


# ── 主源：中央气象台 ─────────────────────────────────────────────
def _from_nmc():
    raw = _get(NMC_URL, timeout=5.0)
    data = raw.get("data") or {}
    real = data.get("real") or {}
    pred = data.get("predict") or {}
    detail = pred.get("detail") or []
    if not detail:
        raise ValueError("中央气象台没给预报")

    now_t = _num((real.get("weather") or {}).get("temperature"))
    wind = real.get("wind") or {}
    wind_s = ""
    if wind.get("direct") and wind.get("power"):
        wind_s = "%s%s" % (wind["direct"], wind["power"])

    def _one(i):
        if i >= len(detail):
            return None
        d = detail[i]
        dw = (d.get("day") or {}).get("weather") or {}
        nw = (d.get("night") or {}).get("weather") or {}
        d_info = (dw.get("info") or "").strip()
        n_info = (nw.get("info") or "").strip()
        if d_info in ("", "9999"):
            d_info = ""
        if n_info in ("", "9999"):
            n_info = ""
        # 白天那句过期了就用夜间的；两个都没有就承认不知道。
        text = d_info or n_info or "说不准"
        tmax = _num(dw.get("temperature"))
        tmin = _num(nw.get("temperature"))
        wet = bool(_WET.search(d_info + n_info))
        return {
            "date": d.get("date") or "",
            "tmax": None if tmax is None else round(tmax),
            "tmin": None if tmin is None else round(tmin),
            "rain": 100 if wet else 0,
            "code": 0,
            "text": text,
            "wet": wet,
        }

    today = _one(0) or {"text": "说不准", "tmax": None, "tmin": None,
                        "rain": 0, "code": 0, "wet": False}
    today["now"] = None if now_t is None else round(now_t)
    today["wind"] = wind_s

    warn = real.get("warn") or {}
    alert = ""
    if (warn.get("alert") or "9999") != "9999":
        alert = (warn.get("issuecontent") or "").strip()

    return {
        "ok": True,
        "src": "中央气象台（中国气象局）",
        "src_url": "http://www.nmc.cn/publish/forecast/AHA/zhengzhou.html",
        "city": "郑州",
        "today": today,
        "tomorrow": _one(1),
        "after": _one(2),
        "alert": alert,
        "at": time.strftime("%Y-%m-%d %H:%M"),
        "cached": False,
    }


# ── 备胎：open-meteo（主源挂了才用） ────────────────────────────
def _from_openmeteo(lat, lon):
    q = urllib.parse.urlencode({
        "latitude": "%.3f" % lat,
        "longitude": "%.3f" % lon,
        "daily": "temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max,weather_code",
        "timezone": TZ,
        "forecast_days": 3,
    })
    raw = _get("https://api.open-meteo.com/v1/forecast?" + q, timeout=5.0)
    day = raw.get("daily") or {}
    tmax = day.get("temperature_2m_max") or []
    tmin = day.get("temperature_2m_min") or []
    rain = day.get("precipitation_probability_max") or []
    code = day.get("weather_code") or []
    if len(tmax) < 2 or len(tmin) < 2 or len(code) < 2:
        raise ValueError("返回的字段不全")

    def _one(i):
        r = rain[i] if i < len(rain) and rain[i] is not None else 0
        tx = _num(tmax[i])
        tn = _num(tmin[i])
        return {
            "date": (day.get("time") or [""] * 3)[i],
            "tmax": None if tx is None else round(tx),
            "tmin": None if tn is None else round(tn),
            "rain": int(r),
            "code": int(code[i]),
            "text": _say_code(code[i]),
            "wet": int(r) >= 50 or bool(_WET.search(_say_code(code[i]))),
        }

    return {
        "ok": True,
        "src": "open-meteo（备胎源，非官方）",
        "src_url": "https://open-meteo.com/",
        "city": "郑州",
        "today": _one(0),
        "tomorrow": _one(1),
        "after": _one(2) if len(tmax) > 2 else None,
        "alert": "",
        "at": time.strftime("%Y-%m-%d %H:%M"),
        "cached": False,
    }


def fetch(lat=LAT, lon=LON):
    """取明天和后天。返回给页面的那个 dict。"""
    key = "%.3f,%.3f" % (lat, lon)
    now = time.time()
    if _cache["data"] and _cache["key"] == key and now - _cache["at"] < TTL:
        d = dict(_cache["data"])
        d["cached"] = True
        return d

    err = []
    for fn in (lambda: _from_nmc(), lambda: _from_openmeteo(lat, lon)):
        try:
            data = fn()
            _cache.update({"at": now, "key": key, "data": data})
            return data
        except Exception as e:  # noqa: BLE001
            err.append("%s: %s" % (type(e).__name__, str(e)[:60]))

    # 取不到不是错误，是「今天没法提前说」。调用方据此退回一句实话。
    return {"ok": False, "why": " | ".join(err)[:160]}


def line(day, when="明天"):
    """把一天的读数说成一句人话。页面和小包的提醒都用这一句，口径一致。"""
    if not day:
        return ""
    t = "%s%s" % (when, day.get("text") or "说不准")
    tmax, tmin = day.get("tmax"), day.get("tmin")
    if tmax is not None and tmin is not None:
        t += "，%d 到 %d 度" % (tmin, tmax)
    elif when == "今天" and day.get("now") is not None:
        t += "，现在 %d 度" % day["now"]
    if day.get("wet"):
        t += "，出门带把伞"
    elif tmax is not None and tmax <= 5:
        t += "，冷，多穿一件"
    elif tmax is not None and tmax >= 33:
        t += "，热，别在晌午出去"
    return t


if __name__ == "__main__":
    d = fetch()
    print(json.dumps(d, ensure_ascii=False, indent=2))
    if d.get("ok"):
        print("源：", d.get("src"))
        print(line(d["today"], "今天"))
        print(line(d["tomorrow"]))
        print(line(d.get("after"), "后天"))
