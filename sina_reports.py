import json
import time
from datetime import datetime
from urllib.request import Request, urlopen

from research_data import CACHE, write


def symbol(code):
    return ("sh" if code.startswith("6") else "sz") + code


def report(code, kind, today):
    path = CACHE / "sina" / f"{code}-{kind}.json"
    if path.exists() and time.time() - path.stat().st_mtime < 86400:
        return json.loads(path.read_text(encoding="utf-8"))
    url = (
        "https://quotes.sina.cn/cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022"
        f"?paperCode={symbol(code)}&source={kind}&type=0&page=1&num=16"
    )
    with urlopen(
        Request(
            url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
        ),
        timeout=14,
    ) as f:
        raw = json.load(f)["result"]["data"]["report_list"]
    out = {}
    for day, obj in raw.items():
        notice = str(obj.get("publish_date", ""))
        if (
            len(notice) != 8
            or not notice.isdigit()
            or notice > today.strftime("%Y%m%d")
            or obj.get("rCurrency") != "CNY"
        ):
            continue
        values = {
            v["item_title"]: float(v["item_value"])
            for v in obj["data"]
            if v.get("item_value") not in ("", "--", "-", None)
        }
        out[day] = {"values": values, "audit": obj.get("audit_opinion"), "notice": notice}
    if not out:
        raise ValueError("缺少已披露的合并报表")
    write(path, out)
    return out


def names(codes, today):
    url = "https://qt.gtimg.cn/q=" + ",".join(map(symbol, codes))
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=10) as f:
        data = f.read().decode("gb18030")
    out = {}
    for line in data.split(";"):
        parts = line.strip().split("~")
        if len(parts) > 30 and parts[2] in codes and parts[1].strip():
            day = datetime.strptime(parts[30][:8], "%Y%m%d").date()
            if 0 <= (today - day).days <= 10:
                out[parts[2]] = "".join(parts[1].split())
    return out
