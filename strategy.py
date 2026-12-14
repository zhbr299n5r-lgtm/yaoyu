"""使用来源时间而非请求时间的盘中观察规则。金额单位为元。"""
import math
import re
from collections import deque
from datetime import datetime, timedelta, timezone
from statistics import median

CN = timezone(timedelta(hours=8))
MAX_AGE = 90
INDEX_CODES = {"000001", "399001"}


def local_time(ts):
    return datetime.fromtimestamp(ts, CN)


def session(ts):
    d = local_time(ts)
    t = d.strftime("%H%M")
    if d.weekday() < 5:
        if "0930" <= t < "1130":
            return d.date(), "am"
        if "1300" <= t < "1457":
            return d.date(), "pm"
    return None


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def fresh(ts, now):
    return (number(ts) and 0 <= now - ts <= MAX_AGE and session(now)
            and session(ts) == session(now))


def amounts_ok(r):
    if not all(number(r.get("f" + str(k))) for k in (6, 62, 64, 65, 66, 70, 71, 72, 124)):
        return False
    if r["f6"] <= 0 or not 0 < r["f124"] < 4102444800:
        return False
    if min(r["f64"], r["f65"], r["f70"], r["f71"]) < 0:
        return False
    # 容许大额浮点数取整，不把缺失值当作零。
    tolerance = max(2, r["f6"] * 1e-7)
    return (abs(r["f64"] - r["f65"] - r["f66"]) <= tolerance
            and abs(r["f70"] - r["f71"] - r["f72"]) <= tolerance
            and abs(r["f66"] + r["f72"] - r["f62"]) <= tolerance)


def market_summary(rows):
    if len(rows) != 2 or {r.get("f12") for r in rows} != INDEX_CODES:
        raise ValueError("沪深指数不完整")
    for r in rows:
        if not amounts_ok(r) or not all(type(r.get(k)) is int and r[k] >= 0
                                       for k in ("f104", "f105", "f106")):
            raise ValueError("指数金额或家数校验失败")
        if not r["f104"] + r["f105"] + r["f106"]:
            raise ValueError("指数无涨跌统计")
    stamps = [r["f124"] for r in rows]
    if max(stamps) - min(stamps) > 60 or len({local_time(t).date() for t in stamps}) != 1:
        raise ValueError("沪深指数快照不同步")
    fields = {"up": 104, "down": 105, "flat": 106, "amount": 6, "net": 62,
              "xl": 66, "big": 72, "buy": 70, "sell": 71, "xlBuy": 64, "xlSell": 65}
    return {key: sum(r[f"f{k}"] for r in rows) for key, k in fields.items()}


def in_scope(code, name):
    return (isinstance(code, str) and re.fullmatch(r"(00|30|60|68)\d{4}", code)
            and isinstance(name, str) and name and not re.search(r"ST|^[NC退]|退市", name, re.I))


def topic_metrics(data):
    pools = {}
    for key in ("涨停池", "炸板池", "昨日涨停池"):
        if key not in data:
            continue
        rows = data[key]
        if any(not isinstance(r, dict) or not isinstance(r.get("c"), str)
               or not isinstance(r.get("n"), str) for r in rows):
            continue
        pools[key] = {r["c"]: r for r in rows if in_scope(r["c"], r["n"])}
    z, b, prev = (pools.get(k) for k in ("涨停池", "炸板池", "昨日涨停池"))
    result = {}
    if z is not None:
        result["sealed"] = len(z)
        result["leaders"] = [
            {"code": r["c"], "name": r["n"], "fund": r["fund"],
             "height": r.get("lbc"), "breaks": r.get("zbc")}
            for r in sorted((v for v in z.values() if number(v.get("fund")) and v["fund"] >= 0),
                            key=lambda r: -r["fund"])[:10]
        ]
        heights = [r["lbc"] for r in z.values() if number(r.get("lbc"))]
        if heights:
            result["height"] = max(heights)
    if b is not None:
        result["broken"] = len(b)
    if z is not None and b is not None and not z.keys() & b.keys() and len(z) + len(b):
        result["failure"] = len(b) / (len(z) + len(b))
    if prev:
        changes = [r["zdp"] for r in prev.values() if number(r.get("zdp"))]
        if changes:
            result["premium"] = median(changes)
            result["samples"] = len(changes)
    return result, set(z or {}) | set(b or {})


def clamp(x):
    return min(1, max(0, x))


def sentiment(m, topics):
    # 主力已经包含大单和超大单，两者不重复计权。
    n = m["up"] + m["down"] + m["flat"]
    parts = {"涨跌": 50 * (m["up"] + 0.5 * m["flat"]) / n,
             "资金": 30 * clamp(0.5 + m["net"] / m["amount"] / 0.02)}
    if "failure" in topics and topics["sealed"] + topics["broken"] >= 10:
        parts["封板"] = 10 * (1 - topics["failure"])
    if topics.get("samples", 0) >= 10:
        parts["溢价"] = 10 * clamp(0.5 + topics["premium"] / 6)
    weight = 80 + 10 * (len(parts) - 2)
    score = round(sum(parts.values()) * 100 / weight)
    return score, {k: round(v, 2) for k, v in parts.items()}, weight


def stock_ok(r):
    if not in_scope(r.get("f12"), r.get("f14")) or not amounts_ok(r):
        return False
    if not all(number(r.get(f"f{k}")) for k in (2, 3, 8, 15, 18, 350)):
        return False
    if not (0 < r["f2"] <= r["f15"] <= r["f350"] and 0 < r["f18"] < r["f350"]):
        return False
    return abs((r["f2"] / r["f18"] - 1) * 100 - r["f3"]) <= 0.03


class Monitor:
    def __init__(self):
        self.history = {}

    def track(self, r):
        code, ts = r["f12"], r["f124"]
        h = self.history.setdefault(code, deque(maxlen=3))
        if h and ts < h[-1][0]:
            return False
        if h and (ts - h[-1][0] > MAX_AGE or session(ts) != session(h[-1][0])
                  or r["f6"] < h[-1][1]):
            h.clear()
        # 同一时间戳仅修订，过密采样不推进窗口。
        sample = (ts, r["f6"], r["f62"], r["f70"], r["f72"])
        if h and ts == h[-1][0]:
            h[-1] = sample
        elif not h or ts - h[-1][0] >= 15:
            h.append(sample)
        else:
            r["samples"] = len(h)
            return False
        r["samples"] = len(h)
        if len(h) < 3:
            return False
        r.update(delta=h[-1][2] - h[0][2], buyDelta=h[-1][3] - h[0][3],
                 seconds=ts - h[0][0])
        return all(b[1] > a[1] and b[2] > a[2] and b[3] > a[3] and b[4] > a[4]
                   for a, b in zip(h, list(h)[1:]))

    def analyse(self, data, errors, day, now):
        indices = data.get("沪深指数", [])
        try:
            market = market_summary(indices)
        except ValueError as exc:
            topics, _ = topic_metrics(data)
            return dict(live=False, now=now, rows=[], watch=[], pool=[], topics=topics,
                        topicDay=day, error=str(exc), errors=errors, reason="沪深指数不可用，暂停筛选")
        stamp = min(r["f124"] for r in indices)
        same_day = local_time(stamp).strftime("%Y%m%d") == day
        topics, touched = topic_metrics(data if same_day else {})
        score, parts, weight = sentiment(market, topics)
        live = all(fresh(r["f124"], now) for r in indices)
        reason = ""
        if not session(now):
            reason = "非连续交易时段，暂停筛选"
        elif not live:
            reason = "指数行情延迟或时间异常，暂停筛选"
        elif market["net"] <= 0 or score < 60:
            reason = "主力未净流入或情绪分低于 60，暂停筛选"
        elif "封板" in parts and topics["failure"] >= 0.5:
            reason = "炸板率达到 50%，暂停筛选"

        latest = {}
        for key in ("涨幅榜", "净流入榜", "大单买入榜"):
            for r in data.get(key, []):
                if not stock_ok(r) or not fresh(r["f124"], now):
                    continue
                code = r["f12"]
                if code not in latest or r["f124"] > latest[code]["f124"]:
                    latest[code] = dict(r)
        self.history = {k: h for k, h in self.history.items() if k in latest and h and fresh(h[-1][0], now)}
        watch, pool = [], []
        for code, r in latest.items():
            rising = self.track(r)
            gap = 100 * (r["f350"] - r["f2"]) / r["f2"]
            if (code in touched or r["f15"] >= r["f350"] or not 0 < gap <= 3 + 1e-8
                    or r["f62"] < 1e7 or min(r["f72"], r["f66"], r["f3"]) <= 0
                    or not 0.5 <= r["f8"] <= 25):
                continue
            r.update(gap=round(gap, 3), rising=rising)
            watch.append(r)
            if rising and not reason:
                recent = r["delta"] / (self.history[code][-1][1] - self.history[code][0][1])
                r["rank"] = round(35 * clamp(1 - gap / 3) + 25 * clamp(r["f62"] / r["f6"] / .2)
                                  + 15 * clamp(r["f62"] / 2e8) + 25 * clamp(recent / .25), 1)
                pool.append(r)
        if not latest and not reason:
            reason = "没有可用的近期个股行情"
        return dict(live=bool(live), topicDay=day, now=now, stamp=stamp, indices=indices, market=market,
                    breadth={k: market[k] for k in ("up", "down", "flat")}, topics=topics,
                    score=score, parts=parts, weight=weight, reason=reason, errors=errors,
                    rows=list(latest.values()), watch=sorted(watch, key=lambda r: r["gap"]),
                    pool=sorted(pool, key=lambda r: (-r["rank"], r["f12"])))
