import { Activity, DollarSign, ShieldAlert, TrendingUp } from 'lucide-react';
import { Bot } from '../types';
import { formatPct, formatUsd } from '../lib/format';

interface Props {
  bots: Bot[];
}

export function PortfolioStats({ bots }: Props) {
  const activeBots = bots.filter((b) => b.strategy !== 'buy_hold');
  const benchmark = bots.find((b) => b.strategy === 'buy_hold');

  const totalStart = activeBots.reduce((acc, b) => acc + b.starting_capital, 0);
  const totalEquity = activeBots.reduce((acc, b) => acc + b.equity, 0);
  const totalPnl = totalEquity - totalStart;
  const totalReturnPct = totalStart > 0 ? (totalPnl / totalStart) * 100 : 0;
  const totalFees = activeBots.reduce((acc, b) => acc + b.total_fees + b.total_slippage, 0);
  const openPositions = activeBots.filter((b) => b.base_qty > 0).length;
  const totalWins = activeBots.reduce((acc, b) => acc + b.wins, 0);
  const totalLosses = activeBots.reduce((acc, b) => acc + b.losses, 0);
  const closedTrips = totalWins + totalLosses;
  const winRate = closedTrips > 0 ? (totalWins / closedTrips) * 100 : null;

  const bestBot = [...activeBots].sort((a, b) => b.net_return_pct - a.net_return_pct)[0];
  const alphaVsBench =
    bestBot && benchmark ? bestBot.net_return_pct - benchmark.net_return_pct : null;

  return (
    <div className="kpi-grid">
      <div className="kpi-card">
        <div className="kpi-label">
          <span>Active Bots Equity</span>
          <DollarSign size={15} />
        </div>
        <div className="kpi-value mono">{formatUsd(totalEquity)}</div>
        <div className="kpi-sub mono">
          Dummy capital: {formatUsd(totalStart)} ({activeBots.length} active)
        </div>
      </div>

      <div className="kpi-card">
        <div className="kpi-label">
          <span>Combined Net P&amp;L</span>
          <TrendingUp size={15} />
        </div>
        <div className={`kpi-value mono ${totalPnl >= 0 ? 'pos' : 'neg'}`}>
          {formatUsd(totalPnl, true)}
        </div>
        <div className={`kpi-sub mono ${totalReturnPct >= 0 ? 'pos' : 'neg'}`}>
          {formatPct(totalReturnPct)} net after fees &amp; exit spread
        </div>
      </div>

      <div className="kpi-card">
        <div className="kpi-label">
          <span>Top Bot vs Benchmark</span>
          <Activity size={15} />
        </div>
        <div className="kpi-value mono">
          {bestBot ? formatPct(bestBot.net_return_pct) : '—'}
        </div>
        <div className="kpi-sub">
          {bestBot ? bestBot.name : 'No active bots'}
          {alphaVsBench != null && (
            <span className={`mono ${alphaVsBench >= 0 ? 'pos' : 'neg'}`}>
              {' '}
              ({formatPct(alphaVsBench)} vs B&amp;H)
            </span>
          )}
        </div>
      </div>

      <div className="kpi-card">
        <div className="kpi-label">
          <span>Win Rate &amp; Friction</span>
          <ShieldAlert size={15} />
        </div>
        <div className="kpi-value mono">
          {winRate != null ? `${winRate.toFixed(0)}%` : `${openPositions} Open`}
        </div>
        <div className="kpi-sub mono">
          {closedTrips > 0 ? `${totalWins}W / ${totalLosses}L · ` : ''}
          Costs: {formatUsd(totalFees)}
        </div>
      </div>
    </div>
  );
}
