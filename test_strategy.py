import unittest
from datetime import datetime
from unittest.mock import patch

import server
from flows import topic
from strategy import CN, Monitor, market_summary, sentiment, session, stock_ok, topic_metrics


def stamp(h=10, m=0):
    return int(datetime(2026, 12, 14, h, m, tzinfo=CN).timestamp())


T = stamp()


def quote(ts, code="600100", step=0):
    return dict(f12=code, f14="测试股份", f124=ts, f6=200000000 + step * 10000000,
                f2=10.8, f15=10.82, f18=10, f350=11, f3=8, f8=6,
                f64=15000000, f65=5000000, f66=10000000,
                f70=12000000 + step * 1000000, f71=7000000, f72=5000000 + step * 1000000,
                f62=15000000 + step * 1000000)


def indices(ts):
    return [dict(quote(ts, code), f104=80, f105=15, f106=5)
            for code in ("000001", "399001")]


def sample(monitor, i, *, age=0, row=None, extra=None):
    now = T + 20 * i
    data = {"沪深指数": indices(now), "净流入榜": [row or quote(now-age, step=i)]}
    return monitor.analyse({**data, **(extra or {})}, [], "20261214", now)


class Tests(unittest.TestCase):
    def test_index_net_independent_of_top_list(self):
        idx = indices(T)
        for r in idx:
            r.update(f64=0, f65=15000000, f66=-15000000, f62=-10000000)
        d = sample(Monitor(), 0, extra={"沪深指数": idx})
        self.assertEqual(d["market"]["net"], -20000000)
        self.assertEqual(d["breadth"], dict(up=160, down=30, flat=10))
        self.assertTrue(d["reason"])

    def test_incomplete_mixed_or_broken_indices(self):
        a, b = indices(T)
        for pair in [[a], [a, a], [a, dict(b, f62=1)], [a, dict(b, f104="-")],
                     [a, dict(b, f124=T-61)]]:
            with self.assertRaises(ValueError):
                market_summary(pair)

    def test_bad_quotes(self):
        for change in [dict(f350="-"), dict(f15=11.1), dict(f3=9), dict(f70=0),
                       dict(f14="*ST测试"), dict(f12="920111"), dict(f6=float("nan"))]:
            self.assertFalse(stock_ok(dict(quote(T), **change)))

    def test_duplicates_use_latest_and_never_count_twice(self):
        m = Monitor()
        d = sample(m, 0, extra={"涨幅榜": [quote(T-1)], "大单买入榜": [quote(T)]})
        self.assertEqual(len(d["rows"]), 1)
        sample(m, 1, row=quote(T))
        self.assertFalse(sample(m, 2)["pool"])

    def test_two_positive_intervals(self):
        m = Monitor()
        self.assertFalse(sample(m, 0)["pool"])
        self.assertFalse(sample(m, 1)["pool"])
        r = sample(m, 2)["pool"][0]
        self.assertEqual((r["delta"], r["buyDelta"], r["seconds"]), (2000000, 2000000, 40))
        self.assertFalse(sample(m, 3, row=quote(T+60, step=2))["pool"])

    def test_gross_buy_up_but_net_flat(self):
        m = Monitor()
        sample(m, 0)
        sample(m, 1)
        r = dict(quote(T+40, step=2), f71=8000000, f72=6000000, f62=16000000)
        self.assertFalse(sample(m, 2, row=r)["pool"])

    def test_stale_future_and_touched(self):
        for age in (91, -2):
            self.assertFalse(sample(Monitor(), 0, age=age)["rows"])
        self.assertFalse(sample(Monitor(), 0, row=dict(quote(T), f15=11))["watch"])
        self.assertFalse(sample(Monitor(), 0, extra={"炸板池": [{"c":"600100","n":"测试"}]})["watch"])

    def test_no_cross_session_signals(self):
        self.assertFalse(session(stamp(12)))
        self.assertFalse(session(stamp(14, 57)))
        self.assertFalse(session(T-86400))
        self.assertFalse(sample(Monitor(), 0, extra={"沪深指数": indices(T-100)})["live"])
        m = Monitor()
        for ts in (stamp(11, 28), stamp(11, 29), stamp(13)):
            r = quote(ts)
            m.track(r)
        self.assertEqual(r["samples"], 1)

    def test_topic_scope_and_conflicting_lists(self):
        a = {"c":"600021","n":"测试","lbc":3}
        b = {"c":"000100","n":"测试"}
        t, _ = topic_metrics({"涨停池":[a], "炸板池":[b,dict(b,c="920101")],
                              "昨日涨停池":[dict(a,zdp=2),dict(b,zdp=-1)]})
        self.assertEqual((t["failure"], t["height"], t["premium"]), (.5,3,.5))
        self.assertNotIn("failure", topic_metrics({"涨停池":[a],"炸板池":[a]})[0])
        self.assertEqual(sentiment(market_summary(indices(T)), t)[2], 80)

    def test_high_failure_blocks_otherwise_valid(self):
        m = Monitor()
        sample(m, 0)
        sample(m, 1)
        stocks = [{"c":str(601000+i),"n":"测试"} for i in range(10)]
        d = sample(m, 2, extra={"涨停池":stocks[:5], "炸板池":stocks[5:]})
        self.assertIn("炸板率", d["reason"])
        self.assertFalse(d["pool"])

    def test_topic_date_and_count(self):
        for date, count in [(20261211, 0), (20261214, 1)]:
            with patch("flows.fetch", return_value=dict(qdate=date, tc=count, pool=[])):
                with self.assertRaises(ValueError):
                    topic("TopicZTPool", "20261214")

    def test_independent_topic_on_market_failure(self):
        data = {"涨停池": [{"c": "600123", "n": "测试", "fund": 5000000}]}
        result = Monitor().analyse(data, [], "20261214", T)
        self.assertEqual(result["topics"]["leaders"][0]["fund"], 5000000)
        self.assertFalse(result["live"])
        self.assertFalse(result["pool"])
        self.assertNotIn("market", result)

    def test_partial_update_is_not_rescored(self):
        last = sample(Monitor(), 0)
        data = {"涨停池": [{"c": "600123", "n": "测试", "fund": 5000000}]}
        with patch.object(server, "last_good", last), patch.object(server, "cached", None), \
                patch.object(server, "collect", return_value=(data, [], "20261214")):
            d = server.snapshot()
            self.assertEqual(d["topics"]["sealed"], 1)
            self.assertEqual(d["stamp"], last["stamp"])
            self.assertEqual(d["score"], last["score"])
            self.assertFalse(d["pool"])
            self.assertFalse(d["live"])

    def test_offline_clears_candidates(self):
        last = dict(sample(Monitor(), 0), pool=[quote(T)])
        with patch.object(server, "last_good", last), patch.object(server, "cached", None), \
                patch.object(server, "collect", side_effect=OSError("offline")):
            d = server.snapshot()
            self.assertFalse(d["live"])
            self.assertEqual(d["stamp"], T)
            self.assertEqual(d["pool"], [])


if __name__ == "__main__":
    unittest.main()
