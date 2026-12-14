import unittest
from unittest.mock import patch

import flows
import server
from strategy import Monitor
from test_strategy import T, indices, quote


def complete(ts=T, step=0):
    return {"沪深指数": indices(ts), **{key: [quote(ts, step=step)] for key in flows.RANKS},
            "涨停池": [{"c":"600121", "n":"测试股甲", "lbc":2, "fund":210000}],
            "炸板池": [{"c":"600122", "n":"测试股乙"}],
            "昨日涨停池": [{"c":"600123", "n":"测试股丙", "zdp":1.2}]}


class Transport(unittest.TestCase):
    def test_rotate_validate_and_prefer_last_success(self):
        with patch.dict(flows.preferred, {flows.INDEX:0}), patch.dict(flows.last_stamp, clear=True), \
                patch("flows.time.time", return_value=T), patch("flows.time.sleep") as delay, \
                patch("flows.fetch", side_effect=[{"diff":indices(T-100)}, {"diff":indices(T)},
                                                 {"diff":indices(T)}]) as fetch:
            flows.retry(flows.quotes, flows.INDEX)
            flows.retry(flows.quotes, flows.INDEX)
            urls = [call.args[0] for call in fetch.call_args_list]
            self.assertNotEqual(urls[0], urls[1])
            self.assertEqual(urls[1], urls[2])
            delay.assert_called_once_with(1.2)

    def test_two_attempts_only(self):
        with patch.dict(flows.preferred), patch("flows.time.sleep"), \
                patch("flows.fetch", side_effect=TimeoutError()) as fetch:
            with self.assertRaises(TimeoutError):
                flows.retry(flows.quotes, flows.INDEX)
            self.assertEqual(fetch.call_count, 2)
            self.assertNotEqual(*fetch.call_args_list)

    def test_topic_retries_incomplete_response(self):
        with patch("flows.time.sleep"), patch("flows.fetch", side_effect=[
                {"tc":1, "qdate":20261214, "pool":[]}, {"tc":0, "qdate":20261214, "pool":[]}]):
            self.assertEqual(flows.retry(flows.topic, "TopicZTPool", "20261214"), [])


class Snapshots(unittest.TestCase):
    def setUp(self):
        patches = [patch.object(server, "cached", None), patch.object(server, "last_good", None),
                   patch.object(server, "monitor", Monitor()),
                   patch.object(server, "display_cache", server.DisplayCache())]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def read(self, ts, data):
        with patch("server.time.time", return_value=ts), \
                patch("server.collect", return_value=(data, [], "20261214")):
            return server.snapshot()

    def test_backoff_recovery_and_shared_cache(self):
        self.assertEqual(self.read(T, {})["interval"], 30)
        with patch("server.time.time", return_value=T+8), patch("server.collect") as collect:
            self.assertEqual(server.snapshot()["nextRefresh"], 22)
            collect.assert_not_called()
        for seconds, interval in [(30,45),(75,60),(135,60)]:
            self.assertEqual(self.read(T+seconds, {})["interval"], interval)
        self.assertEqual(self.read(T+195, complete(T+195))["interval"], 20)

    def test_all_down_and_recovery(self):
        for i in range(3):
            d = self.read(T+i*20, complete(T+i*20, i))
        self.assertEqual(len(d["pool"]), 1)
        offline = self.read(T+60, {"腾讯指数":[{"price":123}]})
        self.assertFalse(offline["live"])
        self.assertFalse(offline["pool"])
        self.assertEqual(d["market"], offline["market"])
        self.assertEqual(d["stamp"], offline["stamp"])
        self.assertEqual(offline["topics"], d["topics"])
        for feed in offline["feeds"].values():
            self.assertTrue(feed["cached"])
            self.assertEqual(feed["at"], T+40)
        self.assertEqual(offline["feeds"]["涨幅榜"]["rows"][0]["f124"], T+40)
        recovered = self.read(T+90, complete(T+90, 3))
        self.assertFalse(recovered["pool"])
        self.assertEqual(recovered["watch"][0]["samples"], 1)

    def test_partial_failure_no_cached_screening(self):
        self.read(T, complete())
        self.read(T+20, complete(T+20, 1))
        data = complete(T+40, 2)
        del data["涨幅榜"], data["炸板池"]
        data["涨停池"] = []
        result = self.read(T+40, data)
        self.assertFalse(result["pool"])
        self.assertTrue(result["feeds"]["涨幅榜"]["cached"])
        self.assertFalse(result["feeds"]["净流入榜"]["cached"])
        self.assertEqual(result["topics"]["sealed"], 0)
        self.assertEqual(result["topics"]["failure"], .5)
        self.assertEqual(result["topics"]["failureAt"], T+20)
        self.assertNotIn("封板", result["parts"])

    def test_cached_response_expires(self):
        self.read(T, complete(T-85))
        result = self.read(T+7, {})
        self.assertFalse(result["live"])
        self.assertEqual(result["pool"], [])
        self.assertFalse(result["watch"])

    def test_backup_cannot_replace_index(self):
        data = complete()
        del data["沪深指数"]
        data["腾讯指数"] = [{"name":"上证指数","price":3600}]
        d = self.read(T, data)
        self.assertNotIn("market", d)
        self.assertNotIn("score", d)
        self.assertFalse(d["pool"])
        self.assertTrue(d["backup"])

    def test_one_real_rank_suffices_even_when_others_fail(self):
        for i, elapsed in enumerate((0, 30, 75)):
            data = complete(T+elapsed, i)
            del data["净流入榜"], data["大单买入榜"], data["昨日涨停池"]
            d = self.read(T+elapsed, data)
        self.assertTrue(d["partial"])
        self.assertEqual(len(d["pool"]), 1)
        self.assertEqual(d["pool"][0]["seconds"], 75)

    def test_rank_caches_never_feed_screening(self):
        self.read(T, complete())
        self.read(T+20, complete(T+20, 1))
        data = complete(T+40, 2)
        for k in flows.RANKS:
            del data[k]
        d = self.read(T+40, data)
        self.assertTrue(all(d["feeds"][k]["cached"] for k in flows.RANKS))
        self.assertFalse(d["pool"])
        self.assertFalse(d["rows"])
        self.assertFalse(server.monitor.history)

    def test_disappearance_restarts_confirmation(self):
        for i in range(4):
            data = complete(T+20*i, i)
            if i == 2:
                for k in flows.RANKS:
                    data[k][0]["f12"] = "600222"
            d = self.read(T+20*i, data)
        self.assertFalse(d["pool"])
        self.assertEqual(d["watch"][0]["samples"], 1)
