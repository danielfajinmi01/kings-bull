"""Transparent, deterministic paper-trading strategies."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D
from typing import List, Optional

from .market import Candle


@dataclass(frozen=True)
class Signal:
    action: str  # "BUY" | "SELL" | "HOLD"
    reason: str


STRATEGY_META = {
    "ema_crossover": {
        "label": "EMA 12/26 Trend",
        "summary": "Buys confirmed EMA 12/26 uptrends above the 50-EMA macro filter with anti-churn deadband; exits on decisive trend breakdown.",
        "min_candles": 26,
    },
    "rsi_reversion": {
        "label": "RSI(14) Mean Reversion",
        "summary": "Buys confirmed oversold bounces (RSI < 32 turning up on a green bar) and takes profit on stretched overbought rallies.",
        "min_candles": 20,
    },
    "donchian_breakout": {
        "label": "Donchian 20/10 Breakout",
        "summary": "Buys confirmed closed-candle breakouts above the 20-bar high in an uptrend and exits on a 10-bar low breakdown.",
        "min_candles": 22,
    },
    "buy_hold": {
        "label": "Buy & Hold Benchmark",
        "summary": "Buys once on startup with the same allocation and fee model so you can measure true strategy edge.",
        "min_candles": 1,
    },
}


def compute_ema(values: List[D], period: int) -> List[D]:
    if len(values) < period:
        return []
    k = D(2) / D(period + 1)
    one_minus_k = D(1) - k
    seed = sum(values[:period], D(0)) / D(period)
    out = [seed]
    for v in values[period:]:
        out.append(v * k + out[-1] * one_minus_k)
    return out


def compute_atr(candles: List[Candle], period: int = 14) -> List[D]:
    if len(candles) <= period:
        return []
    trs: List[D] = []
    for i in range(1, len(candles)):
        prev_close = candles[i - 1].close
        c = candles[i]
        tr = max(
            c.high - c.low,
            abs(c.high - prev_close),
            abs(c.low - prev_close),
        )
        trs.append(tr)
    avg_tr = sum(trs[:period], D(0)) / D(period)
    out = [avg_tr]
    p_minus_1 = D(period - 1)
    p = D(period)
    for tr in trs[period:]:
        avg_tr = (avg_tr * p_minus_1 + tr) / p
        out.append(avg_tr)
    return out


def compute_adx(candles: List[Candle], period: int = 14) -> List[D]:
    """Wilder's Average Directional Index (0-100): measures trend strength vs. sideways chop."""
    if len(candles) <= period * 2:
        return []
    trs: List[D] = []
    plus_dms: List[D] = []
    minus_dms: List[D] = []
    for i in range(1, len(candles)):
        prev = candles[i - 1]
        cur = candles[i]
        tr = max(
            cur.high - cur.low,
            abs(cur.high - prev.close),
            abs(cur.low - prev.close),
        )
        up_move = cur.high - prev.high
        down_move = prev.low - cur.low
        plus_dm = up_move if (up_move > down_move and up_move > 0) else D(0)
        minus_dm = down_move if (down_move > up_move and down_move > 0) else D(0)
        trs.append(tr)
        plus_dms.append(plus_dm)
        minus_dms.append(minus_dm)

    sm_tr = sum(trs[:period], D(0))
    sm_plus = sum(plus_dms[:period], D(0))
    sm_minus = sum(minus_dms[:period], D(0))

    dxs: List[D] = []
    p = D(period)
    for i in range(period, len(trs)):
        if i > period:
            sm_tr = sm_tr - (sm_tr / p) + trs[i]
            sm_plus = sm_plus - (sm_plus / p) + plus_dms[i]
            sm_minus = sm_minus - (sm_minus / p) + minus_dms[i]
        if sm_tr <= 0:
            dxs.append(D(0))
            continue
        plus_di = (sm_plus / sm_tr) * D("100")
        minus_di = (sm_minus / sm_tr) * D("100")
        denom = plus_di + minus_di
        dxs.append((abs(plus_di - minus_di) / denom) * D("100") if denom > 0 else D(0))

    if len(dxs) < period:
        return []
    adx = sum(dxs[:period], D(0)) / p
    out = [adx]
    p_minus_1 = D(period - 1)
    for dx in dxs[period:]:
        adx = (adx * p_minus_1 + dx) / p
        out.append(adx)
    return out


def compute_rsi(closes: List[D], period: int = 14) -> List[D]:
    if len(closes) <= period:
        return []
    gains: List[D] = []
    losses: List[D] = []
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gains.append(delta if delta > 0 else D(0))
        losses.append(-delta if delta < 0 else D(0))

    avg_gain = sum(gains[:period], D(0)) / D(period)
    avg_loss = sum(losses[:period], D(0)) / D(period)

    def to_rsi(ag: D, al: D) -> D:
        if al == 0:
            return D("100") if ag > 0 else D("50")
        rs = ag / al
        return D("100") - (D("100") / (D(1) + rs))

    out = [to_rsi(avg_gain, avg_loss)]
    p_minus_1 = D(period - 1)
    p = D(period)
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * p_minus_1 + gains[i]) / p
        avg_loss = (avg_loss * p_minus_1 + losses[i]) / p
        out.append(to_rsi(avg_gain, avg_loss))
    return out


def _fmt(val: D, places: str = "0.01") -> str:
    return str(val.quantize(D(places)))


def _btc_leader_block_reason(
    strategy: str,
    product: str,
    btc_candles: Optional[List[Candle]],
) -> Optional[str]:
    """Pause altcoin entries when Bitcoin (market leader) is bearish or below its macro trend."""
    if not btc_candles or product == "BTC-USD" or len(btc_candles) < 28:
        return None
    btc_closes = [c.close for c in btc_candles]
    fast = compute_ema(btc_closes, 12)
    slow = compute_ema(btc_closes, 26)
    if len(fast) < 2 or len(slow) < 2 or slow[-1] <= 0:
        return None
    f_now, f_prev = fast[-1], fast[-2]
    s_now = slow[-1]
    spread_pct = ((f_now - s_now) / s_now) * D("100")
    btc_close = btc_closes[-1]
    btc_macro = compute_ema(btc_closes, 100) if len(btc_closes) >= 105 else []

    if btc_macro:
        m_now = btc_macro[-1]
        if strategy == "donchian_breakout" and btc_close <= m_now:
            return f"BTC leader below EMA100 ({_fmt(btc_close)} <= {_fmt(m_now)}); skipping {product} breakout"
        if strategy == "ema_crossover" and f_now < s_now:
            return f"BTC leader bearish ({_fmt(spread_pct)}% EMA spread); skipping {product} trend"
        if strategy == "rsi_reversion" and btc_close < m_now * D("0.98"):
            return f"BTC leader below macro trend ({_fmt(btc_close)} < EMA100 {_fmt(m_now)}); pausing {product} dip buy"

    # Sharp BTC selloff blocks all altcoin entries including dip buys
    if spread_pct <= D("-0.90") and f_now < f_prev and btc_close < s_now * D("0.99"):
        return f"BTC leader selloff ({_fmt(spread_pct)}% EMA spread); pausing {product} BUY"

    # Moderate BTC downtrend blocks altcoin trend & breakout chases
    if (
        strategy in ("ema_crossover", "donchian_breakout")
        and spread_pct <= D("-0.35")
        and f_now < f_prev
        and btc_close < s_now
    ):
        return f"BTC leader bearish ({_fmt(spread_pct)}% EMA spread); skipping {product} entry"

    return None


def evaluate_strategy(
    strategy: str,
    candles: List[Candle],
    has_position: bool,
    live_price: D,
    product: str = "BTC-USD",
    btc_candles: Optional[List[Candle]] = None,
) -> Signal:
    if strategy == "buy_hold":
        if not has_position:
            return Signal("BUY", f"Initial benchmark entry at live price {_fmt(live_price)}")
        return Signal("HOLD", f"Holding benchmark position (live {_fmt(live_price)})")

    meta = STRATEGY_META.get(strategy)
    if not meta:
        return Signal("HOLD", f"Unknown strategy: {strategy}")

    if len(candles) < meta["min_candles"]:
        return Signal(
            "HOLD",
            f"Warming up candles ({len(candles)}/{meta['min_candles']})",
        )

    if not has_position:
        btc_block = _btc_leader_block_reason(strategy, product, btc_candles)
        if btc_block:
            return Signal("HOLD", btc_block)

    closes = [c.close for c in candles]
    latest = candles[-1]
    macro_period = 100 if len(closes) >= 105 else (50 if len(closes) >= 55 else 0)
    macro_ema = compute_ema(closes, macro_period) if macro_period else []
    adx_series = compute_adx(candles, 14)
    adx_now = adx_series[-1] if adx_series else None

    if strategy == "ema_crossover":
        fast = compute_ema(closes, 12)
        slow = compute_ema(closes, 26)
        if len(fast) < 2 or len(slow) < 2:
            return Signal("HOLD", "Warming up EMA 12/26")
        f_now, f_prev = fast[-1], fast[-2]
        s_now = slow[-1]
        spread_pct = ((f_now - s_now) / s_now) * D("100") if s_now > 0 else D(0)
        rising = f_now > f_prev

        # Triple-EMA macro stack: EMA12 > EMA26 > EMA100 and close > EMA100
        above_macro = (
            True
            if not macro_ema
            else (s_now > macro_ema[-1] and latest.close > macro_ema[-1])
        )
        # On full 100-bar macro stack, triple-EMA alignment already confirms trend;
        # keep ADX >= 18 chop filter on shorter history windows.
        trending_regime = (
            True
            if (macro_period == 100 or adx_now is None)
            else adx_now >= D("18")
        )

        if not has_position:
            if (
                spread_pct >= D("0.30")
                and rising
                and latest.close >= f_now
                and above_macro
                and trending_regime
            ):
                macro_note = f", >EMA{macro_period}" if macro_period else ""
                adx_note = f", ADX {_fmt(adx_now, '0.1')}" if adx_now is not None else ""
                return Signal(
                    "BUY",
                    f"Confirmed uptrend: EMA12 {_fmt(f_now)} > EMA26 {_fmt(s_now)} (+{_fmt(spread_pct)}% & rising{macro_note}{adx_note})",
                )
            if not above_macro and macro_ema:
                return Signal(
                    "HOLD",
                    f"Macro filter flat: EMA26 {_fmt(s_now)} / close {_fmt(latest.close)} vs EMA{macro_period} {_fmt(macro_ema[-1])}",
                )
            if not trending_regime and adx_now is not None:
                return Signal(
                    "HOLD",
                    f"Sideways chop filter: ADX {_fmt(adx_now, '0.1')} < 18 (EMA spread {_fmt(spread_pct)}%)",
                )
            return Signal(
                "HOLD",
                f"Waiting for strong uptrend (>=+0.30%): EMA12 {_fmt(f_now)} vs EMA26 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
            )
        else:
            if spread_pct <= D("-0.30") and latest.close < s_now:
                return Signal(
                    "SELL",
                    f"Bearish reversal: EMA12 {_fmt(f_now)} < EMA26 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
                )
            return Signal(
                "HOLD",
                f"Riding trend: EMA12 {_fmt(f_now)} vs EMA26 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
            )

    if strategy == "rsi_reversion":
        rsis = compute_rsi(closes, 14)
        if len(rsis) < 2:
            return Signal("HOLD", "Warming up RSI(14)")
        rsi_now, rsi_prev = rsis[-1], rsis[-2]
        turning_up = rsi_now > rsi_prev
        bullish_bar = latest.close >= latest.open
        fast_ema = compute_ema(closes, 12)
        slow_ema = compute_ema(closes, 26)

        # Full 100-bar macro mode: buy healthy pullbacks (RSI < 44 turning up) ONLY inside
        # a confirmed multi-week uptrend (EMA26 > EMA100) so we never catch bear-market knives.
        if macro_period == 100 and macro_ema and slow_ema and fast_ema:
            m_now = macro_ema[-1]
            in_macro_uptrend = slow_ema[-1] > m_now and latest.close > m_now * D("0.99")
            if not has_position:
                if (
                    in_macro_uptrend
                    and (rsi_prev < D("44") or rsi_now < D("44"))
                    and turning_up
                    and bullish_bar
                ):
                    return Signal(
                        "BUY",
                        f"Uptrend pullback bounce: RSI(14)={_fmt(rsi_now)} up from {_fmt(rsi_prev)} above EMA100 {_fmt(m_now)}",
                    )
                if not in_macro_uptrend:
                    return Signal(
                        "HOLD",
                        f"Macro uptrend gate flat: close {_fmt(latest.close)} / EMA26 {_fmt(slow_ema[-1])} vs EMA100 {_fmt(m_now)}",
                    )
                return Signal(
                    "HOLD",
                    f"Waiting for uptrend dip (RSI < 44 turning up): RSI(14)={_fmt(rsi_now)} (prev {_fmt(rsi_prev)})",
                )
            else:
                if latest.close < m_now * D("0.985") and fast_ema[-1] < m_now:
                    return Signal(
                        "SELL",
                        f"Macro trend exit: close {_fmt(latest.close)} broke below EMA100 {_fmt(m_now)}",
                    )
                if rsi_now >= D("70"):
                    return Signal(
                        "SELL",
                        f"Overbought profit exit: RSI(14)={_fmt(rsi_now)} >= 70",
                    )
                return Signal(
                    "HOLD",
                    f"Holding uptrend pullback: RSI(14)={_fmt(rsi_now)} (exit >= 70)",
                )

        # Short-history fallback (<105 bars)
        deep_crash = (
            bool(macro_ema)
            and latest.close < macro_ema[-1] * D("0.92")
            and (rsi_now - rsi_prev) < D("2.5")
        )
        waterfall_downtrend = (
            adx_now is not None
            and adx_now > D("42")
            and bool(fast_ema)
            and bool(slow_ema)
            and fast_ema[-1] < slow_ema[-1]
            and latest.close < slow_ema[-1]
        )

        if not has_position:
            oversold_zone = rsi_prev < D("32") or rsi_now < D("32")
            if (
                oversold_zone
                and turning_up
                and bullish_bar
                and not deep_crash
                and not waterfall_downtrend
            ):
                return Signal(
                    "BUY",
                    f"Confirmed oversold bounce: RSI(14)={_fmt(rsi_now)} up from {_fmt(rsi_prev)}",
                )
            if waterfall_downtrend and adx_now is not None:
                return Signal(
                    "HOLD",
                    f"Skipping steep downtrend waterfall: ADX {_fmt(adx_now, '0.1')} > 42 (RSI {_fmt(rsi_now)})",
                )
            if deep_crash:
                return Signal(
                    "HOLD",
                    f"Skipping falling knife: RSI(14)={_fmt(rsi_now)} deep below EMA{macro_period}",
                )
            return Signal(
                "HOLD",
                f"Waiting for oversold bounce (<32 turning up): RSI(14)={_fmt(rsi_now)} (prev {_fmt(rsi_prev)})",
            )
        else:
            if rsi_now >= D("68") or (rsi_now >= D("64") and rsi_now < rsi_prev):
                return Signal(
                    "SELL",
                    f"Overbought profit exit: RSI(14)={_fmt(rsi_now)} (prev {_fmt(rsi_prev)})",
                )
            return Signal(
                "HOLD",
                f"Holding reversion: RSI(14)={_fmt(rsi_now)} (exit >= 68)",
            )

    if strategy == "donchian_breakout":
        # Exclude the very last closed bar when forming the prior 20-bar / 10-bar channels
        prior_20 = candles[-21:-1]
        prior_10 = candles[-11:-1]
        high_20 = max(c.high for c in prior_20)
        low_10 = min(c.low for c in prior_10)
        above_macro = True if not macro_ema else (latest.close > macro_ema[-1])
        trending_regime = True if (macro_period == 100 or adx_now is None) else adx_now >= D("18")

        # Require volume confirmation on intraday series; on macro 100-bar series allow clean
        # closed breakouts above the 20-bar channel even when volume splits across multi-hour bars.
        prior_vols = [c.volume for c in prior_20]
        avg_vol = sum(prior_vols, D(0)) / D(len(prior_vols)) if prior_vols else D(0)
        has_real_volume = avg_vol > 0 and len(set(prior_vols)) > 1
        vol_ratio = (latest.volume / avg_vol) if avg_vol > 0 else D("1")
        breakout_margin_pct = (
            ((latest.close - high_20) / high_20) * D("100") if high_20 > 0 else D(0)
        )
        volume_confirmed = (
            not has_real_volume
            or macro_period == 100
            or vol_ratio >= D("1.25")
            or (vol_ratio >= D("1.05") and breakout_margin_pct >= D("0.60"))
        )

        if not has_position:
            breakout_level = high_20 * D("1.002")
            if (
                latest.close > breakout_level
                and latest.close >= latest.open
                and above_macro
                and trending_regime
                and volume_confirmed
            ):
                vol_note = f", vol {_fmt(vol_ratio)}x" if has_real_volume else ""
                macro_note = f", >EMA{macro_period}" if macro_period else ""
                return Signal(
                    "BUY",
                    f"Confirmed close breakout above 20-bar high {_fmt(high_20)} (close {_fmt(latest.close)}{vol_note}{macro_note})",
                )
            dist = ((high_20 - live_price) / high_20) * D("100") if high_20 > 0 else D(0)
            if not above_macro and macro_ema:
                return Signal(
                    "HOLD",
                    f"Downtrend filter active: close {_fmt(latest.close)} < EMA{macro_period} {_fmt(macro_ema[-1])}",
                )
            if latest.close > breakout_level and not volume_confirmed:
                return Signal(
                    "HOLD",
                    f"Low-volume breakout skipped: vol {_fmt(vol_ratio)}x < 1.25x avg above {_fmt(high_20)}",
                )
            if not trending_regime and adx_now is not None:
                return Signal(
                    "HOLD",
                    f"Choppy range filter: ADX {_fmt(adx_now, '0.1')} < 18 (20-bar high {_fmt(high_20)})",
                )
            return Signal(
                "HOLD",
                f"Watching 20-bar high {_fmt(high_20)} ({_fmt(dist)}% away)",
            )
        else:
            if latest.close < low_10:
                return Signal(
                    "SELL",
                    f"Breakdown below 10-bar low {_fmt(low_10)} (close {_fmt(latest.close)})",
                )
            return Signal(
                "HOLD",
                f"Holding breakout above 10-bar floor {_fmt(low_10)}",
            )

    return Signal("HOLD", "No action")
