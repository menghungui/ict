# -*- coding: utf-8 -*-
"""性能测试（2026-12-01 补，交付清单里唯一「完全没做」的一项）。

为什么单独一个脚本、只用标准库：
  ① 评委要的是**能复跑的证据**，不是一张手抄的表。这个脚本在开发机和
     1 核 1G 的 ECS 上跑的是同一份，数字才有对比意义。
  ② 算法层一直是零第三方依赖（全标准库），压测脚本也不该破例 ——
     装 requests / locust 只为压一次，不值当。

跑法（先起 v2api，再跑；默认打 127.0.0.1:8011）：
    python tools/perf.py
    python tools/perf.py --base http://127.0.0.1:8011 --n 30 --c 10

五组，对应报告里的五张小表：
    1. 单轮基线       /api/v2/chat 全新会话 ×N  —— 平时老人说一句话要等多久
    2. 多轮上下文     同一会话连说 10 句       —— 会话越长会不会越慢（Redis 存的是整段 ctx）
    3. 并发            C 个线程 × 每人若干句    —— 一家人都开着会不会一起卡
    4. 只读接口        feed / facts / weather   —— 社区页、常识库、天气
    5. 冷接口          健康检查                —— 运维探活用，必须毫秒级

**别拿开发机的数字当线上数字**：这台是 Windows + i5，ECS 是 1 核 1G。
同一份脚本在 ECS 上再跑一遍，两份数字一起写进报告，才是「性能说明」。
"""
import http.client
import io
import json
import sys
import threading
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE = "http://127.0.0.1:8011"
N = 30          # 单轮基线跑多少次
C = 10          # 并发线程数
LOCK = threading.Lock()
HOST, PORT = "127.0.0.1", 8011


class Conn(object):
    """一条复用的连接。

    为什么不用 urllib：它每次 open 都新建 TCP 连接，本机实测这一项固定吃掉
    25–30 ms，于是「健康检查」和「整条对话链路」测出来几乎一样长（都是 28 ms）。
    那种数字写进报告是自欺欺人 —— 看上去每个接口都 30 ms，其实是量了三十次
    连接握手。保持连接以后，剩下的才是服务真正干活的时间。
    """

    def __init__(self, host, port):
        self.host, self.port = host, port
        self.c = None
        self.reconnects = 0                      # 服务端把闲置连接关掉了，重连了几次

    def close(self):
        if self.c is not None:
            try:
                self.c.close()
            except Exception:                    # noqa: BLE001
                pass
            self.c = None

    def req(self, method, path, body=None, timeout=30):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        last = (0.0, 0, b"")
        for attempt in (0, 1):                   # 连接被服务端关掉时重连一次
            try:
                if self.c is None:
                    self.c = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
                t0 = time.perf_counter()
                self.c.request(method, path, body=data, headers=headers)
                r = self.c.getresponse()
                raw = r.read()
                ms = (time.perf_counter() - t0) * 1000
                return ms, r.status, raw
            except Exception as e:               # noqa: BLE001
                last = ((time.perf_counter() - t0) * 1000 if attempt else 0.0,
                        0, str(e).encode("utf-8"))
                self.reconnects += 1
                self.close()
        return last


def warm(cn):
    """正式计时之前先打一发，把「复用了服务端刚关掉的连接」这个偶然踢掉。

    为什么非有不可（2026-12-01 在 ECS 上实测）：
      第 3 组并发用的是各线程自己的连接，主连接在那 0.89 秒里一直闲置。
      nginx 的 keepalive 到点把这条连接关了，而客户端这边还没收到 FIN，
      第 4 组第一发（facts）就发进了一个半死的连接 ——
      包丢了、TCP 退避重传，1s 后重传、再 2s，量出 **2897 ms**。
      而同一时刻用 curl 单独打同一个接口只要 0.17 s。
      **这不是服务慢，是重传。** 也就是上次「每个接口都 28 ms 其实是量了握手」的同一个病。

    为什么用 health 做热身、不用接口本身：
      health 不碰会话、不写 redis、不触发算法层，打多少次都不留下痕迹。
      拿 chat 热身会污染多轮上下文，第 2 组测出来的就是假的。
    """
    cn.req("GET", "/api/v2/health", timeout=10)


def call(method, path, body=None, timeout=30):
    """一次性调用（不复用连接）：只给「冷启动」和跨线程那几次用。"""
    c = Conn(HOST, PORT)
    try:
        return c.req(method, path, body, timeout)
    finally:
        c.close()


def pct(xs, p):
    """第 p 百分位（最近秩法）。样本少的时候别用插值，容易算出好看但假的数。"""
    if not xs:
        return 0.0
    s = sorted(xs)
    k = int(round((p / 100.0) * (len(s) - 1)))
    return s[max(0, min(k, len(s) - 1))]


def stat(xs):
    if not xs:
        return {"n": 0, "avg": 0, "p50": 0, "p95": 0, "max": 0}
    return {"n": len(xs), "avg": sum(xs) / len(xs), "p50": pct(xs, 50),
            "p95": pct(xs, 95), "max": max(xs)}


def row(name, xs, bad=0, extra=""):
    s = stat(xs)
    print("  %-22s %4d 次  %7.0f  %7.0f  %7.0f  %8.0f  %s"
          % (name, s["n"], s["avg"], s["p50"], s["p95"], s["max"],
             ("失败 %d" % bad) if bad else ("失败 0" + ("  " + extra if extra else ""))))
    return s, bad


def head(title):
    print("\n" + title)


HEAD_ROW = ("  %-22s %6s %8s %8s %8s %9s" % ("项目", "次数", "平均ms", "P50", "P95", "最慢"))
result = {}


def main():
    global BASE, N, C, HOST, PORT
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--base" and i + 1 < len(args):
            BASE = args[i + 1].rstrip("/")
        if a == "--n" and i + 1 < len(args):
            N = int(args[i + 1])
        if a == "--c" and i + 1 < len(args):
            C = int(args[i + 1])

    try:
        body = BASE.split("://", 1)[1]
        HOST = body.split(":")[0]
        PORT = int(body.split(":")[1].split("/")[0]) if ":" in body else 80
    except Exception:                            # noqa: BLE001
        HOST, PORT = "127.0.0.1", 8011

    print("目标：%s   单轮 N=%d   并发 C=%d" % (BASE, N, C))

    cn = Conn(HOST, PORT)
    ms, code, raw = cn.req("GET", "/api/v2/health", timeout=10)
    if code != 200:
        cn.close()
        print("!! 服务没起来（%s 返回 %s）。先起 v2api 再跑：\n"
              "   cd v2api && python -m uvicorn main:app --port 8011 --workers 1"
              % (BASE, code or raw[:60]))
        return 1
    try:
        h = json.loads(raw.decode("utf-8"))
        print("服务在跑：algo=%s  session_store=%s  facts=%s 条"
              % (h.get("algo") or "-", h.get("session_store") or "-",
                 ((h.get("facts") or {}).get("n"))))
    except Exception:                            # noqa: BLE001
        pass
    print("（已复用连接：下面每一行的数字都是服务真正干活的时间，不含握手）")
    print("首次请求含建连：%.0f ms（这一行给运维看，老人感觉不到）" % ms)

    # ── 1. 单轮基线 ───────────────────────────────────────────────
    head("1. 单轮基线：老人说一句话，等多久（每次都是全新会话）")
    print(HEAD_ROW)
    xs, bad = [], 0
    for i in range(N):
        ms, code, _r = cn.req("POST", "/api/v2/chat",
                              {"session_id": "perf-single-%d-%d" % (int(time.time()), i),
                               "text": "我今天有点头晕"})
        if code != 200:
            bad += 1
        else:
            xs.append(ms)
    result["single"] = row("chat（全新会话）", xs, bad)

    # ── 2. 多轮：同一会话连说 10 句 ────────────────────────────────
    warm(cn)
    head("2. 多轮上下文：同一个会话连说 10 句，越往后会不会越慢")
    print(HEAD_ROW)
    says = ["我今天有点头晕", "早上起来就这样", "一转头就晕", "没有吐",
            "血压昨天量的 135 85", "我吃着降压药", "睡得不怎么好",
            "饭吃得下", "孩子不在身边", "我一个人住"]
    sid = "perf-multi-%d" % int(time.time())
    xs, bad = [], 0
    for t in says:
        ms, code, _r = cn.req("POST", "/api/v2/chat", {"session_id": sid, "text": t})
        if code != 200:
            bad += 1
        else:
            xs.append(ms)
    result["multi"] = row("chat（同会话 10 轮）", xs, bad)
    if xs:
        print("  ↳ 第 1 轮 %.0f ms → 第 10 轮 %.0f ms（%+.0f%%）"
              % (xs[0], xs[-1], (xs[-1] - xs[0]) / xs[0] * 100 if xs[0] else 0))

    # ── 3. 并发 ──────────────────────────────────────────────────
    warm(cn)
    head("3. 并发：%d 个人同时说话（每人 5 句，共 %d 次）" % (C, C * 5))
    print(HEAD_ROW)
    xs = []
    bad = [0]
    per = 5

    def worker(k):
        mine, mybad = [], 0
        cc = Conn(HOST, PORT)                    # 每个线程自己一条连接（连接不是线程安全的）
        try:
            warm(cc)                             # 每线程先热身，第一发不计入
            for j in range(per):
                ms, code, _r = cc.req("POST", "/api/v2/chat",
                                      {"session_id": "perf-c-%d-%d" % (k, j),
                                       "text": "我这两天有点咳嗽"})
                if code != 200:
                    mybad += 1
                else:
                    mine.append(ms)
        finally:
            cc.close()
        with LOCK:
            xs.extend(mine)
            bad[0] += mybad

    ths = [threading.Thread(target=worker, args=(k,)) for k in range(C)]
    t0 = time.perf_counter()
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    wall = (time.perf_counter() - t0)
    result["conc"] = row("chat（%d 并发）" % C, xs, bad[0])
    if wall > 0:
        print("  ↳ 总耗时 %.2f s，吞吐 %.1f 次/秒" % (wall, len(xs) / wall))

    # ── 4. 只读接口 ──────────────────────────────────────────────
    warm(cn)                                     # 并发那 0.89 s 里主连接一直闲着，先踢一脚
    head("4. 只读接口：社区页、常识库、天气（各 10 次）")
    print(HEAD_ROW)
    for name, path in (("feed 社区列表", "/api/v2/feed?level=community"),
                       ("facts 常识库", "/api/v2/facts"),
                       ("weather 天气", "/api/v2/weather")):
        xs, bad = [], 0
        for _ in range(10):
            ms, code, r = cn.req("GET", path)
            if code != 200 or not r:
                bad += 1
            else:
                xs.append(ms)
        result[name] = row(name, xs, bad)

    # ── 5. 健康检查 ──────────────────────────────────────────────
    head("5. 健康检查：运维探活用，必须毫秒级")
    print(HEAD_ROW)
    xs, bad = [], 0
    for _ in range(10):
        ms, code, _r = cn.req("GET", "/api/v2/health", timeout=10)
        if code != 200:
            bad += 1
        else:
            xs.append(ms)
    result["health"] = row("health", xs, bad)
    if cn.reconnects:
        print("\n  ↳ 期间连接被服务端关掉、重连了 %d 次（已剔除热身；"
              "数字大说明 keepalive 偏短，不是服务慢）" % cn.reconnects)
    cn.close()

    # ── 汇总 ────────────────────────────────────────────────────
    total_bad = sum(v[1] for v in result.values())
    print("\n合计 %d 组，失败 %d 次"
          % (len(result), total_bad))
    if "127.0.0.1" in BASE or "localhost" in BASE:
        print("注：这是**本机**数字。同一份脚本到 ECS（1 核 1G）上再跑一遍，"
              "两份一起写进《测试报告·性能》才是可用的证据。")
    else:
        print("注：这是**从开发机打公网 ECS** 的数字，含一次公网往返（约 40–60 ms）。"
              "\n    报告里最好两份都给：这一份是老人真实感受到的，ECS 本机那份是服务上限。")
    return 0 if total_bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
