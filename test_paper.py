import unittest
from decimal import Decimal as D
from paper import H, SLOW, simulate, ALLOCATION, CAPITAL

class TrialTests(unittest.TestCase):
    def fixture(self, n=3):
        return {i*H:(D(100+i),D(100+i)) for i in range(-SLOW, n)}

    def test_next_open_not_signal_close_and_costs(self):
        bars = self.fixture()
        bars[0] = D(200),D(210)
        report = simulate(bars, 0, H)
        self.assertEqual(D(report["ledger"][0]["price"]), D("200.200"))
        self.assertEqual(report["trades"], 1)
        self.assertGreater(D(report["fees_on_simulated_fills_usd"]), 0)
        self.assertEqual(report["net_pnl_usd"], report["matched_buy_hold_net_pnl_usd"])
        self.assertLess(D(report["net_pnl_usd"]), CAPITAL*ALLOCATION*D(".05"))

    def test_no_lookahead(self):
        bars = self.fixture()
        a = simulate(bars,0,H)
        bars[0] = bars[0][0],D(1)
        b = simulate(bars,0,H)
        self.assertEqual(a["ledger"],b["ledger"])
        self.assertGreater(D(b["max_hourly_close_drawdown_pct"]),0)

    def test_missing_bar_fails_closed(self):
        bars = self.fixture()
        del bars[-H]
        with self.assertRaisesRegex(ValueError, "missing hourly"):
            simulate(bars,0,H)

    def test_signal_exit_and_determinism(self):
        bars = self.fixture(25)
        for i in range(25):
            bars[i*H] = D(50),D(50)
        a = simulate(bars,0,25*H)
        self.assertEqual(a,simulate(bars,0,25*H))
        self.assertEqual(a["completed_round_trips"],1)
        self.assertEqual(a["ledger"][1]["side"],"sell")
        self.assertFalse(a["open_position"])

if __name__ == "__main__":
    unittest.main()
