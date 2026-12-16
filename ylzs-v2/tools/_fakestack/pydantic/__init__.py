"""pydantic 的最小替身（仅用于本机跑评测，不参与线上运行）。

只实现评测用得到的那一件事：**按类注解接收 JSON 字典、赋成属性**。
不校验类型、不管嵌套模型 —— 被测代码读的是 `inp.text` 这种属性，够用。

为什么不装真 pydantic：本机是 Python 3.15，PyPI 上还没有可用的
fastapi/pydantic 轮子（`from versions: none`）。这个替身只替代
**传输层**，`main.py`、`guard.py`、`social.py` 一行都不改，
所以跑出来的项数与断言结论仍然有效。
"""


class BaseModel:
    def __init__(self, **kw):
        # 类体里的 `session_id: str = "demo"` 会变成类属性，先取默认值
        ann = {}
        for klass in reversed(type(self).__mro__):
            ann.update(getattr(klass, "__annotations__", {}) or {})
        for name in ann:
            setattr(self, name, kw.get(name, getattr(type(self), name, None)))
        # 传了但没在注解里声明的键也收下，别丢
        for k, v in kw.items():
            if k not in ann:
                setattr(self, k, v)

    def dict(self, *a, **kw):
        return {k: v for k, v in self.__dict__.items()}

    def model_dump(self, *a, **kw):
        return self.dict()


class ValidationError(Exception):
    pass
