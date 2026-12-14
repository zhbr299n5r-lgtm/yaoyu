"""东方财富公开快照。指数资金、个股榜单、涨停专题各自独立。"""
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from http.client import HTTPException
from urllib.request import Request, urlopen

from strategy import CN, fresh, local_time, market_summary, number, session, stock_ok

FIELDS = "f2,f3,f6,f8,f12,f13,f14,f15,f18,f62,f64,f65,f66,f70,f71,f72,f100,f124,f350"
INDEX = ("ulist.np/get?fltt=2&invt=2&fields=f12,f14,f2,f3,f6,f62,f64,f65,"
         "f66,f70,f71,f72,f104,f105,f106,f124&secids=1.000001,0.399001")
LIST = ("clist/get?fid={}&po=1&pz=100&pn=1&np=1&fltt=2&invt=2"
        "&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23&fields=" + FIELDS)
RANKS = {"净流入榜": "f62", "涨幅榜": "f3", "大单买入榜": "f70"}
TOPICS = {"涨停池": "TopicZTPool", "炸板池": "TopicZBPool", "昨日涨停池": "YesterdayZTPool"}


def fetch(url):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0",
                                "Referer": "https://quote.eastmoney.com/"})
    with urlopen(req, timeout=4) as response:
        result = json.load(response)
    if result.get("rc") != 0 or not result.get("data"):
        raise ValueError("行情源未返回有效数据")
    return result["data"]


# 每个路径每轮只由一个工作线程处理。只在校验通过后记住入口。
HOSTS = ("99.push2", "48.push2", "push2", "82.push2")
preferred = {INDEX: 0, LIST.format("f3"): 1, LIST.format("f62"): 2, LIST.format("f70"): 2}
last_stamp = {}


def quotes(path):
    index = preferred.get(path, 0)
    host = HOSTS[index]
    preferred[path] = (index + 1) % len(HOSTS)
    diff = fetch(f"https://{host}.eastmoney.com/api/qt/{path}")["diff"]
    rows = list(diff.values()) if isinstance(diff, dict) else diff
    if not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError("空行情")
    now = int(time.time())
    if path == INDEX:
        market_summary(rows)
        stamp = min(r["f124"] for r in rows)
        if any(r["f124"] > now for r in rows):
            raise ValueError("指数时间超前")
    else:
        rows = [r for r in rows if stock_ok(r) and r["f124"] <= now
                and (not session(now) or fresh(r["f124"], now))]
        if not rows:
            raise ValueError("无有效个股")
        stamp = max(r["f124"] for r in rows)
    if stamp < last_stamp.get(path, 0) or (session(now) and not fresh(stamp, now)):
        raise ValueError("行情过期或倒退")
    last_stamp[path] = stamp
    preferred[path] = index
    return rows


def retry(func, *args):
    try:
        return func(*args)
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        time.sleep(1.2)
        return func(*args)


def backup_indices():
    """腾讯仅展示两项指数点位，不填补资金字段。"""
    with urlopen("https://qt.gtimg.cn/q=sh000001,sz399001", timeout=3) as response:
        raw = response.read().decode("gb18030")
    result = {}
    for line in raw.splitlines():
        fields = line.split("~")
        if len(fields) <= 32 or fields[2] not in ("000001", "399001"):
            continue
        stamp = int(datetime.strptime(fields[30], "%Y%m%d%H%M%S").replace(tzinfo=CN).timestamp())
        price, change = float(fields[3]), float(fields[32])
        if number(price) and number(change) and price > 0 and stamp <= time.time():
            result[fields[2]] = dict(name=fields[1], price=price, pct=change, stamp=stamp)
    return list(result.values())


def topic(name, day):
    sort = "zs:desc" if name == "YesterdayZTPool" else "fbt:asc"
    url = (f"https://push2ex.eastmoney.com/get{name}?ut=7eea3edcaed734bea9cbfc24409ed989"
           f"&dpt=wz.ztzt&Pageindex=0&pagesize=1000&sort={sort}&date={day}")
    result = fetch(url)
    if (str(result["qdate"]) != day or not isinstance(result["pool"], list)
            or result["tc"] != len(result["pool"])):
        raise ValueError("专题日期不符或返回不完整")
    if any(not isinstance(r, dict) or not isinstance(r.get("c"), str)
           or not isinstance(r.get("n"), str) for r in result["pool"]):
        raise ValueError("专题字段异常")
    return result["pool"]


def collect():
    day = local_time(time.time()).strftime("%Y%m%d")
    data, errors = {}, []
    with ThreadPoolExecutor(max_workers=7) as executor:
        tasks = {executor.submit(retry, quotes, INDEX): "沪深指数"}
        for key, fid in RANKS.items():
            tasks[executor.submit(retry, quotes, LIST.format(fid))] = key
        for key, name in TOPICS.items():
            tasks[executor.submit(retry, topic, name, day)] = key
        for task in as_completed(tasks):
            try:
                data[tasks[task]] = task.result()
            except Exception as exc:
                errors.append(f"{tasks[task]}不可用 ({type(exc).__name__})")
    if "沪深指数" not in data:
        try:
            data["腾讯指数"] = backup_indices()
        except Exception:
            errors.append("腾讯备用指数不可用")
    return data, errors, day
