"""运行 python server.py [端口]，默认 8000。"""
import json
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from flows import collect
from strategy import Monitor, session

PUBLIC = Path(__file__).parent / "public"
monitor = Monitor()
lock = threading.Lock()
cached = None
last_good = None


def snapshot():
    global cached, last_good
    with lock:
        now = int(time.time())
        if (cached and 0 <= now - cached["now"] < 15
                and session(now) == session(cached["now"])
                and (not cached["live"] or now - cached["stamp"] <= 90)
                and all(now - r["f124"] <= 90 for r in cached["pool"])):
            return cached
        try:
            data, errors, day = collect()
            cached = monitor.analyse(data, errors, day, int(time.time()))
            if "error" in cached:
                # 专题保留本次请求的日期和结果，不将其与旧指数重新混合评分。
                cached = {**(last_good or {}), **cached}
                return cached
            if last_good and cached["stamp"] < last_good["stamp"]:
                raise ValueError("行情时间倒退")
            last_good = cached
        except Exception as exc:
            print(f"行情校验失败 {exc}", file=sys.stderr)
            cached = dict(last_good or {}, live=False, now=int(time.time()), rows=[], pool=[],
                          watch=[], topics={}, reason="沪深指数不可用，暂停筛选",
                          error="行情请求或校验失败")
        return cached


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def do_GET(self):
        if urlsplit(self.path).path != "/api/market":
            return super().do_GET()
        body = json.dumps(snapshot(), ensure_ascii=False, allow_nan=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"A股看盘软件 running at http://localhost:{port}")
    server.serve_forever()
