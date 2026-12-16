"""fastapi 的最小替身（仅用于本机跑评测，不参与线上运行）。

只实现评测需要用到的那几样：路由注册、请求模型绑定、异常转状态码。
**不实现 ASGI、不做校验、不做序列化** —— 但这也是好事：
它让「项数」和「断言逻辑」这两件事可以离线核，不依赖本机装不装得上框架。

一旦本机 Python 版本能装上真 fastapi，把 `tools/_fakestack` 从
PYTHONPATH 里去掉即可，评测脚本一个字都不用改。
"""

import inspect
import re

from pydantic import BaseModel

__all__ = ["FastAPI", "HTTPException", "Header", "Response", "TestClient"]


class HTTPException(Exception):
    def __init__(self, status_code=500, detail=None):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


class Response:
    def __init__(self, content=b"", media_type=None, headers=None,
                 status_code=200):
        self.body = content
        self.media_type = media_type
        self.headers = headers or {}
        self.status_code = status_code


class _Route:
    def __init__(self, method, path, fn):
        self.method, self.path, self.fn = method, path, fn


class FastAPI:
    def __init__(self, *a, **kw):
        self._routes = {}

    # ── 路由注册 ────────────────────────────────────────────────
    def _reg(self, method):
        def deco(path, **kw):
            def wrap(fn):
                self._routes[(method, path)] = fn
                return fn
            return wrap
        return deco

    def get(self, path, **kw):
        return self._reg("GET")(path, **kw)

    def post(self, path, **kw):
        return self._reg("POST")(path, **kw)

    def put(self, path, **kw):
        return self._reg("PUT")(path, **kw)

    def delete(self, path, **kw):
        return self._reg("DELETE")(path, **kw)

    # ── 启动钩子与中间件：评测时一律空转 ────────────────────────
    def add_middleware(self, *a, **kw):
        pass

    def on_event(self, *a, **kw):
        def deco(fn):
            return fn
        return deco

    def exception_handler(self, *a, **kw):
        def deco(fn):
            return fn
        return deco

    def mount(self, *a, **kw):
        pass

    def include_router(self, *a, **kw):
        pass


def Header(default=None, **kw):
    """`x = Header(None)` 取默认值即可 —— 请求头不在评测范围内。"""
    return default


def _cast(value, tp):
    """按形参注解转换。真 fastapi 会做这一步 —— 少了它，
    `pid: int` 会拿到字符串 "1036"，`store.del_post` 就匹配不上，
    于是「别人删我的帖子」本该 403 却变成 200（假绿）。"""
    if value is None or tp is inspect._empty:
        return value
    try:
        if tp is int:
            return int(value)
        if tp is float:
            return float(value)
        if tp is bool:
            return str(value).lower() in ("1", "true", "yes", "on")
        if tp is str:
            return str(value)
    except (TypeError, ValueError):
        return value
    return value


class _Resp:
    def __init__(self, payload, status=200):
        self._p = payload
        self.status_code = status
        self.text = "" if payload is None else str(payload)
        self.content = b""

    def json(self):
        return self._p


class TestClient:
    def __init__(self, app, *a, **kw):
        self.app = app

    def post(self, path, json=None, **kw):
        return self._call("POST", path, json, kw.get("params"))

    def get(self, path, **kw):
        return self._call("GET", path, None, kw.get("params"))

    def delete(self, path, **kw):
        return self._call("DELETE", path, None, kw.get("params"))

    def put(self, path, json=None, **kw):
        return self._call("PUT", path, json, kw.get("params"))

    def _match(self, method, path):
        """先精确匹配，再按 `{name}` 模板匹配路径参数。"""
        fn = self.app._routes.get((method, path))
        if fn is not None:
            return fn, {}
        for (m, pat), f in self.app._routes.items():
            if m != method or "{" not in pat:
                continue
            rx = re.compile("^" + re.sub(r"\{[^}]+\}", r"([^/]+)", pat) + "$")
            mm = rx.match(path)
            if mm:
                names = re.findall(r"\{([^}]+)\}", pat)
                return f, dict(zip(names, mm.groups()))
        return None, {}

    def _call(self, method, path, payload, params=None):
        fn, path_params = self._match(method, path)
        if fn is None:
            return _Resp({"detail": "no route %s %s" % (method, path)}, 404)
        args, kwargs = self._bind(fn, payload, params, path_params)
        try:
            r = fn(*args, **kwargs)
        except HTTPException as e:
            return _Resp({"detail": e.detail}, e.status_code)
        except Exception as e:            # noqa: BLE001
            # 真 fastapi 会把它变成 500；这里同样返回 500，让断言看得见
            return _Resp({"detail": "500: %s" % e}, 500)
        if isinstance(r, Response):
            return _Resp(None, getattr(r, "status_code", 200))
        return _Resp(r, 200)

    def _bind(self, fn, payload, params=None, path_params=None):
        params = params or {}
        path_params = path_params or {}
        sig = inspect.signature(fn)
        args = []
        for p in sig.parameters.values():
            tp = p.annotation
            if isinstance(tp, type) and issubclass(tp, BaseModel):
                args.append(tp(**(payload if isinstance(payload, dict) else {})))
            elif p.name in path_params:
                args.append(_cast(path_params[p.name], tp))
            elif p.name in params:
                # 查询参数按名绑定 —— `?u=...` 要真的送到 `u` 这个形参上，
                # 否则 read 接口拿到空串，会当成「没给网址」直接 404。
                v = params[p.name]
                if isinstance(v, (list, tuple)) and v:
                    v = v[0]
                args.append(_cast(v, tp))
            elif isinstance(payload, dict) and p.default is inspect._empty:
                args.append(payload)
            else:
                args.append(p.default)
        return args, {}
