"""本地预览生活办事静态页，不用起 FastAPI。

用法：
    python backend/serve_static.py          # 默认 8123
    python backend/serve_static.py 9000     # 指定端口

打开 http://127.0.0.1:8123/static/pay/index.html 就能看六个办事页。
后端接上 FastAPI 后这个脚本就不需要了，两边路径一致（都在 /static 下）。
"""

import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def end_headers(self):
        # 演示时改样式能立刻生效，不用清缓存
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        print(f"  {self.address_string()} {fmt % args}")


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8123
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"生活办事演示页：http://127.0.0.1:{port}/static/pay/index.html")
    print("按 Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
