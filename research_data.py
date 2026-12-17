"""Download public financial statements and adjusted daily bars into a private cache."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from strategy import CN

CACHE = Path(__file__).parent / ".research"
COLUMNS = {
    "INCOME": "SECURITY_NAME_ABBR,INDUSTRY_NAME,TOTAL_OPERATE_INCOME,TOI_RATIO,PARENT_NETPROFIT,DEDUCT_PARENT_NETPROFIT,DPN_RATIO,OPERATE_COST",
    "BALANCE": "TOTAL_ASSETS,MONETARYFUNDS,ACCOUNTS_RECE,ACCOUNTS_RECE_RATIO,INVENTORY,INVENTORY_RATIO,DEBT_ASSET_RATIO,TOTAL_EQUITY",
    "CASHFLOW": "NETCASH_OPERATE",
}


def periods(today):
    # Use the last completed mandatory disclosure cycle, avoiding partial cohorts.
    y, m = today.year, today.month
    if m < 5:
        return f"{y - 1}-09-30", y - 2
    return f"{y}-" + ("03-31" if m < 9 else "06-30" if m < 11 else "09-30"), y - 1


def fetch(url):
    ref = "https://gu.qq.com/" if "gtimg.cn/" in url else "https://data.eastmoney.com/"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": ref})
    with urlopen(req, timeout=14) as response:
        return json.load(response)


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    import threading

    temp = path.with_suffix(f".{threading.get_ident()}.tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        encoding="utf-8",
    )
    temp.replace(path)


def page(kind, period, num, ttl):
    path = CACHE / f"{period}-{kind}-{num}.json"
    if path.exists() and time.time() - path.stat().st_mtime < ttl:
        return json.loads(path.read_text(encoding="utf-8"))
    params = {
        "reportName": "RPT_DMSK_FN_" + kind,
        "columns": "SECURITY_CODE,NOTICE_DATE,REPORT_DATE,SECUCODE," + COLUMNS[kind],
        "pageNumber": num,
        "pageSize": 500,
        "source": "WEB",
        "client": "WEB",
        "filter": f"(REPORT_DATE='{period}')",
        "sortColumns": "SECURITY_CODE",
        "sortTypes": "1",
    }
    for i in range(3):
        try:
            result = fetch(
                "https://datacenter-web.eastmoney.com/api/data/v1/get?" + urlencode(params)
            )["result"]
            if (
                not result
                or not result["data"]
                or any(r["REPORT_DATE"][:10] != period for r in result["data"])
            ):
                raise ValueError("报告期缺失或不符")
            write(path, result)
            return result
        except (OSError, ValueError, KeyError, TypeError):
            if i == 2:
                raise
            time.sleep(i + 1)


def statements(today):
    latest, year = periods(today)
    annual = [f"{year - i}-12-31" for i in range(3)]
    tasks = [(k, latest) for k in COLUMNS] + [
        (k, p) for p in annual for k in ("INCOME", "CASHFLOW")
    ]

    def load(item):
        k, p = item
        ttl = 86400 if p == latest else 7 * 86400
        first = page(k, p, 1, ttl)
        all_rows = list(first["data"])
        for n in range(2, first["pages"] + 1):
            all_rows.extend(page(k, p, n, ttl)["data"])
        by_id = {r["SECUCODE"]: r for r in all_rows}
        if len(by_id) != first["count"] or len(all_rows) != len(by_id):
            raise ValueError(f"{p} {k} 分页不完整")
        print(p, k, len(by_id), flush=True)
        return item, by_id

    with ThreadPoolExecutor(4) as workers:
        reports = dict(workers.map(load, tasks))
    return latest, annual, reports


def bars(symbol, today):
    path = CACHE / "daily" / (symbol + ".json")
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["asof"] == today.isoformat():
            return saved["rows"]
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=" + symbol + ",day,,,260,qfq"
    for i in range(3):
        try:
            obj = fetch(url.replace(",260,", (",260,", ",320,", ",300,")[i]))["data"][symbol]
            rows = [
                [r[0], float(r[2]), float(r[5])]
                for r in (obj.get("qfqday") or obj["day"])[-260:]
                if r[0] < today.isoformat() and float(r[2]) > 0 and float(r[5]) > 0
            ]
            if not rows or [r[0] for r in rows] != sorted({r[0] for r in rows}):
                raise ValueError("日线缺失或日期重复")
            write(path, {"asof": today.isoformat(), "rows": rows})
            return rows
        except (OSError, ValueError, KeyError, TypeError):
            if i == 2:
                raise
            time.sleep(1)


if __name__ == "__main__":
    statements(datetime.now(CN).date())


def raw_daily(symbol, today):
    path = CACHE / "raw" / (symbol + ".json")
    if path.exists():
        obj = json.loads(path.read_text(encoding="utf-8"))
        if obj["asof"] == today.isoformat():
            return obj["rows"]
    url = (
        "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
        f"CN_MarketData.getKLineData?symbol={symbol}&scale=240&ma=no&datalen=260"
    )
    with urlopen(
        Request(
            url, headers={"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}
        ),
        timeout=10,
    ) as f:
        data = json.load(f)
    rows = [
        [d["day"], float(d["close"]), float(d["volume"]) / 100]
        for d in data
        if d["day"] < today.isoformat() and float(d["close"]) > 0 and float(d["volume"]) > 0
    ]
    if not rows or [r[0] for r in rows] != sorted({r[0] for r in rows}):
        raise ValueError("日线异常")
    write(path, {"asof": today.isoformat(), "rows": rows})
    return rows
