"""End-of-day research screen. All ratios except coverage use percentage points."""

import math
from collections import defaultdict
from datetime import date
from statistics import mean, median, pstdev

from research_data import periods
from strategy import in_scope


def ratio(a, b, scale=100):
    if a is None or b is None or b <= 0:
        return None
    return round(a / b * scale, 3)


def growth(a, b):
    x = ratio(a, b)
    return None if x is None else round(x - 100, 2)


def risk(r):
    checks = [
        ("三年现金覆盖", "coverage", lambda x: x < 0.6, 25, "低于 0.6 倍"),
        ("应收增速差", "receivable", lambda x: x > 30, 15, "高出营收增速 30 个百分点以上"),
        ("存货增速差", "inventory", lambda x: x > 30, 10, "高出营收增速 30 个百分点以上"),
        ("资产负债率", "debt", lambda x: x >= 70, 10, "达到 70%"),
        ("同期经营现金流", "ocf", lambda x: x < 0, 10, "经营现金流为负"),
        ("商誉占净资产", "goodwill", lambda x: x > 40, 15, "超过 40%"),
        ("现金与借款", "dual", lambda x: x >= 20, 15, "货币资金和长短期借款均达到总资产的 20%"),
    ]
    r.update(flags=[], block=[], unknown=[], risk=0)
    for title, key, test, weight, why in checks:
        value = r.get(key)
        if value is None:
            r["unknown"].append(title)
        elif test(value):
            r["flags"].append(f"{title} · {why}（+{weight}）")
            r["risk"] += weight
    audit = r.get("audit")
    if not audit:
        r["unknown"].append("年报审计意见")
    elif audit not in ("标准无保留审计意见", "标准无保留意见"):
        r["block"].append("审计意见需人工复核 · " + audit)
    if not in_scope(r["code"], r["name"]):
        r["block"].append("风险警示或不在研究范围")
    if r.get("financial"):
        r["block"].append("金融行业不适用本模型")
        r["risk"] = None
        r["flags"] = []
        return r
    if r.get("profit") is not None and r["profit"] <= 0:
        r["block"].append("本期亏损或无盈利")
    if r.get("equity") is not None and r["equity"] <= 0:
        r["block"].append("净资产非正")
    if r["risk"] >= 40:
        r["block"].append("已识别风险累计达到 40 分")
    return r


def finance(code, name, sector, reports, today):
    income, cash, balance = reports
    latest, y = periods(today)
    p = latest.replace("-", "")
    prev = str(int(p[:4]) - 1) + p[4:]
    years = [f"{i}1231" for i in range(y - 2, y + 1)]

    def value(sheet, period, field):
        return sheet.get(period, {}).get("values", {}).get(field)

    def get(field):
        return value(balance, p, field)

    revenues = [value(income, t, "营业总收入") for t in (p, prev)]
    profits = [value(income, t, "归属于母公司所有者的净利润") for t in (p, prev)]
    revenue_growth = growth(*revenues)

    def excess(field):
        delta = growth(get(field), value(balance, prev, field))
        if delta is not None and revenue_growth is not None:
            return round(delta - revenue_growth, 2)

    annual = [
        {
            "year": t[:4],
            "profit": value(income, t, "净利润"),
            "cash": value(cash, t, "经营活动产生的现金流量净额"),
        }
        for t in years
    ]
    coverage = None
    if all(v["cash"] is not None and v["profit"] is not None for v in annual):
        coverage = ratio(sum(v["cash"] for v in annual), sum(v["profit"] for v in annual), 1)
    assets, equity = get("资产总计"), get("所有者权益(或股东权益)合计")
    loans = [get("短期借款"), get("长期借款")]
    dual = None
    if get("货币资金") is not None and None not in loans:
        dual = ratio(min(get("货币资金"), sum(loans)), assets)
    eps = [value(income, t, "基本每股收益") for t in (p, years[-1], prev)]
    required = [(sheet, period) for sheet in reports for period in (p, prev)]
    required += [(sheet, period) for sheet in (income, cash) for period in years]
    notices = [sheet.get(period, {}).get("notice") for sheet, period in required]
    r = {
        "code": code,
        "name": name,
        "sector": sector,
        "period": latest,
        "annual": annual,
        "notice": max(notices) if all(notices) else None,
        "coverage": coverage,
        "profit": profits[0],
        "sales": revenue_growth,
        "earn": growth(*profits),
        "equity": equity,
        "roe": ratio(profits[0], get("归属于母公司股东权益合计")),
        "eps": None if None in eps else eps[0] + eps[1] - eps[2],
        "receivable": excess("应收账款"),
        "inventory": excess("存货"),
        "ocf": value(cash, p, "经营活动产生的现金流量净额"),
        "debt": ratio(get("负债合计"), assets),
        "goodwill": ratio(get("商誉"), equity),
        "dual": dual,
        "audit": income.get(years[-1], {}).get("audit"),
        "financial": any(
            k in name
            for k in ("银行", "保险", "证券", "人寿", "信托", "中国平安", "中国太保", "中国人保")
        ),
    }
    if any(n and n > today.strftime("%Y%m%d") for n in notices):
        r["error"] = "含尚未披露的报表"
    return risk(r)


def technical(r, rows, source, today):
    if len(rows) < 250:
        r["priceIssue"] = "交易记录不足 250 日"
        return
    prices = [row[1] for row in rows]
    last = prices[-1]
    returns = [b / a - 1 for a, b in zip(prices[-61:-1], prices[-60:])]
    momentum = sum(
        w * (prices[-6] / prices[-1 - n] - 1) for n, w in ((120, 0.4), (60, 0.35), (20, 0.25))
    )
    r.update(
        price=last,
        asof=rows[-1][0],
        ma20=round(mean(prices[-20:]), 3),
        ma60=round(mean(prices[-60:]), 3),
        r5=growth(last, prices[-6]),
        r20=growth(last, prices[-21]),
        r60=growth(last, prices[-61]),
        momentum=round(100 * momentum, 2),
        volatility=round(pstdev(returns) * math.sqrt(250) * 100, 2),
        amount=round(mean(row[1] * row[2] * 100 for row in rows[-20:]) / 1e8, 2),
        pe=ratio(last, r.get("eps"), 1),
        line=prices[-60:],
        source=source,
    )
    if (today - date.fromisoformat(r["asof"])).days > 7:
        r["priceIssue"] = "交易日线过旧"
    if source == "新浪不复权":
        r["priceIssue"] = "仅有未复权日线，暂停评分"


def rank(rows, *, standalone=False):
    good = []
    asof = max((r.get("asof", "") for r in rows), default="")
    for r in rows:
        for key in ("parts", "score", "industry", "industryRank", "strict", "position"):
            r.pop(key, None)
        r["reasons"] = list(r.get("block", []))
        if r.get("error"):
            r["reasons"].append(r["error"])
        elif not r["reasons"]:
            for k, label in (
                ("coverage", "三年现金覆盖"),
                ("notice", "三表公告日"),
                ("earn", "利润同比"),
                ("equity", "净资产"),
                ("roe", "净资产收益率"),
                ("sales", "营收同比"),
                ("debt", "负债率"),
                ("ocf", "经营现金流"),
                ("audit", "年报审计意见"),
            ):
                if r.get(k) is None:
                    r["reasons"].append(label + "缺失或基数无效")
            if r.get("priceIssue") or r.get("asof") != asof or not r.get("price"):
                r["reasons"].append(r.get("priceIssue") or "缺少同日行情")
            elif not r.get("pe"):
                r["reasons"].append("滚动每股收益非正或缺失")
            elif r.get("notice") and r["notice"] > asof.replace("-", ""):
                r["reasons"].append("财报晚于行情日")
        if not r["reasons"]:
            good.append(r)
    if standalone:
        return rows

    def pct(k, val):
        return 100 * sum((a[k] < val) + 0.5 * (a[k] == val) for a in good) / len(good)

    groups = defaultdict(list)
    for r in good:
        groups[r["sector"]].append(r)
    industry = {
        k: median(0.6 * a["r20"] + 0.4 * a["r60"] for a in v)
        for k, v in groups.items()
        if len(v) >= 3
    }
    for r in good:

        def P(key, r=r):
            return pct(key, r[key])

        parts = {
            "成长": 0.25 * (0.4 * P("sales") + 0.6 * P("earn")),
            "质量": 0.2 * (0.55 * P("roe") + 0.45 * P("coverage")),
            "动量": 0.25 * P("momentum"),
            "估值": 0.15 * (100 - P("pe")),
            "稳健": 0.15 * (100 - 0.6 * P("volatility") - 0.4 * P("debt")),
        }
        r["parts"] = {k: round(v, 1) for k, v in parts.items()}
        r["score"] = round(sum(parts.values()), 1)
        r["industry"] = round(industry[r["sector"]], 2) if r["sector"] in industry else None
        r["industryRank"] = (
            1 + sum(v > industry[r["sector"]] for v in industry.values())
            if r["sector"] in industry
            else None
        )
    return rows
