"""Unit tests for the live paper-trading engine, strategies, risk guards, and SQLite store."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
import tempfile
import unittest

from bot.engine import BotState, step_bot
from bot.market import Candle, Tick
from bot.storage import PaperStore
from bot.strategies import evaluate_strategy


def make_tick(product: str, price: str, spread: str = "1") -> Tick:
    p = D(price)
    half = D(spread) / D(2)
    return Tick(
        product=product,
        price=p,
        bid=p - half,
        ask=p + half,
        open_24h=p,
        change_24h_pct=D("0"),
        volume_24h=D("1000"),
        updated_at=datetime.now(timezone.utc).isoformat(),
    )


def make_candles(closes):
    out = []
    for i, c in enumerate(closes):
        val = D(str(c))
        out.append(
            Candle(
                ts=1700000000 + i * 300,
                low=val * D("0.995"),
                high=val * D("1.005"),
                open=val,
                close=val,
                volume=D("10"),
            )
        )
    return out


class BotEngineTests(unittest.TestCase):
    def test_buy_hold_uses_ask_slippage_and_fee_and_liquidation_equity(self):
        bot = BotState(
            id="bh",
            name="Benchmark",
            strategy="buy_hold",
            product="BTC-USD",
            starting_capital=D("10000"),
            allocation_pct=D("0.20"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0"),
            take_profit_pct=D("0"),
            max_daily_loss_pct=D("0"),
        )
        t0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        tick = make_tick("BTC-USD", "50000", spread="10")  # bid=49995, ask=50005
        bot, trade = step_bot(bot, tick, [], now=t0)

        self.assertIsNotNone(trade)
        self.assertEqual(trade.side, "buy")
        self.assertEqual(bot.cash, D("8000"))
        self.assertGreater(bot.base_qty, D("0"))
        self.assertEqual(trade.price, D("50005") * D("1.0005"))
        # Immediately after buying, net liquidation equity MUST be slightly below starting capital due to spread + fees + slippage
        self.assertLess(bot.equity, D("10000"))
        self.assertGreater(bot.total_fees, D("0"))

    def test_stop_loss_exits_and_triggers_cooldown(self):
        bot = BotState(
            id="sl-test",
            name="SL Test",
            strategy="ema_crossover",
            product="BTC-USD",
            starting_capital=D("10000"),
            allocation_pct=D("0.25"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0.02"),
            take_profit_pct=D("0.05"),
            cooldown_sec=600,
        )
        # Rising candles to trigger EMA buy
        candles = make_candles([100 + i * 2 for i in range(30)])
        t0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        bot, buy_trade = step_bot(bot, make_tick("BTC-USD", "160", spread="0.2"), candles, now=t0)
        self.assertIsNotNone(buy_trade)
        self.assertEqual(buy_trade.side, "buy")

        # Price crashes 3% -> stop-loss must trigger immediately
        t1 = t0 + timedelta(seconds=30)
        bot, sell_trade = step_bot(bot, make_tick("BTC-USD", "155", spread="0.2"), candles, now=t1)
        self.assertIsNotNone(sell_trade)
        self.assertEqual(sell_trade.side, "sell")
        self.assertIn("Stop-loss", sell_trade.reason)
        self.assertEqual(bot.base_qty, D("0"))
        self.assertEqual(bot.losses, 1)
        self.assertLess(sell_trade.realized_pnl, D("0"))
        self.assertIsNotNone(bot.cooldown_until)

        # Immediately trying to buy again during cooldown should be blocked
        t2 = t1 + timedelta(seconds=60)
        bot, blocked_trade = step_bot(bot, make_tick("BTC-USD", "162", spread="0.2"), candles, now=t2)
        self.assertIsNone(blocked_trade)
        self.assertEqual(bot.last_signal, "COOLDOWN")

    def test_take_profit_and_win_accounting(self):
        bot = BotState(
            id="tp-test",
            name="TP Test",
            strategy="ema_crossover",
            product="ETH-USD",
            starting_capital=D("10000"),
            allocation_pct=D("0.25"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0.02"),
            take_profit_pct=D("0.04"),
        )
        candles = make_candles([1000 + i * 5 for i in range(30)])
        t0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        bot, buy_trade = step_bot(bot, make_tick("ETH-USD", "1150", spread="0.5"), candles, now=t0)
        self.assertIsNotNone(buy_trade)

        # Rally +5% -> take-profit fires
        t1 = t0 + timedelta(minutes=5)
        bot, sell_trade = step_bot(bot, make_tick("ETH-USD", "1210", spread="0.5"), candles, now=t1)
        self.assertIsNotNone(sell_trade)
        self.assertEqual(sell_trade.side, "sell")
        self.assertIn("Take-profit", sell_trade.reason)
        self.assertEqual(bot.wins, 1)
        self.assertGreater(sell_trade.realized_pnl, D("0"))
        self.assertGreater(bot.equity, D("10000"))

    def test_daily_loss_circuit_breaker_liquidates_and_pauses(self):
        bot = BotState(
            id="cb-test",
            name="Breaker Test",
            strategy="ema_crossover",
            product="SOL-USD",
            starting_capital=D("10000"),
            allocation_pct=D("1.0"),
            fee_rate=D("0.001"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0.20"),
            take_profit_pct=D("0.20"),
            max_daily_loss_pct=D("0.05"),
        )
        candles = make_candles([50 + i for i in range(30)])
        t0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        bot, _ = step_bot(bot, make_tick("SOL-USD", "80", spread="0.1"), candles, now=t0)
        self.assertGreater(bot.base_qty, D("0"))

        # Drop 7% -> daily circuit breaker triggers before 20% SL
        t1 = t0 + timedelta(minutes=1)
        bot, sell_trade = step_bot(bot, make_tick("SOL-USD", "74", spread="0.1"), candles, now=t1)
        self.assertIsNotNone(sell_trade)
        self.assertEqual(bot.status, "circuit_breaker")
        self.assertEqual(bot.base_qty, D("0"))

        # Next UTC day resets circuit breaker back to running
        t2 = datetime(2026, 12, 22, 0, 5, tzinfo=timezone.utc)
        bot, _ = step_bot(bot, make_tick("SOL-USD", "74", spread="0.1"), make_candles([74] * 30), now=t2)
        self.assertEqual(bot.status, "running")

    def test_rsi_and_donchian_signals(self):
        # Sharp selloff then tiny bounce triggers RSI oversold buy
        oversold = make_candles([100 - i * 3 for i in range(20)] + [40, 41])
        sig = evaluate_strategy("rsi_reversion", oversold, has_position=False, live_price=D("41"))
        self.assertEqual(sig.action, "BUY")

        # Donchian breakout above 20-bar flat channel triggers BUY
        flat_then_break = make_candles([50] * 21 + [55])
        sig2 = evaluate_strategy("donchian_breakout", flat_then_break, has_position=False, live_price=D("55"))
        self.assertEqual(sig2.action, "BUY")

    def test_sqlite_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = PaperStore(Path(tmp) / "test.db")
            bots = store.ensure_seeded()
            self.assertEqual(len(bots), 4)
            store.save_tick(make_tick("BTC-USD", "45000"))
            self.assertEqual(len(store.list_ticks()), 1)
            store.save_snapshot(bots[0])
            snaps = store.list_snapshots()
            self.assertEqual(len(snaps[bots[0].id]), 1)
            store.close()

    def test_supabase_hydration_preserves_remote_state_on_stateless_boot(self):
        class FakeSupabase:
            enabled = True
            upserts = []

            def __init__(self, remote_bots):
                self._remote = remote_bots

            def fetch_bots(self):
                return self._remote

            def upsert_bot(self, bot):
                self.upserts.append(bot.id)

        remote_bot = BotState(
            id="remote-btc",
            name="Remote BTC",
            strategy="ema_crossover",
            product="BTC-USD",
            cash=D("12345.67"),
            equity=D("12345.67"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSupabase([remote_bot])
            store = PaperStore(Path(tmp) / "empty.db", supabase=fake)
            loaded = store.ensure_seeded()
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].id, "remote-btc")
            self.assertEqual(loaded[0].cash, D("12345.67"))
            self.assertEqual(fake.upserts, [])
            store.close()

        # On transient Supabase failure (None), must NOT seed/overwrite remote
        with tempfile.TemporaryDirectory() as tmp:
            fake_err = FakeSupabase(None)
            store = PaperStore(Path(tmp) / "empty2.db", supabase=fake_err)
            loaded = store.ensure_seeded()
            self.assertEqual(loaded, [])
            self.assertEqual(fake_err.upserts, [])
            store.close()


if __name__ == "__main__":
    unittest.main()
