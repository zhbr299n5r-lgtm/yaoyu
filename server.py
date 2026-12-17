"""运行 python server.py [端口]，默认 8000。"""
import json
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from observation import Observation
import screener
from flows import RANKS, TOPICS, collect
from strategy import MAX_AGE, Monitor, local_time, session, topic_metrics

PUBLIC = Path(__file__).parent / "public"
monitor = Monitor()
observation = Observation()
lock = threading.Lock()
cached = None
last_good = None


# 仅用于展示的分项快照。策略始终只接收本轮请求取得的原始数据。
class DisplayCache:
    def __init__(self):
        self.feeds = {}
        self.topics = {}
        self.failure = None

    def update(self, data, day, now):
        for name in (*RANKS, *TOPICS):
            if name not in data:
                continue
            rows = data[name]
            info = {"at": now, "day": day, "size": len(rows)}
            if name in TOPICS:
                self.topics[name] = rows
            else:
                info["stamp"] = max(r["f124"] for r in rows)
                info["rows"] = [{k: r[k] for k in ("f12", "f14", "f2", "f3", "f62", "f70", "f72", "f124")}
                                for r in rows]
            self.feeds[name] = info
        feeds = {k: dict(v, cached=k not in data) for k, v in self.feeds.items()}
        # 炸板率只用同一轮的两张完整列表，绝不拼接旧分母。
        shown, _ = topic_metrics(self.topics)
        shown.pop("failure", None)
        if "涨停池" in data and "炸板池" in data:
            current, _ = topic_metrics(data)
            self.failure = (current.get("failure"), now)
        if self.failure and self.failure[0] is not None:
            shown["failure"], shown["failureAt"] = self.failure
        return shown, feeds


display_cache = DisplayCache()
INTERVALS = (20, 30, 45, 60)


def snapshot():
    global cached, last_good
    with lock:
        now = int(time.time())
        if (cached and 0 <= now - cached["now"] < cached["interval"]
                and local_time(now).date() == local_time(cached["now"]).date()
                and session(now) == session(cached["now"])):
            remaining = cached["interval"] - (now - cached["now"])
            result = dict(cached, servedAt=now, nextRefresh=remaining)
            if result["live"] and now >= result["validUntil"]:
                result.update(live=False, pool=[], watch=[], reason="行情过期，暂停筛选")
            return result

        previous = cached.get("failures", 0) if cached else 0
        try:
            data, errors, day = collect()
        except Exception as exc:
            data, errors, day = {}, [f"行情请求失败 ({type(exc).__name__})"], ""
        now = int(time.time())
        if last_good and data.get("沪深指数"):
            if min(r["f124"] for r in data["沪深指数"]) < last_good["stamp"]:
                data.pop("沪深指数")
                errors.append("指数时间倒退")
        topics, feeds = display_cache.update(data, day, now)
        missing = [k for k in ("沪深指数", *RANKS, *TOPICS) if k not in data]
        # 三个榜单是同字段的重叠样本。仅用本轮可验证的行，缺少关键风控数据时暂停。
        blocked = ("沪深指数" in missing or "涨停池" in missing or "炸板池" in missing
                   or not any(data.get(k) for k in RANKS))
        if blocked:
            monitor.history.clear()
        current = monitor.analyse(data, errors, day, now)
        if "error" in current:
            current = {**(last_good or {}), **current}
        else:
            last_good = {k: current[k] for k in ("stamp", "indices", "market", "breadth",
                                                 "score", "parts", "weight")}
        if blocked or not current["live"] or current.get("error"):
            monitor.history.clear()
            current.update(pool=[], watch=[])
            if blocked and not current["reason"]:
                current["reason"] = "数据不完整，暂停筛选"
        failed = bool(missing or current.get("error") or (session(now) and not current["live"]))
        failures = min(previous + 1, len(INTERVALS) - 1) if failed else 0
        interval = INTERVALS[failures]
        valid_until = min([current.get("stamp", 0)] + [r["f124"] for r in current["watch"]]) + MAX_AGE
        if current["live"]:
            clock = local_time(now)
            end = clock.replace(hour=11 if clock.hour < 12 else 14,
                                minute=30 if clock.hour < 12 else 57, second=0)
            valid_until = min(valid_until, int(end.timestamp()))
        cached = dict(current, partial=bool(missing and not blocked), topics=topics, feeds=feeds, missing=missing, backup=data.get("腾讯指数", []),
                      failures=failures, interval=interval, nextRefresh=interval, servedAt=now,
                      validUntil=valid_until)
        return cached


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def do_GET(self):
        route = urlsplit(self.path).path
        if route == "/api/market":
            data = snapshot()
        elif route == "/api/screen":
            data = screener.api(urlsplit(self.path).query)
        elif route == "/api/observe":
            data = observation.snapshot()
        else:
            return super().do_GET()
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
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
