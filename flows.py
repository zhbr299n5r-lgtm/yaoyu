"""资金流数据采集：东方财富 clist 接口。"""
import json
from urllib.request import Request, urlopen

FIELDS = (
    "f2,f3,f6,f8,f12,f14,f15,f18,"
    "f62,f64,f65,f66,f70,f71,f72,f100,f124,f350"
)


def fetch(path):
    url = "https://push2.eastmoney.com/api/qt/" + path
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://quote.eastmoney.com/",
    }
    req = Request(url, headers=headers)
    with urlopen(req, timeout=6) as response:
        return json.loads(response.read())["data"]


def get_stocks(pz=100):
    """主力净流入排序前 pz 只股票（沪深主板+创业板+科创板）。"""
    path = (
        f"clist/get?fid=f62&po=1&pz={pz}&pn=1"
        "&np=1&fltt=2&invt=2"
        "&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
        f"&fields={FIELDS}"
    )
    diff = fetch(path)["diff"]
    rows = list(diff.values()) if isinstance(diff, dict) else diff
    # 接口对停牌等股票会返回 "-"，统一转成数字
    for r in rows:
        for k, v in list(r.items()):
            if v == "-":
                r[k] = 0
    return rows


def get_market_breadth():
    """全市场涨跌家数：用上证指数的 f104/f105/f106（上涨/下跌/平盘家数）。

    注意：这三个字段是指数口径，不能对个股列表逐只求和。
    """
    path = (
        "stock/get?secid=1.000001"
        "&fields=f104,f105,f106"
        "&ut=bd1d9ddb04089700cf9c27f6f7426281"
    )
    d = fetch(path)
    return {
        "up": d.get("f104", 0) or 0,
        "down": d.get("f105", 0) or 0,
        "flat": d.get("f106", 0) or 0,
    }
