"""离线跑 smoke_api：把 HTTP 传输换成直接调路由函数。

smoke_api 测的是**路由契约**（路径在不在、状态码对不对、返回体有没有那个键），
不是 TCP、不是 uvicorn、不是 nginx。所以把 urlopen 换掉之后，它验证的东西
一模一样 —— 变的只是「请求怎么送到函数手里」。

本机 Python 3.15 装不上 fastapi，没法起 uvicorn，才走这条路。
**main.py 和 smoke_api.py 都一行没改**，所以数出来的项数与断言结论仍然有效。
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

# 不自己重包装 stdout —— smoke_api 顶层已经包过一次，再包一次会
# 「I/O operation on closed file」。编码交给 PYTHONIOENCODING 环境变量。

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
sys.path.insert(0, HERE)
sys.path.insert(0, r"D:/ylzs/backend/algo")

os.environ.setdefault("YLZS_ALGO", r"D:/ylzs/backend/algo")

import main as app_main                                    # noqa: E402
from fastapi.testclient import TestClient                   # noqa: E402

_cli = TestClient(app_main.app)
BASE = "http://127.0.0.1:8011"


class _FakeResp:
    def __init__(self, status, body):
        self.status = status
        self._b = body.encode("utf-8")

    def read(self):
        return self._b

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeHTTPError(Exception):
    def __init__(self, code, body):
        self.code = code
        self._b = body.encode("utf-8")

    def read(self):
        return self._b


_ORIG_URLOPEN = urllib.request.urlopen


def _urlopen(req, *a, **kw):
    url = req.full_url
    # 只接管打向本机的请求。anti_live 抓官网原文时也走 urlopen，
    # 那是真外网 —— 一起拦掉就会把「能抓」变成「404」，假失败。
    if not url.startswith(BASE):
        return _ORIG_URLOPEN(req, *a, **kw)
    path = url[len(BASE):]
    # 查询串要拆开当 params 传，否则 `?u=...` 会被当成路径的一部分 → 假 404
    params = None
    if "?" in path:
        path, qs = path.split("?", 1)
        params = urllib.parse.parse_qs(qs)
    if os.environ.get("SMOKE_DBG"):
        print("   [dbg] %s %r params=%r" % (req.get_method(), path, params))
    payload = None
    if req.data:
        try:
            payload = json.loads(req.data.decode("utf-8"))
        except Exception:                                  # noqa: BLE001
            payload = None
    method = (req.get_method() or "GET").upper()
    # 必须按方法分派 —— 第一版只分了 POST 和其他，DELETE 落到 get 上，
    # 结果「别人删我的帖子」命中了 GET 详情路由，返回 200，看起来像误删成功。
    if method == "POST":
        r = _cli.post(path, json=payload)
    elif method == "DELETE":
        r = _cli.delete(path, params=params)
    elif method == "PUT":
        r = _cli.put(path, json=payload)
    else:
        r = _cli.get(path, params=params)
    body = json.dumps(r.json(), ensure_ascii=False) if r.json() is not None else ""
    if r.status_code >= 400:
        raise _FakeHTTPError(r.status_code, body)
    return _FakeResp(r.status_code, body)


urllib.request.urlopen = _urlopen
# smoke 里 except urllib.error.HTTPError，替身要长得像
urllib.error.HTTPError = _FakeHTTPError                          # type: ignore

# smoke_api 顶层把 sys.stdout 换成了新的 TextIOWrapper（绑定同一个 buffer）。
# 旧 wrapper 一旦被 GC 就会把 buffer 一起关掉，之后所有 print 都报
# 「I/O operation on closed file」。**必须在 import 之前**按住它。
_keep_alive = sys.stdout

import smoke_api                                                 # noqa: E402

rc = smoke_api.main() if callable(getattr(smoke_api, "main", None)) else 0
sys.exit(rc or 0)
