"""A股看盘软件后端服务：静态页面 + /api/market 数据接口。

运行：python server.py [端口]，默认 8000。
"""
import json
import sys
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from flows import get_market_breadth, get_stocks

ROOT = Path(__file__).parent
PUBLIC = ROOT / "public"


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def do_GET(self):
        if self.path == "/api/market":
            return self.market()
        return super().do_GET()

    def market(self):
        try:
            rows = get_stocks()
            breadth = get_market_breadth()
            payload = {
                "live": True,
                "now": int(time.time()),
                "breadth": breadth,
                "rows": rows,
            }
        except Exception as e:  # 接口被拦截/断网时如实返回，前端显示离线
            payload = {
                "live": False,
                "now": int(time.time()),
                "error": f"{type(e).__name__}: {e}",
                "breadth": {"up": 0, "down": 0, "flat": 0},
                "rows": [],
            }
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"A股看盘软件 running at http://localhost:{port}")
    server.serve_forever()
