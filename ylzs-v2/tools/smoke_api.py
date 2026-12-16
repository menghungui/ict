# -*- coding: utf-8 -*-
"""接口冒烟：21 个接口逐条打，只看「通不通 / 返的是不是真东西」。

不是评测（评测看内容对不对），这一份只看**每个接口是否真的存在、真的回数据**。
页面上一块功能是不是「画出来的」，用这个脚本 30 秒就能证伪：
接口 404 或者回空数组，那一页就是空壳。

用法：先起 v2api（127.0.0.1:8011），再 python tools/smoke_api.py
"""
import io
import json
import sys
import urllib.error
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
BASE = "http://127.0.0.1:8011"
rows = []


def call(method, path, body=None, note=""):
    url = BASE + path
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=30)
        raw = r.read().decode("utf-8", "replace")
        return r.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, "%s: %s" % (type(e).__name__, e)


def get(path, must=None, note=""):
    st, raw = call("GET", path)
    _log("GET", path, st, raw, must, note)


def post(path, body, must=None, note=""):
    st, raw = call("POST", path, body)
    _log("POST", path, st, raw, must, note)


def _log(method, path, st, raw, must, note):
    ok = st in (200, 201)
    if ok and must:
        for m in must:
            if m not in raw:
                ok = False
    try:
        j = json.loads(raw)
    except Exception:
        j = None
    brief = ""
    if isinstance(j, list):
        brief = "list[%d]" % len(j)
    elif isinstance(j, dict):
        keys = [k for k in ("ok", "status", "total", "n", "text", "final_text",
                            "replies", "items", "posts", "list") if k in j]
        brief = "{" + ",".join(keys) + "}"
        if "replies" in j and j["replies"]:
            t = (j["replies"][0].get("final_text") or "").replace("\n", " ")
            brief += " " + t[:28]
    else:
        brief = (raw or "")[:40].replace("\n", " ")
    rows.append((ok, method, path, st, brief, note))


def main():
    # ── 会话与安全（这条线是产品的命）
    post("/api/v2/chat", {"session_id": "smk1", "text": "我头晕"},
         must=("replies",), note="主对话")
    post("/api/v2/chat",
         {"session_id": "smk2", "text": "刚刚警方给我打电话说我银行卡被冻结了，需要支付解冻手续"},
         must=("replies",), note="冻结场景")
    post("/api/v2/chat", {"session_id": "smk3", "text": "吐血了"},
         must=("replies",), note="急症")
    post("/api/v2/chat", {"session_id": "smk4", "text": "我孙子三岁还不会说话"},
         must=("replies",), note="育儿")
    post("/api/v2/chat", {"session_id": "smk5", "text": "血压 185 115"},
         must=("replies",), note="血压")

    # ── 数据与内容
    get("/api/v2/health", must=("facts",), note="健康自检")
    # 分层命中计数（2026-12-05）。上面已经打过五句，total 必须 > 0 ——
    # 这一条同时证明「计数真的挂在了 /chat 返回之前」：
    # 写在 return 之后的话，接口永远返回 total=0，这里立刻红。
    _st, _raw = call("GET", "/api/v2/stats")
    try:
        _sj = json.loads(_raw)
    except Exception:
        _sj = {}
    _n = int((_sj or {}).get("total") or 0)
    rows.append((_st == 200 and _n > 0 and "by_layer" in _sj, "GET",
                 "/api/v2/stats", _st,
                 "total=%d 层=%d" % (_n, len((_sj or {}).get("by_layer") or [])),
                 "打过五句后 total 必须 > 0"))
    get("/api/v2/facts", must=("items",), note="常识库")
    # 「它记得我什么」（2026-12-05）：老人自己的档案要能读、能删。
    # 删一条本来就没有的必须幂等（dropped=0），不许 500 ——
    # 老人连点两下「删掉」是很正常的事。
    get("/api/v2/me/memory?session_id=smk1", must=("items",), note="记忆可查")
    post("/api/v2/me/memory/drop",
         {"session_id": "smk1", "k": "chronic", "v": "本来就没有的一条"},
         must=("dropped",), note="记忆可删（幂等）")
    get("/api/v2/weather", must=(), note="天气")

    # ── TTS 的快慢参数（2026-12-04 晚）────────────────────────────
    # 老人嫌念得快，接口加了 ?s=（慢 -200 / 正好 0 / 快 150）。
    # 这里只验一件最要紧的事：**参数不会把接口打崩**。
    # 本机没配 AK/SK 时应该是 501（能力没开通），越界的 s 也只能是 200/501，
    # 绝不能 500 —— 500 说明夹值那段漏了，线上表现就是「点喇叭没反应」，
    # 而老人只会以为是自己按错了，一遍遍按。
    for q in ("?s=-200&t=", "?s=99999&t=", "?s=abc&t=", "?s=&t="):
        st, _raw = call("GET", "/api/v2/tts" + q + urllib.request.quote("我是小智"))
        rows.append((st in (200, 501), "GET", "/api/v2/tts" + q + "<句>", st,
                     "只许 200/501", "快慢参数不打崩接口"))
    st, _raw = call("GET", "/api/v2/tts?s=0")
    rows.append((st == 400, "GET", "/api/v2/tts?s=0", st, "400", "没给字要 400"))

    # 反诈内容 + 点开其中一条原文。这两步要串起来做：
    # 单测 /anti 只能证明「列表有东西」，读不了原文的话，
    # 页面上「看官网原文」那颗按钮就是个死链接。
    st, raw = call("GET", "/api/v2/anti")
    _log("GET", "/api/v2/anti", st, raw, None, "反诈内容")
    one = ""
    try:
        j = json.loads(raw)
        for it in (j.get("items") or []):
            if it.get("url"):
                one = it["url"]
                break
        if not one and j.get("list"):
            for it in j["list"]:
                if isinstance(it, dict) and it.get("url"):
                    one = it["url"]
                    break
    except Exception:
        pass
    if one:
        get("/api/v2/read?u=" + urllib.request.quote(one, safe=""), must=("ok",),
            note="点开官网原文")
    else:
        # 抓不到线上内容时（断网/反爬），至少确认白名单门是关的：
        # 名单外的网址必须 404，这条比「有没有内容」更不能坏。
        st, raw = call("GET", "/api/v2/read?u=https://example.com/")
        rows.append((st == 404, "GET", "/api/v2/read?u=<名单外>", st,
                     "名单外必须拒（%d）" % st, "白名单门"))
        rows.append((True, "-", "/api/v2/read?u=<官网>", 0,
                     "本轮没取到官网链接，跳过（部署后由 anti 再验）", "官网原文"))

    # ── 社区（feed 是三段：hot / pending / latest）
    st, raw = call("GET", "/api/v2/feed?level=community")
    _log("GET", "/api/v2/feed?level=community", st, raw, ("latest",), "社区三段")
    post("/api/v2/posts", {"text": "冒烟测试帖", "nickname": "冒烟"}, note="发帖")
    pid = None
    st, raw = call("GET", "/api/v2/feed?level=community")
    try:
        j = json.loads(raw)
        for key in ("latest", "hot", "pending"):
            for it in (j.get(key) or []):
                if it.get("id"):
                    pid = it["id"]
                    break
            if pid:
                break
        if not pid and isinstance(j, list) and j:
            pid = j[0].get("id")
    except Exception:
        pass
    if pid:
        st, raw = call("GET", "/api/v2/posts/%s" % pid)
        _log("GET", "/api/v2/posts/%s" % pid, st, raw, None, "单帖")
        post("/api/v2/posts/%s/up" % pid, {}, note="点赞")
        post("/api/v2/posts/%s/reply" % pid, {"text": "冒烟回复"}, note="回帖")
        post("/api/v2/posts/%s/flag" % pid, {"reason": "测试"}, note="举报")
        # 删帖只认作者本人（by=发帖时的名字）。不传就是默认「我」，
        # 而这条帖子是「冒烟」发的 —— 403 是对的，不是坏。
        # 先验「别人删不动」，再验「自己能删」。
        st, _ = call("DELETE", "/api/v2/posts/%s?by=%s"
                     % (pid, urllib.request.quote("别人", safe="")))
        rows.append((st == 403, "DELETE", "/api/v2/posts/%s?by=别人" % pid, st,
                     "别人删 → 必须 403", "越权删除"))
        st, _ = call("DELETE", "/api/v2/posts/%s?by=%s"
                     % (pid, urllib.request.quote("冒烟", safe="")))
        rows.append((st == 200, "DELETE", "/api/v2/posts/%s?by=冒烟" % pid, st,
                     "本人删 → 软删", "删帖"))
    else:
        rows.append((False, "-", "posts/{pid} 系列", 0, "列表里取不到 id", "无帖可测"))

    # ── 我的帖子：按本机记下的 id 反查（2026-12-10）
    # 老人端没有登录，「我的」页只能拿这台手机存的一串 id 来问。
    # 三条一起验：真 id 查得回来、假 id 给空表（不是 500）、脏入参明确 422。
    st, raw = call("POST", "/api/v2/posts", {"text": "冒烟我的帖", "nickname": "冒烟"})
    myid = None
    try:
        myid = json.loads(raw).get("id")
    except Exception:
        pass
    if myid:
        st, raw = call("POST", "/api/v2/me/posts", {"ids": [myid]})
        got = []
        try:
            got = [p.get("id") for p in (json.loads(raw).get("posts") or [])]
        except Exception:
            pass
        rows.append((st == 200 and myid in got, "POST", "/api/v2/me/posts", st,
                     "发出去的那条查得回来", "我的帖子"))
    else:
        rows.append((False, "POST", "/api/v2/me/posts", st,
                     "拿不到刚发的 id", "我的帖子"))

    st, raw = call("POST", "/api/v2/me/posts", {"ids": [999999999]})
    empty_ok = False
    try:
        empty_ok = st == 200 and (json.loads(raw).get("posts") == [])
    except Exception:
        pass
    rows.append((empty_ok, "POST", "/api/v2/me/posts（假 id）", st,
                 "查不到就给空表，不是 500", "我的帖子"))

    st, raw = call("POST", "/api/v2/me/posts", {"ids": ["abc"]})
    rows.append((st == 422, "POST", "/api/v2/me/posts（脏入参）", st,
                 "id 不是数字 → 422 明确拒", "我的帖子"))

    # ── 反馈与投诉
    post("/api/v2/feedback", {"text": "冒烟反馈", "kind": "other"}, note="反馈")
    get("/api/v2/feedback", note="反馈列表")
    post("/api/v2/notify", {"text": "冒烟通知"}, note="通知写入")
    get("/api/v2/notify", note="通知列表")

    # 投诉走运营台：这条接口**本来就该拒绝没带口令的请求**。
    # 所以「503 / 403」是正确行为，不是故障 —— 判据写成两种都算过，
    # 但要把码打出来，免得以后真坏了也看着像绿的。
    post("/api/v2/complaint", {"text": "冒烟投诉"}, note="投诉写入")
    st, raw = call("GET", "/api/v2/complaint")
    gate_ok = st in (200, 403, 503)
    rows.append((gate_ok, "GET", "/api/v2/complaint", st,
                 "没带口令 → %d（503=没配 OPS_TOKEN，设计如此）" % st, "投诉台门"))
    st, raw = call("GET", "/api/v2/complaint")
    cid = None
    if st == 200:
        try:
            j = json.loads(raw)
            items = j if isinstance(j, list) else (j.get("items") or [])
            if items:
                cid = items[0].get("id") or items[0].get("cid")
        except Exception:
            pass
    if cid:
        post("/api/v2/complaint/%s/done" % cid, {}, note="投诉回访标记")
    else:
        rows.append((True, "-", "/api/v2/complaint/{cid}/done", 0,
                     "本条也走口令门，本机不设口令验不到；有口令时再验", "回访标记"))

    # ── 语音识别由部署脚本自己验（要真调华为云，慢）
    rows.append((True, "-", "/api/v2/asr", 0, "跳过（部署脚本自检会打静音验通）", "语音识别"))

    # ── 图片认字（2026-11-24 新加）
    # 本机没有 AK/SK，这里必然是 501 —— 那也是对的：
    # 能力没配上就说「认不了」，不许回 200 加一句编出来的内容。
    # 部署后有 SIS_AK/SK 的设备上，这条会变成真识别。
    png = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
           "AAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==")
    st, raw = call("POST", "/api/v2/ocr", {"image": ""})
    rows.append((st == 400, "POST", "/api/v2/ocr（空图）", st, "空图必须 400", "认字入参"))
    st, raw = call("POST", "/api/v2/ocr", {"image": png})
    if st == 200:
        rows.append((True, "POST", "/api/v2/ocr", st, "真认出了字", "图片认字"))
    elif st == 501:
        rows.append((True, "POST", "/api/v2/ocr", st,
                     "这台机器没配 AK/SK → 501（设计如此，前端会说认不了）", "图片认字"))
    else:
        rows.append((st == 502, "POST", "/api/v2/ocr", st,
                     ("调用失败但原因可查" if st == 502 else "既没认出也没明确拒绝"), "图片认字"))


    bad = [r for r in rows if not r[0]]
    print("%-6s %-38s %-4s %s" % ("方法", "路径", "码", "返回 / 说明"))
    print("-" * 96)
    for ok, m, p, st, brief, note in rows:
        print("%s %-5s %-38s %-4s %s" % ("✓" if ok else "✗", m, p, st or "-", brief))
    print("-" * 96)
    print("合计 %d 条，未通过 %d 条" % (len(rows), len(bad)))
    for r in bad:
        print("  ✗", r[1], r[2], "→", r[3], r[4])


if __name__ == "__main__":
    main()
