"""东方财富公开快照。指数资金、个股榜单、涨停专题各自独立。"""
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen

from strategy import local_time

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


def quotes(path):
    for attempt, host in enumerate(("push2", "82.push2", "push2")):
        if attempt:
            time.sleep(0.5 * attempt)
        try:
            diff = fetch(f"https://{host}.eastmoney.com/api/qt/{path}")["diff"]
            rows = list(diff.values()) if isinstance(diff, dict) else diff
            if not rows or not all(isinstance(r, dict) for r in rows):
                raise ValueError("空行情")
            return rows
        except (OSError, ValueError, KeyError, TypeError):
            if attempt == 2:
                raise


def topic(name, day):
    sort = "zs:desc" if name == "YesterdayZTPool" else "fbt:asc"
    url = (f"https://push2ex.eastmoney.com/get{name}?ut=7eea3edcaed734bea9cbfc24409ed989"
           f"&dpt=wz.ztzt&Pageindex=0&pagesize=1000&sort={sort}&date={day}")
    result = fetch(url)
    if (str(result["qdate"]) != day or not isinstance(result["pool"], list)
            or result["tc"] != len(result["pool"])):
        raise ValueError("专题日期不符或返回不完整")
    return result["pool"]


def collect():
    day = local_time(time.time()).strftime("%Y%m%d")
    data, errors = {}, []
    with ThreadPoolExecutor(max_workers=7) as executor:
        tasks = {executor.submit(quotes, INDEX): "沪深指数"}
        for key, fid in RANKS.items():
            tasks[executor.submit(quotes, LIST.format(fid))] = key
        for key, name in TOPICS.items():
            tasks[executor.submit(topic, name, day)] = key
        for task in as_completed(tasks):
            try:
                data[tasks[task]] = task.result()
            except Exception as exc:
                errors.append(f"{tasks[task]}不可用 ({type(exc).__name__})")
    return data, errors, day
