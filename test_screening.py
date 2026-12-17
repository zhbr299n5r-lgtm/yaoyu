import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import screener
from research_data import periods, write
from screening import finance, growth, rank, risk, technical

TODAY = date(2026, 12, 17)


def sample(code="600001"):
    return {
        "code": code,
        "name": "测试",
        "sector": "行业",
        "notice": "20261031",
        "asof": "2026-12-16",
        "coverage": 1,
        "sales": 2,
        "earn": 5,
        "profit": 1,
        "debt": 30,
        "roe": 10,
        "pe": 20,
        "equity": 60,
        "receivable": 2,
        "inventory": 2,
        "ocf": 2,
        "goodwill": 0,
        "dual": 10,
        "audit": "标准无保留意见",
        "volatility": 10,
        "price": 5,
        "momentum": 1,
        "r5": 1,
        "r20": 3,
        "r60": 4,
        "ma20": 4,
        "ma60": 3,
        "amount": 2,
    }


def cohort():
    rows = [risk(sample(f"6000{i:02d}")) for i in range(40)]
    rows[0].update(sales=40, earn=80, coverage=2, roe=40, momentum=30, pe=10, volatility=2, debt=5)
    return rows


class TestScreening(unittest.TestCase):
    def test_disclosure_cutoffs(self):
        for month, p, y in (
            (4, "2025-09-30", 2024),
            (5, "2026-03-31", 2025),
            (9, "2026-06-30", 2025),
            (11, "2026-09-30", 2025),
        ):
            self.assertEqual(periods(date(2026, month, 1)), (p, y))

    def test_growth_needs_positive_base(self):
        self.assertIsNone(growth(-3, -5))
        self.assertIsNone(growth(1, 0))
        self.assertEqual(growth(1, 4), -75)

    def test_audit_and_missing(self):
        for name, audit in (("ST测试", "标准无保留意见"), ("测试", "保留意见")):
            self.assertTrue(risk(dict(sample(), name=name, audit=audit))["block"])
        r = risk(dict(sample(), audit=None, goodwill=None))
        self.assertEqual(len(r["unknown"]), 2)
        self.assertNotIn("score", rank([r])[0])

    def test_risk_boundaries(self):
        r = risk(dict(sample(), receivable=30, inventory=30, coverage=0.6, goodwill=40, dual=20))
        self.assertEqual(r["risk"], 15)
        r = risk(dict(sample(), receivable=30.1, coverage=0.599))
        self.assertEqual(r["risk"], 40)
        self.assertTrue(r["block"])

    def test_cash_uses_consolidated_profit_and_aligned_years(self):
        def entry(values):
            return {"values": values, "notice": "20261030", "audit": "标准无保留意见"}

        income = {f"{yr}1231": entry({"净利润": 10, "基本每股收益": 5}) for yr in range(2023, 2026)}
        cash = {f"{yr}1231": entry({"经营活动产生的现金流量净额": 8}) for yr in range(2023, 2026)}
        income.update(
            {
                "20260930": entry({"基本每股收益": 4, "营业总收入": 120}),
                "20250930": entry({"基本每股收益": 3, "营业总收入": 100}),
            }
        )
        balance = {"20260930": entry({"应收账款": 160}), "20250930": entry({"应收账款": 100})}
        r = finance("600001", "测试", "行业", [income, cash, balance], TODAY)
        self.assertEqual((r["coverage"], r["eps"], r["receivable"]), (0.8, 6, 40))
        del cash["20241231"]
        self.assertIsNone(
            finance("600001", "测试", "行业", [income, cash, balance], TODAY)["coverage"]
        )

    def test_daily_units_momentum_and_source(self):
        bars = [["2026-12-16", 10, 100000]] * 245 + [["2026-12-16", 12, 100000]] * 5
        r = {"eps": 2}
        technical(r, bars, "腾讯前复权", TODAY)
        self.assertEqual((r["r5"], r["momentum"], r["pe"], r["amount"]), (20, 0, 6, 1.05))
        technical(r, bars, "新浪不复权", TODAY)
        self.assertIn("未复权", r["priceIssue"])
        technical(r, bars[:249], "腾讯前复权", TODAY)
        self.assertIn("250", r["priceIssue"])

    def test_rank_ties_and_single_examination(self):
        rows = rank([risk(sample()), risk(sample())])
        self.assertEqual([r["score"] for r in rows], [50, 50])
        self.assertNotIn("score", rank(rows, standalone=True)[0])

    def test_newer_disclosure_or_stale_bar_removes_score(self):
        for update in ({"asof": "2026-12-15"}, {"notice": "20261217"}, {"priceIssue": "缺复权"}):
            rows = cohort()
            rows[0].update(update)
            self.assertNotIn("score", rank(rows)[0])

    def test_candidate_gates(self):
        self.assertEqual(screener.select(cohort())[0]["state"], "候选")
        for change in (
            {"r5": 15},
            {"amount": 0.99},
            {"ma20": 3},
            {"unknown": ["商誉"]},
            {"coverage": 0.59},
        ):
            rows = cohort()
            rows[0].update(change)
            self.assertFalse(any(r["state"] == "候选" for r in screener.select(rows)))

    def test_low_sample_stops_candidates(self):
        self.assertFalse(any(r["state"] == "候选" for r in screener.select(cohort()[:12])))

    def test_invalid_query_rejected_before_network(self):
        with patch("screener.examine") as job:
            for s in ("", "../../123456", "0000011", "900001", "６００５１９"):
                self.assertIn("error", screener.api("code=" + s))
            job.assert_not_called()

    def test_old_results_hidden_during_outage(self):
        with tempfile.TemporaryDirectory() as temp:
            s = screener.Snapshot()
            s.path = Path(temp) / "test.json"
            write(s.path, {"day": "2026-12-16", "rows": [{"state": "候选"}]})
            s.error = "不可用"
            s.retry_at = time.monotonic() + 60
            self.assertNotIn("rows", s.get(TODAY, False))

    def test_default_screen_independent(self):
        with (
            patch("screener.statements") as em,
            patch("screener.get_names", return_value={}),
            patch("screener.examine", side_effect=lambda c, *_: risk(sample(c))),
        ):
            self.assertEqual(len(screener.sample(TODAY, lambda n: None)), len(screener.UNIVERSE))
            em.assert_not_called()

    def test_bulk_requires_complete_positive_cohort(self):
        today = "2026-09-30"
        key = "600001.SH"
        annual = ["2025-12-31", "2024-12-31", "2023-12-31"]
        r = {
            "SECURITY_CODE": "600001",
            "SECURITY_NAME_ABBR": "测试",
            "INDUSTRY_NAME": "家电",
            "NOTICE_DATE": "2026-10-01",
            "NETCASH_OPERATE": 6,
            "PARENT_NETPROFIT": 10,
            "DEDUCT_PARENT_NETPROFIT": 8,
            "DEBT_ASSET_RATIO": 30,
            "ACCOUNTS_RECE_RATIO": 30,
            "INVENTORY_RATIO": 40,
            "TOI_RATIO": 10,
            "DPN_RATIO": 15,
        }
        data = {
            (kind, p): {key: r.copy()}
            for kind in ("INCOME", "CASHFLOW", "BALANCE")
            for p in [today] + annual
        }
        with patch("screener.statements", return_value=(today, annual, data)):
            self.assertEqual(screener.bulk(TODAY)[0]["earn"], 15)
            data["CASHFLOW", annual[0]][key]["NOTICE_DATE"] = "2026-12-18"
            self.assertEqual(screener.bulk(TODAY), [])
