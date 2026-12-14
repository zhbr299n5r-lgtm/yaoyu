import unittest
from unittest.mock import patch

import observation as obs
from test_strategy import T


def tencent(ts=T, high="10.90", price="10.80"):
    fields = [""] * 48
    fields[1:5] = ["示例", "600100", price, "10"]
    fields[6] = "10000"
    fields[30] = obs.local_time(ts).strftime("%Y%m%d%H%M%S")
    fields[32:34] = ["8", high]
    fields[47] = "11"
    return 'v_sh600100="' + "~".join(fields) + '";'


STOCK = {"symbol":"sh600100", "name":"示例", "trade":"10.8", "high":"10.90",
         "changepercent":8, "volume":1000000}
FLOW = dict(trade="10.80", volume="1000000", r1_in=2000000, r1_out=500000,
            r0_in=50000, r0_out=60000)


class Independent(unittest.TestCase):
    def setUp(self):
        self.selected = obs.shortlist([STOCK])

    def test_no_fuzzy_join(self):
        result = obs.match(self.selected, tencent(), {"sz600100":FLOW}, T)
        self.assertIsNone(result["rows"][0]["flow"])
        flow = obs.match(self.selected, tencent(), {"sh600100":FLOW}, T)["rows"][0]["flow"]
        self.assertEqual(flow, dict(buy=2000000, net=1500000, xl=-10000))

    def test_missing_outlier_or_malformed_flow(self):
        for change in [dict(volume=0), dict(trade=10), dict(r1_in="NaN"), dict(r0_out="-")]:
            self.assertIsNone(obs.funds(dict(FLOW, **change), 10.8, 1000000))

    def test_already_touched(self):
        self.assertFalse(obs.match(self.selected, tencent(high="11"), {}, T)["rows"])

    def test_stale_future_or_mismatched_quote(self):
        for quote in [tencent(T-91), tencent(T+1), tencent(price="10.55")]:
            with self.assertRaises(ValueError):
                obs.match(self.selected, quote, {}, T)

    def test_one_flow_no_symbol(self):
        with patch("observation.read", return_value=b'{"trade":"10.80"}'):
            self.assertIn("sh600100", obs.fund_map(["sh600100"]))
            with self.assertRaises(ValueError):
                obs.fund_map(["sh600100","sz000001"])

    def test_flow_down_preserves_quotes(self):
        with patch("observation.time.time", return_value=T), patch("observation.sina", return_value=[STOCK]), \
                patch("observation.read", return_value=tencent().encode("gb18030")), \
                patch("observation.fund_map", side_effect=TimeoutError()):
            self.assertIsNone(obs.near_limits()["rows"][0]["flow"])

    def test_cache_independent(self):
        state = obs.Observation()
        with patch("observation.time.time", return_value=T) as clock, \
                patch("observation.near_limits", side_effect=[{"rows":[]}, TimeoutError()]) as near, \
                patch("observation.sectors", side_effect=[[1],[2]]):
            state.snapshot()
            clock.return_value = T + 12
            self.assertEqual(state.snapshot()["at"], T)
            self.assertEqual(near.call_count, 1)
            clock.return_value = T + 33
            result = state.snapshot()
            self.assertTrue(result["near"]["cached"])
            self.assertEqual(result["near"]["at"], T)
            self.assertFalse(result["sectors"]["cached"])
            self.assertEqual(result["sectors"]["value"], [2])
