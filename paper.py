"""Forward, candle-based paper simulation. Public data only; no order API."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

H = 3600
CAPITAL = D("10000")
ALLOCATION = D("0.20")
FEE = D("0.006")
SLIP = D("0.001")
FAST, SLOW, DAYS = 20, 50, 30
PRODUCT = "BTC-USD"
API = f"https://api.exchange.coinbase.com/products/{PRODUCT}/candles"
SPEC = {"product": PRODUCT, "hours": DAYS * 24, "fast": FAST, "slow": SLOW,
        "capital": str(CAPITAL), "allocation": str(ALLOCATION),
        "fee_per_side": str(FEE), "slippage_per_side": str(SLIP), "version": 1}

def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()

def fetch(start, end):
    bars = {}
    for a in range(start, end, 240 * H):
        b = min(a + 240 * H, end)
        url = API + "?" + urlencode(dict(start=iso(a), end=iso(b), granularity=H))
        req = Request(url, headers={"User-Agent": "PaperTrial/1.0", "Accept": "application/json"})
        with urlopen(req, timeout=18) as response:
            raw = json.load(response, parse_float=D)
        for row in raw:
            ts, low, high, op, close, *_ = row
            if a <= ts < b:
                lo, hi, op, close = map(D, (low, high, op, close))
                if not (D(0) < lo <= min(op, close) <= max(op, close) <= hi):
                    raise ValueError(f"Invalid candle at {iso(ts)}")
                value = (op, close)
                if ts in bars and bars[ts] != value:
                    raise ValueError(f"Conflicting candle at {iso(ts)}")
                bars[ts] = value
    return bars

def simulate(bars, start, stop, fee=FEE, slip=SLIP):
    all_hours = range(start - SLOW * H, stop, H)
    gaps = [t for t in all_hours if t not in bars]
    if gaps:
        raise ValueError(f"{len(gaps)} missing hourly candles; first {iso(gaps[0])}. No synthetic fills.")
    equity_peak, cash, quantity, dd, fees, slippage = CAPITAL, CAPITAL, D(0), D(0), D(0), D(0)
    ledger = []
    hold_cash, hold_q = CAPITAL, D(0)
    equity = benchmark = CAPITAL
    for t in range(start, stop, H):
        # At t, signal reads only closes strictly preceding the current bar.
        history = [bars[x][1] for x in range(t-SLOW*H, t, H)]
        want = sum(history[-FAST:]) * SLOW > sum(history) * FAST
        op, close = bars[t]
        if t == start:
            hold_cash -= CAPITAL * ALLOCATION
            hold_q = CAPITAL * ALLOCATION / (op * (1+slip) * (1+fee))
        if want and not quantity:
            budget = min(CAPITAL * ALLOCATION, cash)
            px = op * (1+slip)
            quantity = budget / (px * (1+fee))
            cost = budget
            entry_fee = quantity * px * fee
            cash -= cost
            fees += entry_fee
            slippage += quantity * (px-op)
            ledger.append({"hour": iso(t), "side": "buy", "base_qty": str(quantity),
                           "price": str(px), "fee": str(entry_fee)})
        elif not want and quantity:
            px = op * (1-slip)
            exit_fee = quantity * px * fee
            cash += quantity * px - exit_fee
            fees += exit_fee
            slippage += quantity * (op-px)
            ledger.append({"hour": iso(t), "side": "sell", "base_qty": str(quantity),
                           "price": str(px), "fee": str(exit_fee)})
            quantity = D(0)
        # Net liquidation estimate, not a claimed fill. Same convention for benchmark.
        equity = cash + quantity*close*(1-slip)*(1-fee)
        benchmark = hold_cash + hold_q*close*(1-slip)*(1-fee)
        equity_peak = max(equity_peak, equity)
        dd = max(dd, (equity_peak-equity)/equity_peak)
    dollars = lambda n: str(n.quantize(D("0.01")))
    return {"through_utc": iso(stop), "hours_observed": (stop-start)//H,
            "net_pnl_usd": dollars(equity-CAPITAL), "ending_equity_usd": dollars(equity),
            "net_return_pct": dollars((equity/CAPITAL-1)*100),
            "max_hourly_close_drawdown_pct": dollars(dd*100),
            "matched_buy_hold_net_pnl_usd": dollars(benchmark-CAPITAL),
            "fees_on_simulated_fills_usd": dollars(fees),
            "slippage_on_simulated_fills_usd": dollars(slippage),
            "open_position": bool(quantity), "trades": len(ledger),
            "completed_round_trips": sum(x["side"] == "sell" for x in ledger),
            "ledger": ledger}

def atomic(path, data):
    tmp = path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(data, indent=2)+"\n")
    tmp.replace(path)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["init", "update"])
    p.add_argument("--dir", type=Path, default=Path(__file__).resolve().parent / "trial")
    args = p.parse_args()
    args.dir.mkdir(parents=True, exist_ok=True)
    cfg, archive = args.dir / "config.json", args.dir / "candles.json"
    # Five minute cushion avoids treating just-ended or currently open hours as final.
    cutoff = (int(time.time()) - 300)//H*H
    if args.action == "init":
        if cfg.exists():
            p.error("trial already exists; run update")
        start = (int(time.time())//H+1)*H
        atomic(cfg, {"start":start, "end":start+DAYS*24*H, "rules":SPEC})
    config = json.loads(cfg.read_text())
    if config["rules"] != SPEC:
        p.error("frozen config does not match this code")
    start, end = config["start"], config["end"]
    stop = min(cutoff, end)
    recorded = json.loads(archive.read_text()) if archive.exists() else {}
    bars = {int(t): tuple(map(D, v)) for t, v in recorded.items()}
    if start - SLOW*H < stop:
        fetch_from = max(bars, default=start-(SLOW+1)*H) + H
        if fetch_from < stop:
            bars.update(fetch(fetch_from, stop))
    if stop <= start:
        # Validate genuine warm-up data before declaring that the trial is ready.
        needed = list(range(start - SLOW*H, stop, H))
        if not needed or any(t not in bars for t in needed):
            raise ValueError("Incomplete live warm-up; retry update")
        report = {"status":"waiting_for_first_closed_trial_hour", "warmup_hours":len(needed)}
    else:
        report = simulate(bars, start, stop)
        report["status"] = "complete" if stop == end else "running"
    atomic(archive, {str(t): list(map(str,v)) for t,v in sorted(bars.items())})
    report.update(start_utc=iso(start), end_utc=iso(end), rules=SPEC)
    atomic(args.dir / "report.json", report)
    print(json.dumps({k:v for k,v in report.items() if k!="ledger"},indent=2))

if __name__ == "__main__":
    main()
