"""Independent research snapshots. The bulk feed is strictly opt-in."""

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from math import ceil
from urllib.parse import parse_qs

from research_data import CACHE, bars, periods, raw_daily, statements, write
from screening import finance, rank, ratio, technical
from sina_reports import names, report, symbol
from strategy import CN, in_scope
from universe import UNIVERSE

CODE = re.compile(r"(?:00|30|60|68)[0-9]{4}")
DATA_ERRORS = (
    OSError,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    AttributeError,
    ArithmeticError,
)


def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def get_names(codes, today):
    path = CACHE / "names.json"
    saved = read(path)
    if saved.get("day") == today.isoformat() and set(codes) <= saved["names"].keys():
        return saved["names"]
    try:
        current = names(codes, today)
        if codes == UNIVERSE:
            write(path, {"day": today.isoformat(), "names": current})
        return current
    except DATA_ERRORS:
        return {}


def examine(code, name, today):
    sector = UNIVERSE.get(code, "样本外")
    try:
        reports = [report(code, k, today) for k in ("lrb", "llb", "fzb")]
        row = finance(code, name or code, sector, reports, today)
    except DATA_ERRORS:
        return {
            "code": code,
            "name": name or code,
            "sector": sector,
            "error": "未取得有效的新浪财报",
            "block": [],
            "flags": [],
            "unknown": ["三张报表"],
        }
    if not name:
        row["error"] = "未核实证券简称与风险警示状态"
    try:
        technical(row, bars(symbol(code), today), "腾讯前复权", today)
    except DATA_ERRORS:
        try:
            technical(row, raw_daily(symbol(code), today), "新浪不复权", today)
        except DATA_ERRORS:
            row["priceIssue"] = "缺少日线"
    return row


def select(rows):
    rank(rows)
    rated = sorted((r for r in rows if "score" in r), key=lambda r: (-r["score"], r["code"]))
    sectors = {r["sector"] for r in rated if r["industryRank"]}
    for row in rated:
        row["position"] = 1 + sum(other["score"] > row["score"] for other in rated)
        guards = [
            (len(rated) < len(UNIVERSE) / 2, "可比样本不足一半"),
            (bool(row["unknown"]), "风险检查存在未核实项"),
            (row["coverage"] < 0.6, "三年现金覆盖不足 0.6 倍"),
            (row["score"] < 65, "综合分低于 65"),
            (row["ma20"] <= row["ma60"], "20 日线未高于 60 日线"),
            (row["price"] <= row["ma60"], "收盘价未站上 60 日线"),
            (row["r5"] >= 15, "近 5 日涨幅达到 15%"),
            (row["amount"] < 1, "日均估算成交额不足 1 亿"),
        ]
        row["reasons"] = [label for skip, label in guards if skip]
        row["strict"] = (
            row["position"] <= ceil(len(rated) * 0.1)
            and row["industryRank"] is not None
            and row["industryRank"] <= ceil(len(sectors) * 0.25)
        )
    for r in rows:
        r["state"] = (
            "复核"
            if r["block"]
            else "缺项"
            if "score" not in r
            else "观察"
            if r["reasons"]
            else "候选"
        )
    order = ["候选", "观察", "复核", "缺项"]
    return sorted(rows, key=lambda r: (order.index(r["state"]), -r.get("score", 0), r["code"]))


def sample(today, progress):
    labels = get_names(UNIVERSE, today)
    rows = []
    with ThreadPoolExecutor(5) as pool:
        jobs = [pool.submit(examine, c, labels.get(c), today) for c in UNIVERSE]
        for job in as_completed(jobs):
            rows.append(job.result())
            progress(len(rows))
    if not any(r.get("notice") for r in rows):
        raise ValueError("缺少当期报表")
    return select(rows)


def bulk(today):
    period, annual, reports = statements(today)
    rows = []
    for key, inc in reports["INCOME", period].items():
        code, name, sector = inc["SECURITY_CODE"], inc["SECURITY_NAME_ABBR"], inc["INDUSTRY_NAME"]
        if (
            not key.endswith((".SH", ".SZ"))
            or not in_scope(code, name)
            or not sector
            or re.search("银行|证券|保险|金融|信托", sector)
        ):
            continue

        def get(kind, p, field, key=key):
            record = reports[kind, p].get(key, {})
            notice = record.get("NOTICE_DATE")
            if notice and notice[:10] <= today.isoformat():
                return record.get(field)

        def total(kind, field):
            vals = [get(kind, yr, field) for yr in annual]
            return sum(vals) if None not in vals else None

        coverage = ratio(
            total("CASHFLOW", "NETCASH_OPERATE"), total("INCOME", "PARENT_NETPROFIT"), 1
        )
        sales, earn, profit, core = [
            get("INCOME", period, f)
            for f in ("TOI_RATIO", "DPN_RATIO", "PARENT_NETPROFIT", "DEDUCT_PARENT_NETPROFIT")
        ]
        debt, ar, inv = [
            get("BALANCE", period, f)
            for f in ("DEBT_ASSET_RATIO", "ACCOUNTS_RECE_RATIO", "INVENTORY_RATIO")
        ]
        cash = get("CASHFLOW", period, "NETCASH_OPERATE")
        if None in (coverage, sales, earn, profit, core, debt, ar, inv, cash):
            continue
        if (
            min(profit, core, cash, sales, earn) <= 0
            or coverage < 0.6
            or debt >= 70
            or max(ar, inv) - sales > 30
        ):
            continue
        rows.append(
            {
                "code": code,
                "name": name,
                "sector": sector,
                "sales": round(sales, 2),
                "earn": round(earn, 2),
                "debt": round(debt, 2),
                "coverage": coverage,
            }
        )
    return sorted(rows, key=lambda r: (-min(r["sales"], r["earn"]), r["code"]))


class Snapshot:
    def __init__(self, wide=False):
        self.wide = wide
        self.path = CACHE / ("wide.json" if wide else "screen.json")
        self.lock = threading.Lock()
        self.busy = False
        self.error = ""
        self.done = 0
        self.retry_at = 0

    def build(self, today):
        try:
            rows = bulk(today) if self.wide else sample(today, lambda n: setattr(self, "done", n))
            write(self.path, {"day": today.isoformat(), "period": periods(today)[0], "rows": rows})
        except Exception:
            logging.getLogger(__name__).exception("选股数据更新失败")
            self.error = "数据源暂时不可用，稍后可重试"
            self.retry_at = time.monotonic() + 60
        finally:
            with self.lock:
                self.busy = False

    def get(self, today, refresh):
        with self.lock:
            data = read(self.path)
            if (
                (data.get("day") != today.isoformat() or refresh)
                and not self.busy
                and time.monotonic() >= self.retry_at
            ):
                self.busy, self.done, self.error = True, 0, ""
                self.retry_at = time.monotonic() + 30
                threading.Thread(target=self.build, args=(today,), daemon=True).start()
            stale = data.get("day") != today.isoformat()
            if stale:
                data = {}
            return dict(
                data,
                busy=self.busy,
                done=self.done,
                total=len(UNIVERSE),
                error=self.error,
                stale=stale,
            )


main = Snapshot()
wide = Snapshot(True)
single_slots = threading.BoundedSemaphore(3)


def api(query):
    args = parse_qs(query, keep_blank_values=True)
    today = datetime.now(CN).date()
    if "code" in args:
        code = args["code"][0]
        if not CODE.fullmatch(code):
            return {"error": "请输入沪深 A 股六位代码"}
        if not single_slots.acquire(blocking=False):
            return {"error": "查询繁忙，请稍后再试"}
        try:
            row = examine(code, get_names([code], today).get(code), today)
            rank([row], standalone=True)
            return {"row": row}
        finally:
            single_slots.release()
    target = wide if args.get("scope") == ["wide"] else main
    return target.get(today, args.get("refresh") == ["1"])


if __name__ == "__main__":
    import sys

    target = wide if "--wide" in sys.argv else main
    target.build(datetime.now(CN).date())
    if target.error:
        sys.exit(target.error)
    print(target.path, len(read(target.path)["rows"]))
