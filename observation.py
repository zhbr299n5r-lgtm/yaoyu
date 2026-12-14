"""独立临板观察表。此处的数据不进入东方财富的评分和候选池。"""
import json
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.request import Request, urlopen

from strategy import CN, fresh, in_scope, local_time, session

SINA = "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
GAIN = ("Market_Center.getHQNodeData?page=1&num=100&sort=changepercent&asc=0"
        "&node=hs_a&symbol=&_s_r_a=page")
SECTOR = "MoneyFlow.ssl_bkzj_bk?page=1&num=100&sort=netamount&asc=0&fenlei=0"
FLOW = "MoneyFlow.ssi_ssfx_flzjtj?daima="


def read(url):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0",
                                "Referer": "https://finance.sina.com.cn/"})
    with urlopen(req, timeout=4) as response:
        return response.read()


def sina(path):
    raw = read(SINA + path)
    try:
        result = json.loads(raw)
    except UnicodeDecodeError:
        result = json.loads(raw.decode("gb18030"))
    if not isinstance(result, list) or not result:
        raise ValueError("无有效数据")
    return result


def num(value):
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("非有限数字")
    return x


def shortlist(rows):
    # 粗筛只减少补充查询量，最终使用证券行情的实际涨停价。
    selected = {}
    for r in rows:
        try:
            symbol = r["symbol"]
            if not re.fullmatch(r"(sh(60|68)|sz(00|30))\d{4}", symbol):
                continue
            code = symbol[2:]
            if not in_scope(code, r["name"]):
                continue
            pct = num(r["changepercent"])
            if pct < (15 if code.startswith(("30", "68")) else 5):
                continue
            if num(r["volume"]) > 0 and num(r["trade"]) >= num(r["high"]) * .96:
                selected[symbol] = r
        except (ValueError, TypeError, KeyError):
            continue
    return selected


def fund_map(symbols):
    # 新浪单代码响应没有 symbol，多代码结果可能乱序。
    raw = json.loads(read(SINA + FLOW + ",".join(symbols)))
    if isinstance(raw, dict) and len(symbols) == 1:
        raw = [dict(raw, symbol=symbols[0])]
    if not isinstance(raw, list):
        raise ValueError("分档资金不可用")
    return {r["symbol"]: r for r in raw if isinstance(r, dict) and r.get("symbol") in symbols}


def funds(row, price, volume):
    if not row:
        return None
    try:
        # 分档接口无源时间戳，以同一只股票的现价、成交量交叉检查。
        if abs(num(row["trade"]) / price - 1) > .003 or abs(num(row["volume"]) / volume - 1) > .02:
            return None
        buy, sell, large_in, large_out = (num(row[k]) for k in ("r1_in","r1_out","r0_in","r0_out"))
        if min(buy, sell, large_in, large_out) < 0:
            return None
        return dict(buy=round(buy, 2), net=round(buy-sell, 2), xl=round(large_in-large_out, 2))
    except (ValueError, TypeError, KeyError):
        return None


def match(selected, quotes, flows, now):
    rows = []
    matched = 0
    for symbol, line in re.findall(r'v_(\w+)="([^"]+)"', quotes):
        if symbol not in selected:
            continue
        fields = line.split("~")
        try:
            if fields[2] != symbol[2:] or not in_scope(fields[2], fields[1]):
                continue
            stamp = int(datetime.strptime(fields[30], "%Y%m%d%H%M%S").replace(tzinfo=CN).timestamp())
            price, prev, volume, pct, high, limit = (num(fields[i]) for i in (3, 4, 6, 32, 33, 47))
            volume *= 100
            if not (0 < prev < price <= high <= limit and volume > 0 and stamp <= now):
                continue
            if abs((price / prev - 1) * 100 - pct) > .03:
                continue
            if session(now) and not fresh(stamp, now):
                continue
            if (now-stamp > 5*86400 or abs(num(selected[symbol]["trade"]) / price - 1) > .01):
                continue
            matched += 1
            gap = 100 * (limit - price) / price
            if high >= limit or not 0 < gap <= 3 + 1e-8:
                continue
            rows.append(dict(name=fields[1], code=fields[2], price=price, pct=pct, high=high,
                             limit=limit, gap=round(gap, 3), stamp=stamp,
                             flow=funds(flows.get(symbol), price, volume)))
        except (IndexError, KeyError, TypeError, ValueError):
            continue
    if selected and not matched:
        raise ValueError("报价无法核对")
    return dict(rows=sorted(rows, key=lambda r: r["gap"]), matched=matched, total=len(selected))


def near_limits():
    selected = shortlist(sina(GAIN))
    if not selected:
        return dict(rows=[], matched=0, total=0)
    # 每批只取一次报价，再对确实接近涨停的少量标的批量查询资金。
    quotes = read("https://qt.gtimg.cn/q=" + ",".join(selected)).decode("gb18030")
    candidates = match(selected, quotes, {}, int(time.time()))
    wanted = {r["code"] for r in candidates["rows"]}
    if not wanted:
        return candidates
    try:
        flows = fund_map([s for s in selected if s[2:] in wanted])
    except (OSError, ValueError, TypeError, KeyError):
        flows = {}
    return match(selected, quotes, flows, int(time.time()))


def sectors():
    rows = []
    for r in sina(SECTOR):
        try:
            net = num(r["netamount"])
            if abs(num(r["inamount"]) - num(r["outamount"]) - net) <= 2:
                rows.append({"name":r["name"], "net":round(net, 2)})
        except (ValueError, TypeError, KeyError):
            continue
    if not rows:
        raise ValueError("无有效行业")
    return sorted(rows, key=lambda r: -r["net"])


class Observation:
    def __init__(self):
        self.lock = threading.Lock()
        self.cache = {}
        self.payload = None

    def snapshot(self):
        with self.lock:
            now = int(time.time())
            if (self.payload and 0 <= now - self.payload["at"] < 30
                    and session(now) == session(self.payload["at"])):
                return self.payload
            with ThreadPoolExecutor(2) as executor:
                tasks = {"near": executor.submit(near_limits), "sectors": executor.submit(sectors)}
                result = {}
                for key, job in tasks.items():
                    try:
                        value = job.result()
                        self.cache[key] = dict(value=value, at=int(time.time()))
                        result[key] = dict(self.cache[key], cached=False)
                    except Exception as exc:
                        result[key] = dict(self.cache.get(key, {}), cached=True, error=type(exc).__name__)
            now = int(time.time())
            self.payload = dict(result, at=now, trading=bool(session(now)))
            return self.payload
