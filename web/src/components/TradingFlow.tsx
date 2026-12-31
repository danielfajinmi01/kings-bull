import { CheckCircle2, Eye, Radio, ShieldCheck, Workflow } from 'lucide-react';
import { Bot } from '../types';
import { formatUsd } from '../lib/format';

interface Props {
  bots: Bot[];
  engineLive: boolean;
}

export function TradingFlow({ bots, engineLive }: Props) {
  const active = bots.filter((b) => b.strategy !== 'buy_hold');
  const openBots = active.filter((b) => b.base_qty > 0);
  const runningCount = active.filter((b) => b.status === 'running').length;
  const totalWins = active.reduce((a, b) => a + b.wins, 0);
  const totalLosses = active.reduce((a, b) => a + b.losses, 0);
  const totalPnl = active.reduce((a, b) => a + b.net_pnl, 0);

  return (
    <section className="panel" aria-label="How the trading bot flow works">
      <div className="panel-header" style={{ marginBottom: 12 }}>
        <div>
          <h2 className="panel-title">
            <Workflow size={17} color="#f0b90b" />
            Live Trading Flow
          </h2>
          <p className="panel-sub">
            Simple 4-step view of how your dummy cash moves from watching prices into profit or loss.
          </p>
        </div>
      </div>

      <div className="flow-grid">
        <div className={`flow-step ${engineLive ? 'active-step' : ''}`}>
          <div className="flow-num">
            <span>Step 1 · Market</span>
            <Radio size={14} />
          </div>
          <div className="flow-title">
            {engineLive ? 'Watching Live Prices' : 'Feed Paused'}
          </div>
          <div className="flow-body">
            {engineLive
              ? 'Pulling real Coinbase bid & ask prices every 10s for BTC, ETH & SOL.'
              : 'Bot engine is offline right now — start Render or local runner to resume live prices.'}
          </div>
        </div>

        <div className={`flow-step ${engineLive && openBots.length === 0 ? 'active-step' : ''}`}>
          <div className="flow-num">
            <span>Step 2 · Signal</span>
            <Eye size={14} />
          </div>
          <div className="flow-title">
            {runningCount} Bot{runningCount === 1 ? '' : 's'} Scanning Rules
          </div>
          <div className="flow-body">
            Bots stay in cash until their rule triggers (uptrend crossover, oversold dip, or breakout).
          </div>
        </div>

        <div className={`flow-step ${openBots.length > 0 ? 'active-step' : ''}`}>
          <div className="flow-num">
            <span>Step 3 · Active Trade</span>
            <ShieldCheck size={14} />
          </div>
          <div className="flow-title">
            {openBots.length > 0
              ? `${openBots.length} Open Position${openBots.length > 1 ? 's' : ''}`
              : '0 Open Trades (All Cash)'}
          </div>
          <div className="flow-body">
            {openBots.length > 0
              ? (() => {
                  const coins = openBots.map((b) => b.product.replace('-USD', '')).join(', ');
                  const hasFixedTp = openBots.some((b) => b.take_profit_pct > 0);
                  const hasSignalExit = openBots.some((b) => b.take_profit_pct <= 0);
                  const exitText =
                    hasFixedTp && hasSignalExit
                      ? 'Stop-Loss & TP/Signal exits'
                      : hasFixedTp
                        ? 'Stop-Loss & Take-Profit'
                        : 'Stop-Loss & Trend/Channel exit';
                  return `Guarding ${coins} with automatic ${exitText}.`;
                })()
              : 'When a bot buys, it uses its set % slice and sets a Stop-Loss plus a Target or Trend exit.'}
          </div>
        </div>

        <div className={`flow-step ${totalWins + totalLosses > 0 ? 'active-step' : ''}`}>
          <div className="flow-num">
            <span>Step 4 · Result</span>
            <CheckCircle2 size={14} />
          </div>
          <div className={`flow-title mono ${totalPnl >= 0 ? 'pos' : 'neg'}`}>
            {formatUsd(totalPnl, true)} Net
          </div>
          <div className="flow-body">
            {totalWins + totalLosses > 0
              ? `${totalWins} winning trade${totalWins === 1 ? '' : 's'}, ${totalLosses} losing trade${totalLosses === 1 ? '' : 's'} closed so far.`
              : 'Closed profits & losses land straight back into your Available Cash automatically.'}
          </div>
        </div>
      </div>
    </section>
  );
}
