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

    def test_trailing_stop_only_activates_above_breakeven_and_locks_profit(self):
        bot = BotState(
            id="trail-test",
            name="Trail Test",
            strategy="ema_crossover",
            product="BTC-USD",
            timeframe_sec=3600,
            starting_capital=D("10000"),
            allocation_pct=D("0.25"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0.04"),
            take_profit_pct=D("0.15"),
            trailing_stop_pct=D("0.02"),
            cooldown_sec=3600,
        )
        candles = make_candles([100 + i * 2 for i in range(30)])
        t0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        bot, buy_trade = step_bot(bot, make_tick("BTC-USD", "160", spread="0.2"), candles, now=t0)
        self.assertIsNotNone(buy_trade)
        entry = bot.avg_entry_price

        # A small +1.0% uptick must NOT activate the 2% trailing stop (which would lock in a loss!)
        t1 = t0 + timedelta(seconds=30)
        bot, no_sell = step_bot(
            bot, make_tick("BTC-USD", str((entry * D("1.01")).quantize(D("0.01"))), spread="0.2"), candles, now=t1
        )
        self.assertIsNone(no_sell)
        t2 = t1 + timedelta(seconds=30)
        bot, still_holding = step_bot(
            bot, make_tick("BTC-USD", str((entry * D("0.985")).quantize(D("0.01"))), spread="0.2"), candles, now=t2
        )
        self.assertIsNone(still_holding)
        self.assertGreater(bot.base_qty, D("0"))

        # Rally +4.0% (well past 2% trail + 0.6% round-trip cost + 0.4% buffer = +3.0%)
        t3 = t2 + timedelta(seconds=30)
        peak_price = (entry * D("1.04")).quantize(D("0.01"))
        bot, _ = step_bot(bot, make_tick("BTC-USD", str(peak_price), spread="0.2"), candles, now=t3)
        self.assertGreater(bot.base_qty, D("0"))

        # Pullback 2.2% from peak -> trailing stop triggers and MUST realize net profit
        t4 = t3 + timedelta(seconds=30)
        pullback = (peak_price * D("0.978")).quantize(D("0.01"))
        bot, sell_trade = step_bot(bot, make_tick("BTC-USD", str(pullback), spread="0.2"), candles, now=t4)
        self.assertIsNotNone(sell_trade)
        self.assertIn("Trailing profit stop", sell_trade.reason)
        self.assertGreater(sell_trade.realized_pnl, D("0"))
        self.assertEqual(bot.wins, 1)

        # Immediate next poll (10s later on same candle) MUST be blocked by post-exit cooldown
        t5 = t4 + timedelta(seconds=10)
        bot, blocked = step_bot(bot, make_tick("BTC-USD", str(pullback), spread="0.2"), candles, now=t5)
        self.assertIsNone(blocked)
        self.assertEqual(bot.last_signal, "COOLDOWN")

    def test_take_profit_prevents_immediate_same_candle_reentry(self):
        bot = BotState(
            id="tp-cd-test",
            name="TP Cooldown",
            strategy="ema_crossover",
            product="ETH-USD",
            timeframe_sec=900,
            starting_capital=D("10000"),
            allocation_pct=D("0.25"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0.03"),
            take_profit_pct=D("0.04"),
            cooldown_sec=900,
        )
        candles = make_candles([1000 + i * 5 for i in range(30)])
        t0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        bot, buy_trade = step_bot(bot, make_tick("ETH-USD", "1150", spread="0.5"), candles, now=t0)
        self.assertIsNotNone(buy_trade)

        t1 = t0 + timedelta(minutes=2)
        bot, sell_trade = step_bot(bot, make_tick("ETH-USD", "1210", spread="0.5"), candles, now=t1)
        self.assertIsNotNone(sell_trade)
        self.assertIn("Take-profit", sell_trade.reason)

        # 10s later on the same candle: must NOT re-enter immediately
        t2 = t1 + timedelta(seconds=10)
        bot, reentry = step_bot(bot, make_tick("ETH-USD", "1210", spread="0.5"), candles, now=t2)
        self.assertIsNone(reentry)
        self.assertEqual(bot.last_signal, "COOLDOWN")

    def test_strategies_filter_chop_falling_knives_and_wick_fakeouts(self):
        # 1. EMA crossover ignores tiny +0.06% sideways noise
        chop = make_candles([100] * 25 + [100.05, 100.08, 100.10, 100.12, 100.14])
        sig_ema = evaluate_strategy("ema_crossover", chop, has_position=False, live_price=D("100.14"))
        self.assertEqual(sig_ema.action, "HOLD")

        # 2. RSI reversion refuses to buy a falling knife even when RSI < 25
        falling = make_candles([100 - i * 3 for i in range(25)])
        sig_rsi = evaluate_strategy("rsi_reversion", falling, has_position=False, live_price=D("28"))
        self.assertEqual(sig_rsi.action, "HOLD")

        # 3. Donchian breakout ignores intrabar live_price wick poke when closed candle didn't break out
        flat = make_candles([50] * 25)
        sig_don = evaluate_strategy("donchian_breakout", flat, has_position=False, live_price=D("51"))
        self.assertEqual(sig_don.action, "HOLD")

    def test_legacy_default_bots_auto_upgrade_preserving_state(self):
        from bot.engine import upgrade_legacy_default_bot

        # 1. Legacy v1 (5m / 900s) built-in BTC bot upgrades to 6h (21600s / 43200s)
        legacy_btc = BotState(
            id="btc-ema-trend",
            name="BTC Trend Rider",
            strategy="ema_crossover",
            product="BTC-USD",
            timeframe_sec=300,
            cooldown_sec=900,
            cash=D("7431.46"),
            base_qty=D("0.052834"),
            avg_entry_price=D("47200.41"),
            losses=3,
        )
        changed = upgrade_legacy_default_bot(legacy_btc)
        self.assertTrue(changed)
        self.assertEqual(legacy_btc.timeframe_sec, 21600)
        self.assertEqual(legacy_btc.cooldown_sec, 43200)
        self.assertEqual(legacy_btc.trailing_stop_pct, D("0.0"))
        self.assertEqual(legacy_btc.cash, D("7431.46"))
        self.assertEqual(legacy_btc.base_qty, D("0.052834"))
        self.assertEqual(legacy_btc.losses, 3)

        # 2. Legacy v2 (15m / 1800s) built-in ETH bot also upgrades to 6h cleanly
        legacy_eth = BotState(
            id="eth-rsi-reversion",
            name="ETH RSI Sniper",
            strategy="rsi_reversion",
            product="ETH-USD",
            timeframe_sec=900,
            cooldown_sec=1800,
            cash=D("10123.48"),
            wins=4,
        )
        self.assertTrue(upgrade_legacy_default_bot(legacy_eth))
        self.assertEqual(legacy_eth.timeframe_sec, 21600)
        self.assertEqual(legacy_eth.stop_loss_pct, D("0.06"))
        self.assertEqual(legacy_eth.take_profit_pct, D("0.15"))
        self.assertEqual(legacy_eth.cash, D("10123.48"))
        self.assertEqual(legacy_eth.wins, 4)

        # 3. Custom user bot on 5m must NOT be touched
        custom_5m = BotState(
            id="my-custom-scalper",
            name="Custom",
            strategy="ema_crossover",
            product="BTC-USD",
            timeframe_sec=300,
            cooldown_sec=900,
        )
        self.assertFalse(upgrade_legacy_default_bot(custom_5m))
        self.assertEqual(custom_5m.timeframe_sec, 300)

    def test_backtest_compare_strategies_runs_cleanly(self):
        from bot.backtest import compare_strategies, format_report

        # Synthetic 100-bar series: base, steady rally, dip, and recovery
        closes = (
            [100 + (i % 3) * 0.2 for i in range(40)]
            + [101 + i * 1.2 for i in range(30)]
            + [136 - i * 0.8 for i in range(15)]
            + [124 + i * 1.0 for i in range(15)]
        )
        candles = make_candles(closes)
        results = compare_strategies("BTC-USD", candles, granularity=3600)
        self.assertEqual(len(results), 4)
        report = format_report(results, "BTC-USD", 3600)
        self.assertIn("BTC Trend Rider", report)
        self.assertIn("BTC Buy & Hold", report)

    def test_donchian_volume_confirmation_filters_low_volume_fakeouts(self):
        # 25 bars with varying normal volumes (~100-140) and a breakout bar
        base = []
        for i in range(25):
            px = D("60") + D(str((i % 3) * 0.05))
            vol = D(str(100 + (i % 5) * 10))
            base.append(
                Candle(
                    ts=1700000000 + i * 3600,
                    low=px * D("0.995"),
                    high=px * D("1.003"),
                    open=px,
                    close=px,
                    volume=vol,
                )
            )

        # Weak volume (60 vs ~120 avg = 0.5x) small breakout (+0.3%) -> must be skipped
        low_vol_bar = Candle(
            ts=1700000000 + 25 * 3600,
            low=D("60.1"),
            high=D("60.6"),
            open=D("60.15"),
            close=D("60.50"),
            volume=D("60"),
        )
        sig_weak = evaluate_strategy(
            "donchian_breakout", base + [low_vol_bar], has_position=False, live_price=D("60.50")
        )
        self.assertEqual(sig_weak.action, "HOLD")
        self.assertIn("Low-volume breakout", sig_weak.reason)

        # Strong volume (240 vs ~120 avg = 2.0x) breakout -> must BUY
        high_vol_bar = Candle(
            ts=1700000000 + 25 * 3600,
            low=D("60.1"),
            high=D("60.6"),
            open=D("60.15"),
            close=D("60.50"),
            volume=D("240"),
        )
        sig_strong = evaluate_strategy(
            "donchian_breakout", base + [high_vol_bar], has_position=False, live_price=D("60.50")
        )
        self.assertEqual(sig_strong.action, "BUY")
        self.assertIn("vol", sig_strong.reason)

    def test_btc_leader_filter_blocks_altcoin_entries_when_btc_dumps(self):
        # SOL breaking out cleanly while BTC is in a steep downtrend
        sol_candles = make_candles([50] * 21 + [55])
        btc_dump = make_candles([50000 - i * 250 for i in range(32)])

        sig_blocked = evaluate_strategy(
            "donchian_breakout",
            sol_candles,
            has_position=False,
            live_price=D("55"),
            product="SOL-USD",
            btc_candles=btc_dump,
        )
        self.assertEqual(sig_blocked.action, "HOLD")
        self.assertIn("BTC leader", sig_blocked.reason)

        # Healthy rising BTC allows SOL breakout
        btc_up = make_candles([45000 + i * 200 for i in range(32)])
        sig_ok = evaluate_strategy(
            "donchian_breakout",
            sol_candles,
            has_position=False,
            live_price=D("55"),
            product="SOL-USD",
            btc_candles=btc_up,
        )
        self.assertEqual(sig_ok.action, "BUY")

    def test_atr_volatility_aware_stops_scale_within_safe_bounds(self):
        from bot.engine import _effective_risk_levels

        bot = BotState(
            id="atr-test",
            name="ATR Test",
            strategy="donchian_breakout",
            product="SOL-USD",
            stop_loss_pct=D("0.04"),
            take_profit_pct=D("0.10"),
            trailing_stop_pct=D("0.03"),
            avg_entry_price=D("100"),
        )
        # High-volatility 60-bar candles (~3% bar range) -> widens SL up to cap
        wild = [
            Candle(
                ts=1700000000 + i * 3600,
                low=D("98.5"),
                high=D("101.5"),
                open=D("100"),
                close=D("100"),
                volume=D("100"),
            )
            for i in range(60)
        ]
        sl_w, tp_w, tr_w, scaled_w = _effective_risk_levels(bot, wild)
        self.assertTrue(scaled_w)
        self.assertGreater(sl_w, bot.stop_loss_pct)
        self.assertLessEqual(sl_w, bot.stop_loss_pct * D("1.40"))
        self.assertGreaterEqual(tp_w, sl_w * D("1.6"))
        self.assertGreater(tr_w, bot.trailing_stop_pct)

        # Calm 60-bar candles (~0.2% bar range) -> tightens down to lower clamp
        calm = [
            Candle(
                ts=1700000000 + i * 3600,
                low=D("99.9"),
                high=D("100.1"),
                open=D("100"),
                close=D("100"),
                volume=D("100"),
            )
            for i in range(60)
        ]
        sl_c, tp_c, tr_c, scaled_c = _effective_risk_levels(bot, calm)
        self.assertTrue(scaled_c)
        self.assertEqual(sl_c, bot.stop_loss_pct * D("0.85"))
        self.assertLess(sl_c, sl_w)
        self.assertLess(tr_c, tr_w)

    def test_historical_analog_filter_scores_positive_and_blocks_negative_patterns(self):
        from bot.analogs import evaluate_historical_analogs

        # 1. Consistently rising trend -> past analogs all gained -> allow_entry=True
        bull_candles = make_candles([100 + i * 0.8 for i in range(110)])
        res_bull = evaluate_historical_analogs(bull_candles)
        self.assertTrue(res_bull.active)
        self.assertTrue(res_bull.allow_entry)
        self.assertGreater(res_bull.win_rate_pct, D("80"))
        self.assertGreater(res_bull.median_return_pct, D("0"))

        # 2. Repeating bull-trap spikes (sharp pop followed by 6-bar dump) -> blocks entry!
        trap_closes = []
        base = 100.0
        for cycle in range(12):
            # flat base, sharp 2-bar spike, then 6-bar selloff
            trap_closes.extend([base, base, base + 0.5, base + 2.5, base + 4.0])
            trap_closes.extend([base + 2.5, base + 1.0, base - 0.5, base - 1.5, base - 2.0, base - 2.5])
        # End right at the top of another spike (just like every prior trap!)
        trap_closes.extend([base, base, base + 0.5, base + 2.5, base + 4.0])
        trap_candles = make_candles(trap_closes)
        res_trap = evaluate_historical_analogs(trap_candles)
        self.assertTrue(res_trap.active)
        self.assertFalse(res_trap.allow_entry)
        self.assertLess(res_trap.median_return_pct, D("0"))

        # 3. End-to-end step_bot verification: positive analog tags BUY reason
        t0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
        bot_ok = BotState(
            id="analog-ok",
            name="Analog OK",
            strategy="ema_crossover",
            product="BTC-USD",
            timeframe_sec=3600,
        )
        bot_ok, trade_ok = step_bot(bot_ok, make_tick("BTC-USD", "188", spread="0.2"), bull_candles, now=t0)
        self.assertIsNotNone(trade_ok)
        self.assertIn("Analog", trade_ok.reason)

        # 4. End-to-end ADX chop filter blocks oscillating range breakout on <105-bar series
        bot_chop = BotState(
            id="chop-trap",
            name="Chop Trap",
            strategy="donchian_breakout",
            product="SOL-USD",
            timeframe_sec=3600,
        )
        short_trap = trap_candles[-65:-1] + [
            Candle(
                ts=trap_candles[-1].ts,
                low=D("103.0"),
                high=D("105.0"),
                open=D("103.2"),
                close=D("104.8"),
                volume=D("10"),
            )
        ]
        bot_chop, chop_blocked = step_bot(
            bot_chop, make_tick("SOL-USD", "104.8", spread="0.1"), short_trap, now=t0
        )
        self.assertIsNone(chop_blocked)
        self.assertIn("ADX", bot_chop.last_reason)

        # 5. End-to-end Analog gate blocks 1h BUY on a repeating bull-trap pattern
        trap_break = trap_candles[:-1] + [
            Candle(
                ts=trap_candles[-1].ts,
                low=D("103.0"),
                high=D("105.0"),
                open=D("103.2"),
                close=D("104.8"),
                volume=D("10"),
            )
        ]
        bot_trap = BotState(
            id="analog-trap",
            name="Analog Trap",
            strategy="donchian_breakout",
            product="SOL-USD",
            timeframe_sec=3600,
        )
        bot_trap, trade_blocked = step_bot(
            bot_trap, make_tick("SOL-USD", "104.8", spread="0.1"), trap_break, now=t0
        )
        self.assertIsNone(trade_blocked)
        self.assertEqual(bot_trap.last_signal, "HOLD")
        self.assertIn("Analog filter skipped BUY", bot_trap.last_reason)

        # 6. On macro >=6h timeframes, Analogs run in shadow/telemetry mode (tag reason, do not block)
        bot_6h = BotState(
            id="analog-6h-shadow",
            name="Analog 6h",
            strategy="donchian_breakout",
            product="SOL-USD",
            timeframe_sec=21600,
        )
        bot_6h, trade_6h = step_bot(
            bot_6h, make_tick("SOL-USD", "104.8", spread="0.1"), trap_break, now=t0
        )
        self.assertIsNotNone(trade_6h)
        self.assertIn("Analog", trade_6h.reason)

    def test_backtest_respects_btc_leader_and_research_windows(self):
        from bot.backtest import run_backtest
        from bot.research import download, evaluate, metrics

        # Build 460 hourly bars: flat base then SOL breakout while BTC dumps vs rallies
        sol_bars = []
        btc_dump = []
        btc_rally = []
        for i in range(460):
            ts = 1700000000 + i * 3600
            sol_px = D("50") if i < 300 else D("50") + D(str((i - 299) * 0.6))
            sol_bars.append(
                Candle(
                    ts=ts,
                    low=sol_px * D("0.995"),
                    high=sol_px * D("1.005"),
                    open=sol_px,
                    close=sol_px,
                    volume=D("10"),
                )
            )
            dump_px = D("60000") - D(str(i * 40))
            btc_dump.append(
                Candle(
                    ts=ts,
                    low=dump_px * D("0.995"),
                    high=dump_px * D("1.005"),
                    open=dump_px,
                    close=dump_px,
                    volume=D("10"),
                )
            )
            rally_px = D("40000") + D(str(i * 40))
            btc_rally.append(
                Candle(
                    ts=ts,
                    low=rally_px * D("0.995"),
                    high=rally_px * D("1.005"),
                    open=rally_px,
                    close=rally_px,
                    volume=D("10"),
                )
            )

        sol_bot = BotState(
            id="sol-research-test",
            name="SOL Test",
            strategy="donchian_breakout",
            product="SOL-USD",
            timeframe_sec=3600,
        )
        res_blocked = run_backtest(sol_bot, sol_bars, warmup=250, btc_candles=btc_dump)
        res_allowed = run_backtest(sol_bot, sol_bars, warmup=250, btc_candles=btc_rally)
        self.assertEqual(len(res_blocked.trades), 0)
        self.assertGreater(len(res_allowed.trades), 0)

        # Multi-window evaluate across 2 windows (each >= 100 bars after 250 warmup)
        window_results = evaluate(sol_bot, sol_bars, windows=2, btc_candles=btc_rally)
        self.assertEqual(len(window_results), 2)
        self.assertIn("%", metrics(window_results[0]))

        # Download retries transient error once and drops malformed OHLC candle
        class FlakyFeed:
            def __init__(self):
                self.calls = 0

            def _get_json(self, path, params):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("HTTP 429 rate limit")
                # Return one valid candle and one invalid candle (low > high)
                return [
                    [1700000000, 99, 101, 100, 100.5, 50],
                    [1700003600, 105, 95, 100, 100, 50],
                ]

        from unittest.mock import patch

        with patch("bot.research.time.sleep", return_value=None):
            downloaded = download(FlakyFeed(), "BTC-USD", gran=3600, days=1, max_retries=2)
        self.assertEqual(len(downloaded), 1)
        self.assertEqual(downloaded[0].ts, 1700000000)


class TestTelegramAlerts(unittest.TestCase):
    def test_disabled_notifier_is_noop(self):
        from bot.alerts import TelegramNotifier

        notifier = TelegramNotifier()
        self.assertFalse(notifier.enabled)
        self.assertFalse(notifier.send_text("hello"))
        self.assertFalse(notifier.notify_error("cycle", "boom"))

    def test_format_buy_and_sell_escapes_html(self):
        from bot.alerts import format_trade_message
        from bot.engine import TradeFill

        bot = BotState(
            id="b1",
            name="Alpha <Pro> & Co",
            strategy="ema_crossover",
            product="BTC-USD",
            equity=D("10123.45"),
            net_return_pct=D("1.23"),
            wins=3,
            losses=1,
        )
        buy = TradeFill(
            id="t1",
            bot_id=bot.id,
            bot_name=bot.name,
            product="BTC-USD",
            side="buy",
            qty=D("0.025"),
            quote_amount=D("2500"),
            price=D("99900.5"),
            mid_price=D("99900"),
            fee=D("6.25"),
            slippage=D("1.25"),
            realized_pnl=None,
            reason="EMA12 > EMA26 & RSI < 70",
            executed_at="2026-12-27T12:00:00+00:00",
        )
        msg_buy = format_trade_message(bot, buy)
        self.assertIn("BUY BTC-USD", msg_buy)
        self.assertIn("Alpha &lt;Pro&gt; &amp; Co", msg_buy)
        self.assertIn("EMA12 &gt; EMA26 &amp; RSI &lt; 70", msg_buy)
        self.assertIn("$99,900.50", msg_buy)

        sell = TradeFill(
            id="t2",
            bot_id=bot.id,
            bot_name=bot.name,
            product="BTC-USD",
            side="sell",
            qty=D("0.025"),
            quote_amount=D("2623.45"),
            price=D("105200.0"),
            mid_price=D("105200.0"),
            fee=D("6.55"),
            slippage=D("1.30"),
            realized_pnl=D("123.45"),
            reason="Take-profit hit",
            executed_at="2026-12-28T12:00:00+00:00",
        )
        msg_sell = format_trade_message(bot, sell)
        self.assertIn("SELL BTC-USD", msg_sell)
        self.assertIn("+$123.45", msg_sell)
        self.assertIn("3W / 1L", msg_sell)

    def test_error_throttling_and_token_scrubbing(self):
        from unittest.mock import patch
        from bot.alerts import TelegramNotifier

        sent = []
        notifier = TelegramNotifier(sender=lambda text: (sent.append(text), True)[1])
        self.assertTrue(notifier.notify_error("cycle", "err 1", background=False))
        self.assertFalse(notifier.notify_error("cycle", "err 2", background=False))
        self.assertEqual(len(sent), 1)
        self.assertIn("err 1", sent[0])

        # Verify token never leaks into last_error
        secret = "123456:TOP_SECRET_TOKEN"
        real_notifier = TelegramNotifier(bot_token=secret, chat_id="999")
        with patch(
            "bot.alerts.urlopen",
            side_effect=RuntimeError(f"failed https://api.telegram.org/bot{secret}/sendMessage"),
        ):
            ok = real_notifier.send_text("test", background=False)
        self.assertFalse(ok)
        self.assertIsNotNone(real_notifier.last_error)
        self.assertNotIn(secret, real_notifier.last_error)
        self.assertIn("***", real_notifier.last_error)

    def test_bot_runner_sends_trade_and_circuit_breaker_alerts(self):
        from datetime import datetime, timezone
        from pathlib import Path
        import tempfile
        from bot.alerts import TelegramNotifier
        from bot.server import BotRunner
        from bot.storage import PaperStore, SupabaseSync

        sent = []
        notifier = TelegramNotifier(sender=lambda text: (sent.append(text), True)[1])

        class StaticFeed:
            def __init__(self, px: str):
                self.px = D(px)

            def fetch_tick(self, product: str):
                return Tick(
                    product=product,
                    price=self.px,
                    bid=self.px,
                    ask=self.px,
                    open_24h=None,
                    change_24h_pct=None,
                    volume_24h=None,
                    updated_at=datetime.now(timezone.utc).isoformat(),
                )

            def fetch_closed_candles(self, product: str, granularity: int = 21600, limit: int = 250):
                return []

        with tempfile.TemporaryDirectory() as tmp:
            store = PaperStore(db_path=Path(tmp) / "t.db", supabase=SupabaseSync("", ""))
            bot = BotState(
                id="cb-test",
                name="CB Test",
                strategy="ema_crossover",
                product="BTC-USD",
                timeframe_sec=21600,
                starting_capital=D("10000"),
                cash=D("5000"),
                base_qty=D("0.1"),
                avg_entry_price=D("50000"),
                equity=D("10000"),
                peak_equity=D("10000"),
                day_start_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                day_start_equity=D("10000"),
                max_daily_loss_pct=D("0.05"),
            )
            store.save_bot(bot)
            # Drop BTC to 40,000 -> -10% equity drop trips daily loss circuit breaker & sells position
            runner = BotRunner(
                store=store,
                feed=StaticFeed("40000"),
                notifier=notifier,
            )
            res = runner.run_once()
            self.assertEqual(res["trades_fired"], 1)
            # Wait briefly for daemon alert threads
            import time

            for _ in range(20):
                if len(sent) >= 2:
                    break
                time.sleep(0.02)
            store.close()

        self.assertGreaterEqual(len(sent), 2)
        joined = "\n".join(sent)
        self.assertIn("SELL BTC-USD", joined)
        self.assertIn("CIRCUIT BREAKER", joined)


class TestResearchMonteCarlo(unittest.TestCase):
    def test_monte_carlo_handles_empty_and_is_deterministic(self):
        from bot.research import format_monte_carlo, monte_carlo

        self.assertIsNone(monte_carlo([], 10000.0, iterations=100))
        self.assertIn("not enough closed trades", format_monte_carlo("Empty Bot", None))

        pnls = [150.0, -80.0, 200.0, -50.0, 120.0, -60.0, 90.0, -40.0, 110.0, -70.0]
        a = monte_carlo(pnls, 10000.0, iterations=500, seed=7)
        b = monte_carlo(pnls, 10000.0, iterations=500, seed=7)
        self.assertIsNotNone(a)
        self.assertEqual(a, b)
        self.assertLessEqual(a.ret_p5, a.ret_p50)
        self.assertLessEqual(a.ret_p50, a.ret_p95)
        self.assertLessEqual(a.dd_p50, a.dd_p95)
        self.assertLessEqual(a.dd_p95, a.dd_worst)
        self.assertGreater(a.p_profit_pct, 50.0)
        formatted = format_monte_carlo("Test Bot", a)
        self.assertIn("P(>0)=", formatted)
        self.assertIn("lossStreak95=", formatted)

    def test_monte_carlo_flags_low_sample_and_losing_system(self):
        from bot.research import format_monte_carlo, monte_carlo

        pnls = [-100.0, -80.0, -50.0, 20.0]
        summary = monte_carlo(pnls, 10000.0, iterations=400, seed=1)
        self.assertIsNotNone(summary)
        self.assertLess(summary.p_profit_pct, 5.0)
        self.assertGreater(summary.dd_p95, 0.0)
        self.assertIn("low sample: 4", format_monte_carlo("Small Bot", summary))

    def test_fee_stress_monotonically_increases_fees(self):
        from bot.research import run_fee_stress

        bars = []
        base_ts = 1700000000
        for i in range(300):
            px = D("100") + D(str(i)) * D("0.5")
            bars.append(
                Candle(
                    ts=base_ts + i * 21600,
                    low=px * D("0.99"),
                    high=px * D("1.01"),
                    open=px,
                    close=px,
                    volume=D("100"),
                )
            )
        bot = BotState(
            id="stress-test",
            name="Stress Test",
            strategy="buy_hold",
            product="BTC-USD",
            timeframe_sec=21600,
            stop_loss_pct=D("0"),
            take_profit_pct=D("0"),
            trailing_stop_pct=D("0"),
            max_daily_loss_pct=D("0"),
        )
        out = run_fee_stress(bot, bars)
        self.assertEqual(len(out), 4)
        costs = [r.bot.total_fees + r.bot.total_slippage for _, r in out]
        self.assertGreater(costs[0], D("0"))
        self.assertLess(costs[0], costs[1])
        self.assertLess(costs[1], costs[2])
        self.assertLess(costs[2], costs[3])


class TestSafetyGuards(unittest.TestCase):
    def test_count_consecutive_losses_and_streak_cooldown(self):
        from datetime import datetime, timezone
        from bot.engine import TradeFill, count_consecutive_losses, _execute_sell

        base = [
            TradeFill(
                id="1", bot_id="b", bot_name="B", product="BTC-USD", side="sell",
                qty=D("1"), quote_amount=D("100"), price=D("100"), mid_price=D("100"),
                fee=D("0"), slippage=D("0"), realized_pnl=D("15"), reason="win",
                executed_at="2026-01-01T00:00:00+00:00",
            ),
            TradeFill(
                id="2", bot_id="b", bot_name="B", product="BTC-USD", side="sell",
                qty=D("1"), quote_amount=D("100"), price=D("100"), mid_price=D("100"),
                fee=D("0"), slippage=D("0"), realized_pnl=D("-10"), reason="loss1",
                executed_at="2026-01-02T00:00:00+00:00",
            ),
            TradeFill(
                id="3", bot_id="b", bot_name="B", product="BTC-USD", side="sell",
                qty=D("1"), quote_amount=D("100"), price=D("100"), mid_price=D("100"),
                fee=D("0"), slippage=D("0"), realized_pnl=D("-12"), reason="loss2",
                executed_at="2026-01-03T00:00:00+00:00",
            ),
            # Other bot win must not reset bot "b" streak
            TradeFill(
                id="4", bot_id="other", bot_name="O", product="ETH-USD", side="sell",
                qty=D("1"), quote_amount=D("100"), price=D("100"), mid_price=D("100"),
                fee=D("0"), slippage=D("0"), realized_pnl=D("50"), reason="win",
                executed_at="2026-01-04T00:00:00+00:00",
            ),
        ]
        self.assertEqual(count_consecutive_losses(base, "b"), 2)
        self.assertEqual(count_consecutive_losses(base, "other"), 0)

        now = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
        bot = BotState(
            id="b", name="B", strategy="ema_crossover", product="BTC-USD",
            timeframe_sec=21600, cooldown_sec=43200,
            cash=D("7500"), base_qty=D("0.05"), avg_entry_price=D("50000"),
        )
        tick = Tick(
            product="BTC-USD", price=D("47000"), bid=D("47000"), ask=D("47000"),
            open_24h=None, change_24h_pct=None, volume_24h=None,
            updated_at=now.isoformat(),
        )
        fill = _execute_sell(
            bot, tick, "Stop-loss hit", now, set_cooldown=True, recent_loss_streak=2
        )
        self.assertIsNotNone(fill)
        self.assertIn("Streak guard: 3 losses in a row", fill.reason)
        # 2x 12h cooldown = 24h pause
        self.assertEqual(bot.cooldown_until, "2026-01-06T00:00:00+00:00")

    def test_portfolio_drawdown_guard_pauses_running_bots_only(self):
        from datetime import datetime, timezone
        from pathlib import Path
        import tempfile
        import time
        from bot.alerts import TelegramNotifier
        from bot.server import BotRunner
        from bot.storage import PaperStore, SupabaseSync

        sent = []
        notifier = TelegramNotifier(sender=lambda text: (sent.append(text), True)[1])

        class StaticFeed:
            def __init__(self, prices):
                self.prices = prices

            def fetch_tick(self, product: str):
                px = D(self.prices.get(product, "100"))
                return Tick(
                    product=product, price=px, bid=px, ask=px,
                    open_24h=None, change_24h_pct=None, volume_24h=None,
                    updated_at=datetime.now(timezone.utc).isoformat(),
                )

            def fetch_closed_candles(self, product: str, granularity: int = 21600, limit: int = 250):
                return []

        with tempfile.TemporaryDirectory() as tmp:
            store = PaperStore(db_path=Path(tmp) / "p.db", supabase=SupabaseSync("", ""))
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            b1 = BotState(
                id="b1", name="Active BTC", strategy="ema_crossover", product="BTC-USD",
                timeframe_sec=21600, starting_capital=D("10000"), cash=D("5000"),
                base_qty=D("0.1"), avg_entry_price=D("50000"), equity=D("10000"),
                peak_equity=D("10000"), day_start_utc=today, day_start_equity=D("10000"),
                max_daily_loss_pct=D("0.50"),
            )
            b2 = BotState(
                id="b2", name="Paused ETH", strategy="rsi_reversion", product="ETH-USD",
                timeframe_sec=21600, starting_capital=D("10000"), cash=D("10000"),
                status="paused", equity=D("10000"), peak_equity=D("10000"),
                day_start_utc=today, day_start_equity=D("10000"),
            )
            store.save_bot(b1)
            store.save_bot(b2)
            # BTC crashes from 50k -> 25k: active b1 equity drops ~2500 on 20k combined = -12.5% >= 10%
            runner = BotRunner(
                store=store,
                feed=StaticFeed({"BTC-USD": "25000", "ETH-USD": "1500", "SOL-USD": "60"}),
                notifier=notifier,
                portfolio_max_dd_pct=D("0.10"),
            )
            res = runner.run_once()
            self.assertEqual(res["trades_fired"], 1)
            updated_b1 = store.get_bot("b1")
            updated_b2 = store.get_bot("b2")
            self.assertEqual(updated_b1.status, "circuit_breaker")
            self.assertIn("Portfolio drawdown guard", updated_b1.last_reason)
            self.assertEqual(updated_b1.base_qty, D("0"))
            # Manually paused bot must stay paused
            self.assertEqual(updated_b2.status, "paused")
            for _ in range(20):
                if sent:
                    break
                time.sleep(0.02)
            store.close()
        self.assertTrue(any("Portfolio drawdown guard" in m for m in sent))


class TestExperiments(unittest.TestCase):
    def test_experiment_indicators_produce_valid_outputs(self):
        from bot.experiments import (
            FloatBar,
            bollinger_squeeze_signals,
            resample_daily_ema_bull,
            supertrend_direction,
        )

        bars = []
        base_ts = 1700000000
        for i in range(180):
            px = 100.0 + i * 0.4
            bars.append(FloatBar(base_ts + i * 21600, px * 0.99, px * 1.01, px, px, 100.0))

        daily = resample_daily_ema_bull(bars, period=20)
        self.assertEqual(len(daily), len(bars))
        self.assertFalse(daily[0])
        self.assertTrue(daily[-1])

        st = supertrend_direction(bars, period=10, mult=3.0)
        self.assertEqual(len(st), len(bars))
        self.assertTrue(all(d in (-1, 1) for d in st))
        self.assertEqual(st[-1], 1)

        buys, exits = bollinger_squeeze_signals(bars)
        self.assertEqual(len(buys), len(bars))
        self.assertEqual(len(exits), len(bars))


if __name__ == "__main__":
    unittest.main()
