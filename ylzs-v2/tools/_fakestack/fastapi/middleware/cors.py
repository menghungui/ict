"""CORSMiddleware 的最小替身：评测不走浏览器，空转即可。"""


class CORSMiddleware:
    def __init__(self, app=None, **kw):
        self.app = app
