"""Exact-Decimal paper-trading execution engine with live risk guardrails."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from typing import Any, Dict, List, Optional, Tuple
import uuid

from .analogs import evaluate_historical_analogs
from .market import Candle, Tick
from .strategies import Signal, compute_atr, evaluate_strategy


def _d(val: Any, default: str = "0") -> D:
    if val is None or val == "":
        return D(default)
    return D(str(val))


def _q(val: D, pattern: str = "0.0001") -> str:
    return str(val.quantize(D(pattern)))


def _utc_now(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return now.astimezone(timezone.utc)


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    cleaned = ts.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(cleaned).astimezone(timezone.utc)
    except ValueError:
        return None


@dataclass
class BotState:
    id: str
    name: str
    strategy: str
    product: str
    timeframe_sec: int = 300
    starting_capital: D = D("10000")
    allocation_pct: D = D("0.25")
    fee_rate: D = D("0.0025")
    slippage_rate: D = D("0.0005")
    stop_loss_pct: D = D("0.02")
    take_profit_pct: D = D("0.04")
    trailing_stop_pct: D = D("0.0")
    max_daily_loss_pct: D = D("0.05")
    cooldown_sec: int = 900
    status: str = "running"  # running | paused | circuit_breaker
    cash: D = D("10000")
    base_qty: D = D("0")
    avg_entry_price: D = D("0")
    highest_since_entry: D = D("0")
    equity: D = D("10000")
    net_pnl: D = D("0")
    net_return_pct: D = D("0")
    peak_equity: D = D("10000")
    max_drawdown_pct: D = D("0")
    day_start_utc: str = ""
    day_start_equity: D = D("10000")
    total_fees: D = D("0")
    total_slippage: D = D("0")
    wins: int = 0
    losses: int = 0
    trades_count: int = 0
    cooldown_until: Optional[str] = None
    last_price: D = D("0")
    last_bid: D = D("0")
    last_ask: D = D("0")
    last_signal: str = "HOLD"
    last_reason: str = "Initializing..."
    created_at: str = field(default_factory=lambda: _utc_now().isoformat())
    updated_at: str = field(default_factory=lambda: _utc_now().isoformat())

    def to_record(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "strategy": self.strategy,
            "product": self.product,
            "timeframe_sec": int(self.timeframe_sec),
            "starting_capital": _q(self.starting_capital, "0.0001"),
            "allocation_pct": _q(self.allocation_pct, "0.0001"),
            "fee_rate": _q(self.fee_rate, "0.000001"),
            "slippage_rate": _q(self.slippage_rate, "0.000001"),
            "stop_loss_pct": _q(self.stop_loss_pct, "0.0001"),
            "take_profit_pct": _q(self.take_profit_pct, "0.0001"),
            "trailing_stop_pct": _q(self.trailing_stop_pct, "0.0001"),
            "max_daily_loss_pct": _q(self.max_daily_loss_pct, "0.0001"),
            "cooldown_sec": int(self.cooldown_sec),
            "status": self.status,
            "cash": _q(self.cash, "0.00000001"),
            "base_qty": _q(self.base_qty, "0.0000000001"),
            "avg_entry_price": _q(self.avg_entry_price, "0.00000001"),
            "highest_since_entry": _q(self.highest_since_entry, "0.00000001"),
            "equity": _q(self.equity, "0.0001"),
            "net_pnl": _q(self.net_pnl, "0.0001"),
            "net_return_pct": _q(self.net_return_pct, "0.0001"),
            "peak_equity": _q(self.peak_equity, "0.0001"),
            "max_drawdown_pct": _q(self.max_drawdown_pct, "0.0001"),
            "day_start_utc": self.day_start_utc,
            "day_start_equity": _q(self.day_start_equity, "0.0001"),
            "total_fees": _q(self.total_fees, "0.000001"),
            "total_slippage": _q(self.total_slippage, "0.000001"),
            "wins": int(self.wins),
            "losses": int(self.losses),
            "trades_count": int(self.trades_count),
            "cooldown_until": self.cooldown_until,
            "last_price": _q(self.last_price, "0.00000001"),
            "last_bid": _q(self.last_bid, "0.00000001"),
            "last_ask": _q(self.last_ask, "0.00000001"),
            "last_signal": self.last_signal,
            "last_reason": self.last_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_record(cls, row: Dict[str, Any]) -> "BotState":
        return cls(
            id=str(row["id"]),
            name=str(row["name"]),
            strategy=str(row["strategy"]),
            product=str(row["product"]),
            timeframe_sec=int(row.get("timeframe_sec", 300)),
            starting_capital=_d(row.get("starting_capital"), "10000"),
            allocation_pct=_d(row.get("allocation_pct"), "0.25"),
            fee_rate=_d(row.get("fee_rate"), "0.0025"),
            slippage_rate=_d(row.get("slippage_rate"), "0.0005"),
            stop_loss_pct=_d(row.get("stop_loss_pct"), "0.02"),
            take_profit_pct=_d(row.get("take_profit_pct"), "0.04"),
            trailing_stop_pct=_d(row.get("trailing_stop_pct"), "0"),
            max_daily_loss_pct=_d(row.get("max_daily_loss_pct"), "0.05"),
            cooldown_sec=int(row.get("cooldown_sec", 900)),
            status=str(row.get("status", "running")),
            cash=_d(row.get("cash"), "10000"),
            base_qty=_d(row.get("base_qty"), "0"),
            avg_entry_price=_d(row.get("avg_entry_price"), "0"),
            highest_since_entry=_d(row.get("highest_since_entry"), "0"),
            equity=_d(row.get("equity"), "10000"),
            net_pnl=_d(row.get("net_pnl"), "0"),
            net_return_pct=_d(row.get("net_return_pct"), "0"),
            peak_equity=_d(row.get("peak_equity"), "10000"),
            max_drawdown_pct=_d(row.get("max_drawdown_pct"), "0"),
            day_start_utc=str(row.get("day_start_utc") or ""),
            day_start_equity=_d(row.get("day_start_equity"), "10000"),
            total_fees=_d(row.get("total_fees"), "0"),
            total_slippage=_d(row.get("total_slippage"), "0"),
            wins=int(row.get("wins", 0)),
            losses=int(row.get("losses", 0)),
            trades_count=int(row.get("trades_count", 0)),
            cooldown_until=row.get("cooldown_until"),
            last_price=_d(row.get("last_price"), "0"),
            last_bid=_d(row.get("last_bid"), "0"),
            last_ask=_d(row.get("last_ask"), "0"),
            last_signal=str(row.get("last_signal", "HOLD")),
            last_reason=str(row.get("last_reason", "")),
            created_at=str(row.get("created_at") or _utc_now().isoformat()),
            updated_at=str(row.get("updated_at") or _utc_now().isoformat()),
        )

    def reset(self, now: Optional[datetime] = None) -> None:
        ts = _utc_now(now)
        self.cash = self.starting_capital
        self.base_qty = D("0")
        self.avg_entry_price = D("0")
        self.highest_since_entry = D("0")
        self.equity = self.starting_capital
        self.net_pnl = D("0")
        self.net_return_pct = D("0")
        self.peak_equity = self.starting_capital
        self.max_drawdown_pct = D("0")
        self.day_start_utc = ts.strftime("%Y-%m-%d")
        self.day_start_equity = self.starting_capital
        self.total_fees = D("0")
        self.total_slippage = D("0")
        self.wins = 0
        self.losses = 0
        self.trades_count = 0
        self.cooldown_until = None
        self.status = "running"
        self.last_signal = "HOLD"
        self.last_reason = "Paper account reset to starting capital"
        self.updated_at = ts.isoformat()


@dataclass
class TradeFill:
    id: str
    bot_id: str
    bot_name: str
    product: str
    side: str
    qty: D
    quote_amount: D
    price: D
    mid_price: D
    fee: D
    slippage: D
    realized_pnl: Optional[D]
    reason: str
    executed_at: str

    def to_record(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "bot_id": self.bot_id,
            "bot_name": self.bot_name,
            "product": self.product,
            "side": self.side,
            "qty": _q(self.qty, "0.0000000001"),
            "quote_amount": _q(self.quote_amount, "0.000001"),
            "price": _q(self.price, "0.00000001"),
            "mid_price": _q(self.mid_price, "0.00000001"),
            "fee": _q(self.fee, "0.000001"),
            "slippage": _q(self.slippage, "0.000001"),
            "realized_pnl": (
                _q(self.realized_pnl, "0.000001")
                if self.realized_pnl is not None
                else None
            ),
            "reason": self.reason,
            "executed_at": self.executed_at,
        }


def _revalue(bot: BotState, tick: Tick) -> None:
    """Compute mark-to-market net liquidation equity at live bid after exit costs."""
    bot.last_price = tick.price
    bot.last_bid = tick.bid
    bot.last_ask = tick.ask
    if bot.base_qty > 0:
        net_pos = (
            bot.base_qty
            * tick.bid
            * (D(1) - bot.slippage_rate)
            * (D(1) - bot.fee_rate)
        )
    else:
        net_pos = D(0)
    bot.equity = bot.cash + net_pos
    bot.net_pnl = bot.equity - bot.starting_capital
    if bot.starting_capital > 0:
        bot.net_return_pct = (bot.net_pnl / bot.starting_capital) * D("100")
    else:
        bot.net_return_pct = D(0)
    if bot.equity > bot.peak_equity:
        bot.peak_equity = bot.equity
    if bot.peak_equity > 0:
        dd = ((bot.peak_equity - bot.equity) / bot.peak_equity) * D("100")
        if dd > bot.max_drawdown_pct:
            bot.max_drawdown_pct = dd


def _execute_buy(
    bot: BotState, tick: Tick, reason: str, now: datetime
) -> Optional[TradeFill]:
    budget = min(bot.starting_capital * bot.allocation_pct, bot.cash)
    if budget < D("10"):
        bot.last_signal = "HOLD"
        bot.last_reason = "Insufficient cash for minimum $10 paper order"
        return None

    mid = (tick.bid + tick.ask) / D(2)
    fill_price = tick.ask * (D(1) + bot.slippage_rate)
    qty = budget / (fill_price * (D(1) + bot.fee_rate))
    notional = qty * fill_price
    fee = notional * bot.fee_rate
    slippage_cost = qty * (fill_price - tick.ask)

    bot.cash -= budget
    bot.base_qty = qty
    bot.avg_entry_price = fill_price
    bot.highest_since_entry = tick.bid
    bot.total_fees += fee
    bot.total_slippage += slippage_cost
    bot.trades_count += 1
    bot.last_signal = "BUY"
    bot.last_reason = reason

    return TradeFill(
        id=str(uuid.uuid4()),
        bot_id=bot.id,
        bot_name=bot.name,
        product=bot.product,
        side="buy",
        qty=qty,
        quote_amount=budget,
        price=fill_price,
        mid_price=mid,
        fee=fee,
        slippage=slippage_cost,
        realized_pnl=None,
        reason=reason,
        executed_at=now.isoformat(),
    )


def count_consecutive_losses(
    trades: List[Any], bot_id: Optional[str] = None
) -> int:
    """Count trailing consecutive losing closed SELL trades for a bot."""
    sells = []
    for t in trades:
        side = t.side if hasattr(t, "side") else t.get("side")
        if str(side or "").lower() != "sell":
            continue
        t_bot = t.bot_id if hasattr(t, "bot_id") else t.get("bot_id")
        if bot_id is not None and t_bot != bot_id:
            continue
        pnl_raw = t.realized_pnl if hasattr(t, "realized_pnl") else t.get("realized_pnl")
        if pnl_raw is None:
            continue
        ts_raw = t.executed_at if hasattr(t, "executed_at") else t.get("executed_at")
        sells.append((str(ts_raw or ""), _d(pnl_raw)))
    sells.sort(key=lambda item: item[0], reverse=True)
    streak = 0
    for _ts, pnl in sells:
        if pnl <= 0:
            streak += 1
        else:
            break
    return streak


def _execute_sell(
    bot: BotState,
    tick: Tick,
    reason: str,
    now: datetime,
    set_cooldown: bool = False,
    cooldown_override_sec: Optional[int] = None,
    recent_loss_streak: int = 0,
    streak_guard_losses: int = 3,
) -> Optional[TradeFill]:
    if bot.base_qty <= 0:
        return None

    qty = bot.base_qty
    mid = (tick.bid + tick.ask) / D(2)
    fill_price = tick.bid * (D(1) - bot.slippage_rate)
    gross = qty * fill_price
    fee = gross * bot.fee_rate
    net_proceeds = gross - fee
    slippage_cost = qty * (tick.bid - fill_price)

    entry_cost = qty * bot.avg_entry_price * (D(1) + bot.fee_rate)
    realized_pnl = net_proceeds - entry_cost

    bot.cash += net_proceeds
    bot.base_qty = D(0)
    bot.avg_entry_price = D(0)
    bot.highest_since_entry = D(0)
    bot.total_fees += fee
    bot.total_slippage += slippage_cost
    bot.trades_count += 1
    if realized_pnl > 0:
        bot.wins += 1
    else:
        bot.losses += 1

    cd_sec = (
        cooldown_override_sec
        if cooldown_override_sec is not None
        else (bot.cooldown_sec if set_cooldown else 0)
    )
    if (
        realized_pnl <= 0
        and bot.strategy != "buy_hold"
        and bot.cooldown_sec > 0
        and streak_guard_losses > 0
        and (recent_loss_streak + 1) >= streak_guard_losses
    ):
        streak = recent_loss_streak + 1
        streak_cd = max(cd_sec, bot.cooldown_sec * 2, 86400)
        if streak_cd > cd_sec:
            cd_sec = streak_cd
            hours = cd_sec // 3600
            reason = f"{reason} | Streak guard: {streak} losses in a row (paused {hours}h)"
    if cd_sec > 0:
        bot.cooldown_until = (now + timedelta(seconds=cd_sec)).isoformat()

    bot.last_signal = "SELL"
    bot.last_reason = reason

    return TradeFill(
        id=str(uuid.uuid4()),
        bot_id=bot.id,
        bot_name=bot.name,
        product=bot.product,
        side="sell",
        qty=qty,
        quote_amount=net_proceeds,
        price=fill_price,
        mid_price=mid,
        fee=fee,
        slippage=slippage_cost,
        realized_pnl=realized_pnl,
        reason=reason,
        executed_at=now.isoformat(),
    )


def _effective_risk_levels(
    bot: BotState, candles: List[Candle]
) -> Tuple[D, D, D, bool]:
    """Compute volatility-aware (ATR) stop-loss, take-profit, and trailing-stop percentages.

    Scales stops to the coin's recent 14-bar ATR when >= 55 closed candles are available,
    clamped safely around the bot's configured limits so volatile coins (e.g. SOL) get
    wider breathing room while calm coins (e.g. BTC) stay tightly protected.
    """
    sl = bot.stop_loss_pct
    tp = bot.take_profit_pct
    trail = bot.trailing_stop_pct
    if len(candles) < 55 or bot.avg_entry_price <= 0:
        return sl, tp, trail, False

    atrs = compute_atr(candles, 14)
    if not atrs or atrs[-1] <= 0:
        return sl, tp, trail, False

    atr_pct = atrs[-1] / bot.avg_entry_price
    if sl > 0:
        sl = min(max(atr_pct * D("2.2"), sl * D("0.85")), sl * D("1.40"))
    if tp > 0:
        tp = min(max(atr_pct * D("4.5"), tp * D("0.85")), tp * D("1.50"))
        if sl > 0:
            tp = max(tp, sl * D("1.6"))
    if trail > 0:
        trail = min(max(atr_pct * D("1.8"), trail * D("0.80")), trail * D("1.35"))
    return sl, tp, trail, True


def step_bot(
    bot: BotState,
    tick: Tick,
    candles: List[Candle],
    now: Optional[datetime] = None,
    btc_candles: Optional[List[Candle]] = None,
    recent_loss_streak: int = 0,
) -> Tuple[BotState, Optional[TradeFill]]:
    """Advance a single paper bot by one live tick; returns (updated_bot, optional_trade)."""
    ts = _utc_now(now)
    today = ts.strftime("%Y-%m-%d")

    _revalue(bot, tick)

    # Daily UTC rollover & circuit breaker reset
    if bot.day_start_utc != today:
        bot.day_start_utc = today
        bot.day_start_equity = bot.equity
        if bot.status == "circuit_breaker":
            bot.status = "running"
            bot.last_reason = "New UTC day: circuit breaker reset"

    if bot.status == "paused":
        bot.updated_at = ts.isoformat()
        return bot, None

    if bot.status == "circuit_breaker":
        bot.updated_at = ts.isoformat()
        return bot, None

    trade: Optional[TradeFill] = None
    is_benchmark = bot.strategy == "buy_hold"

    # 1. Daily max-loss circuit breaker (active strategies only)
    if (
        not is_benchmark
        and bot.max_daily_loss_pct > 0
        and bot.day_start_equity > 0
    ):
        daily_loss = (bot.day_start_equity - bot.equity) / bot.day_start_equity
        if daily_loss >= bot.max_daily_loss_pct:
            reason = (
                f"Daily loss circuit breaker (-{(daily_loss * D(100)).quantize(D('0.01'))}% "
                f">= -{(bot.max_daily_loss_pct * D(100)).quantize(D('0.01'))}% limit)"
            )
            if bot.base_qty > 0:
                trade = _execute_sell(
                    bot,
                    tick,
                    reason,
                    ts,
                    set_cooldown=True,
                    recent_loss_streak=recent_loss_streak,
                )
            bot.status = "circuit_breaker"
            bot.last_signal = "PAUSED"
            bot.last_reason = reason
            _revalue(bot, tick)
            bot.updated_at = ts.isoformat()
            return bot, trade

    # Cooldown applied after non-stop exits (at least 1 full candle) to prevent immediate
    # same-candle re-entry on the next 10s poll cycle.
    post_exit_cooldown = max(int(bot.timeframe_sec), 60)

    # 2. Tick-level position protection (Volatility-Aware Stop-Loss / Take-Profit / Trailing Stop)
    if bot.base_qty > 0 and not is_benchmark:
        if tick.bid > bot.highest_since_entry:
            bot.highest_since_entry = tick.bid

        eff_sl, eff_tp, eff_trail, atr_scaled = _effective_risk_levels(bot, candles)
        atr_tag = " ATR" if atr_scaled else ""
        stop_price = bot.avg_entry_price * (D(1) - eff_sl)
        tp_price = bot.avg_entry_price * (D(1) + eff_tp)

        if eff_sl > 0 and tick.bid <= stop_price:
            reason = (
                f"Stop-loss hit{atr_tag}: bid {tick.bid.quantize(D('0.01'))} "
                f"<= {stop_price.quantize(D('0.01'))} (-{(eff_sl * D(100)).quantize(D('0.1'))}%)"
            )
            sl_cd = max(bot.cooldown_sec, post_exit_cooldown) if bot.cooldown_sec > 0 else 0
            trade = _execute_sell(
                bot,
                tick,
                reason,
                ts,
                set_cooldown=True,
                cooldown_override_sec=sl_cd,
                recent_loss_streak=recent_loss_streak,
            )
            _revalue(bot, tick)
            bot.updated_at = ts.isoformat()
            return bot, trade

        if eff_tp > 0 and tick.bid >= tp_price:
            reason = (
                f"Take-profit hit{atr_tag}: bid {tick.bid.quantize(D('0.01'))} "
                f">= {tp_price.quantize(D('0.01'))} (+{(eff_tp * D(100)).quantize(D('0.1'))}%)"
            )
            trade = _execute_sell(
                bot,
                tick,
                reason,
                ts,
                cooldown_override_sec=post_exit_cooldown,
                recent_loss_streak=recent_loss_streak,
            )
            _revalue(bot, tick)
            bot.updated_at = ts.isoformat()
            return bot, trade

        if eff_trail > 0:
            # Activate trailing stop only once the resulting trail floor clears round-trip
            # fees & slippage so a trailing stop locks in net profit rather than a loss.
            round_trip_cost = (bot.fee_rate + bot.slippage_rate) * D(2)
            activation = bot.avg_entry_price * (
                D(1) + eff_trail + round_trip_cost + D("0.004")
            )
            if bot.highest_since_entry >= activation:
                trail_floor = bot.highest_since_entry * (D(1) - eff_trail)
                if tick.bid <= trail_floor:
                    reason = (
                        f"Trailing profit stop hit{atr_tag}: bid {tick.bid.quantize(D('0.01'))} "
                        f"<= {trail_floor.quantize(D('0.01'))} from peak {bot.highest_since_entry.quantize(D('0.01'))}"
                    )
                    trade = _execute_sell(
                        bot,
                        tick,
                        reason,
                        ts,
                        cooldown_override_sec=post_exit_cooldown,
                        recent_loss_streak=recent_loss_streak,
                    )
                    _revalue(bot, tick)
                    bot.updated_at = ts.isoformat()
                    return bot, trade

    # 3. Strategy signal evaluation
    sig: Signal = evaluate_strategy(
        strategy=bot.strategy,
        candles=candles,
        has_position=bot.base_qty > 0,
        live_price=tick.price,
        product=bot.product,
        btc_candles=btc_candles,
    )

    if sig.action == "BUY" and bot.base_qty == 0:
        cd = _parse_iso(bot.cooldown_until)
        if cd and ts < cd:
            rem = int((cd - ts).total_seconds())
            bot.last_signal = "COOLDOWN"
            bot.last_reason = (
                f"Cooldown active ({rem}s remaining) after recent exit; waiting for fresh candle"
            )
        else:
            bot.cooldown_until = None
            buy_reason = sig.reason
            if not is_benchmark:
                analog = evaluate_historical_analogs(
                    candles,
                    fee_rate=bot.fee_rate,
                    slippage_rate=bot.slippage_rate,
                )
                # On intraday timeframes (<6h), block clearly negative-edge analogs.
                # On macro swing timeframes (>=6h), log analog telemetry in shadow mode
                # so a prior 60-day bear window doesn't block the start of a new bull trend.
                if analog.active and not analog.allow_entry and bot.timeframe_sec < 21600:
                    bot.last_signal = "HOLD"
                    bot.last_reason = f"Analog filter skipped BUY ({analog.summary})"
                    _revalue(bot, tick)
                    bot.updated_at = ts.isoformat()
                    return bot, None
                if analog.active and analog.summary:
                    buy_reason = f"{sig.reason} | {analog.summary}"
            trade = _execute_buy(bot, tick, buy_reason, ts)
    elif sig.action == "SELL" and bot.base_qty > 0:
        trade = _execute_sell(
            bot,
            tick,
            sig.reason,
            ts,
            cooldown_override_sec=post_exit_cooldown,
            recent_loss_streak=recent_loss_streak,
        )
    else:
        bot.last_signal = sig.action
        bot.last_reason = sig.reason

    _revalue(bot, tick)
    bot.updated_at = ts.isoformat()
    return bot, trade


def default_bots() -> List[BotState]:
    """Four side-by-side paper bots tuned for 6h low-fee macro swing trading."""
    today = _utc_now().strftime("%Y-%m-%d")
    return [
        BotState(
            id="btc-ema-trend",
            name="BTC Trend Rider",
            strategy="ema_crossover",
            product="BTC-USD",
            timeframe_sec=21600,
            starting_capital=D("10000"),
            allocation_pct=D("0.25"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0.07"),
            take_profit_pct=D("0.0"),
            trailing_stop_pct=D("0.0"),
            max_daily_loss_pct=D("0.05"),
            cooldown_sec=43200,
            day_start_utc=today,
        ),
        BotState(
            id="eth-rsi-reversion",
            name="ETH RSI Sniper",
            strategy="rsi_reversion",
            product="ETH-USD",
            timeframe_sec=21600,
            starting_capital=D("10000"),
            allocation_pct=D("0.25"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0.06"),
            take_profit_pct=D("0.15"),
            trailing_stop_pct=D("0.0"),
            max_daily_loss_pct=D("0.05"),
            cooldown_sec=43200,
            day_start_utc=today,
        ),
        BotState(
            id="sol-donchian-breakout",
            name="SOL Breakout Hunter",
            strategy="donchian_breakout",
            product="SOL-USD",
            timeframe_sec=21600,
            starting_capital=D("10000"),
            allocation_pct=D("0.25"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0.08"),
            take_profit_pct=D("0.0"),
            trailing_stop_pct=D("0.0"),
            max_daily_loss_pct=D("0.05"),
            cooldown_sec=43200,
            day_start_utc=today,
        ),
        BotState(
            id="btc-buy-hold",
            name="BTC Buy & Hold (Benchmark)",
            strategy="buy_hold",
            product="BTC-USD",
            timeframe_sec=21600,
            starting_capital=D("10000"),
            allocation_pct=D("0.25"),
            fee_rate=D("0.0025"),
            slippage_rate=D("0.0005"),
            stop_loss_pct=D("0"),
            take_profit_pct=D("0"),
            trailing_stop_pct=D("0"),
            max_daily_loss_pct=D("0"),
            cooldown_sec=0,
            day_start_utc=today,
        ),
    ]


_UPGRADABLE_PRESETS = {
    b.id: b
    for b in default_bots()
    if b.id in ("btc-ema-trend", "eth-rsi-reversion", "sol-donchian-breakout")
}

_LEGACY_SIGNATURES = {
    "btc-ema-trend": {(300, 900), (3600, 3600)},
    "eth-rsi-reversion": {(300, 900), (900, 1800)},
    "sol-donchian-breakout": {(300, 900), (3600, 3600)},
}


def upgrade_legacy_default_bot(bot: BotState) -> bool:
    """Non-destructively upgrade legacy 5m/15m/1h built-in active bots to 6h macro presets.

    Preserves cash, open positions, P&L, and trade history; only updates strategy
    timeframe and risk parameters when the bot is still on a prior built-in preset.
    """
    preset = _UPGRADABLE_PRESETS.get(bot.id)
    if not preset:
        return False
    sigs = _LEGACY_SIGNATURES.get(bot.id, set())
    if (bot.timeframe_sec, bot.cooldown_sec) in sigs:
        bot.timeframe_sec = preset.timeframe_sec
        bot.stop_loss_pct = preset.stop_loss_pct
        bot.take_profit_pct = preset.take_profit_pct
        bot.trailing_stop_pct = preset.trailing_stop_pct
        bot.cooldown_sec = preset.cooldown_sec
        bot.updated_at = _utc_now().isoformat()
        return True
    return False
