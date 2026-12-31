import { ArrowDownRight, ArrowUpRight, Wallet } from 'lucide-react';
import { Bot, Trade } from '../types';
import { formatPct, formatUsd } from '../lib/format';

interface Props {
  bots: Bot[];
  trades: Trade[];
  selectedBotId: string;
  onSelectBot: (botId: string) => void;
}

export function PortfolioStats({ bots, trades, selectedBotId, onSelectBot }: Props) {
  const activeBots = bots.filter((b) => b.strategy !== 'buy_hold');
  const benchmark = bots.find((b) => b.strategy === 'buy_hold');

  const scopedBots =
    selectedBotId === 'all'
      ? activeBots
      : bots.filter((b) => b.id === selectedBotId);

  const totalStart = scopedBots.reduce((acc, b) => acc + b.starting_capital, 0);
  const availableCash = scopedBots.reduce((acc, b) => acc + b.cash, 0);
  const totalEquity = scopedBots.reduce((acc, b) => acc + b.equity, 0);
  const inActiveTrades = Math.max(0, totalEquity - availableCash);
  const totalProfit = totalEquity - totalStart;
  const totalReturnPct = totalStart > 0 ? (totalProfit / totalStart) * 100 : 0;

  const scopedIds = new Set(scopedBots.map((b) => b.id));
  const realizedProfit = trades
    .filter((t) => scopedIds.has(t.bot_id) && t.side === 'sell' && t.realized_pnl != null)
    .reduce((acc, t) => acc + (t.realized_pnl || 0), 0);

  const openUnrealized = scopedBots.reduce((acc, b) => {
    if (b.base_qty <= 0 || b.avg_entry_price <= 0) return acc;
    const netPos = b.base_qty * b.last_bid * (1 - b.slippage_rate) * (1 - b.fee_rate);
    const entryCost = b.base_qty * b.avg_entry_price * (1 + b.fee_rate);
    return acc + (netPos - entryCost);
  }, 0);

  const totalFees = scopedBots.reduce((acc, b) => acc + b.total_fees + b.total_slippage, 0);
  const openCount = scopedBots.filter((b) => b.base_qty > 0).length;

  const cashPct = totalEquity > 0 ? Math.min(100, (availableCash / totalEquity) * 100) : 100;
  const tradePct = Math.max(0, 100 - cashPct);
  const maxWorkingCapital = scopedBots.reduce(
    (acc, b) => acc + b.starting_capital * b.allocation_pct,
    0
  );
  const maxAllocPct = totalStart > 0 ? (maxWorkingCapital / totalStart) * 100 : 0;
  const returnOnBudgetPct =
    maxWorkingCapital > 0 ? (totalProfit / maxWorkingCapital) * 100 : 0;

  const profitPositive = totalProfit >= 0;
  const scopeLabel =
    selectedBotId === 'all'
      ? `All Active Bots (${activeBots.length})`
      : scopedBots[0]?.name || 'Selected Bot';

  return (
    <section className="wallet-hero" aria-label="Wallet and bot profit overview">
      <div className="wallet-top">
        <div>
          <div className="wallet-eyebrow">
            <Wallet size={15} color="#f0b90b" />
            <span>Estimated Total Balance · {scopeLabel}</span>
          </div>
          <div className="wallet-total mono">{formatUsd(totalEquity)}</div>
          <div className="wallet-subline">
            <span>
              Starting dummy money: <strong className="mono">{formatUsd(totalStart)}</strong>
            </span>
            <span>·</span>
            <span>
              Viewing:{' '}
              <select
                aria-label="Filter wallet overview by bot"
                value={selectedBotId}
                onChange={(e) => onSelectBot(e.target.value)}
                style={{
                  background: '#0b0e11',
                  color: '#f0b90b',
                  border: '1px solid #2b3139',
                  borderRadius: 6,
                  padding: '3px 8px',
                  fontSize: '0.78rem',
                  fontWeight: 600,
                }}
              >
                <option value="all">All Active Bots Combined</option>
                {bots.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </span>
          </div>
        </div>

        <div className={`profit-spotlight ${profitPositive ? 'pos-box' : 'neg-box'}`}>
          <span style={{ fontSize: '0.74rem', color: '#b7bdc6', fontWeight: 600 }}>
            {profitPositive ? 'Bot Profit Made' : 'Bot Loss So Far'}
          </span>
          <div className={`profit-big mono ${profitPositive ? 'pos' : 'neg'}`}>
            {formatUsd(totalProfit, true)}
          </div>
          <div
            className={`mono ${profitPositive ? 'pos' : 'neg'}`}
            style={{ fontSize: '0.8rem', fontWeight: 600, display: 'flex', alignItems: 'center', gap: 4 }}
          >
            {profitPositive ? <ArrowUpRight size={14} /> : <ArrowDownRight size={14} />}
            <span>{formatPct(totalReturnPct)} net return</span>
            {benchmark && selectedBotId === 'all' && (
              <span className="muted" style={{ marginLeft: 4 }}>
                (vs B&amp;H {formatPct(benchmark.net_return_pct)})
              </span>
            )}
          </div>
          {maxWorkingCapital > 0 && maxAllocPct < 99.5 && (
            <div className="muted mono" style={{ fontSize: '0.72rem', marginTop: 2 }}>
              {formatPct(returnOnBudgetPct)} on {formatUsd(maxWorkingCapital)} max active slice
            </div>
          )}
        </div>
      </div>

      {/* 3 crystal-clear money buckets: Available Cash | In Active Trades | Bot Profit / Loss */}
      <div className="money-buckets">
        <div className="bucket">
          <div className="bucket-head">
            <span>
              <span className="bucket-dot" style={{ background: '#f0b90b' }} />
              Available Cash (Free USD)
            </span>
            <span className="mono gold">{cashPct.toFixed(0)}%</span>
          </div>
          <div className="bucket-val mono">{formatUsd(availableCash)}</div>
          <div className="bucket-desc">
            Safe cash sitting in your virtual wallet right now, ready for the next buy signal.
          </div>
        </div>

        <div className="bucket">
          <div className="bucket-head">
            <span>
              <span className="bucket-dot" style={{ background: '#3b82f6' }} />
              Money In Active Trades
            </span>
            <span className="mono blue">{tradePct.toFixed(0)}%</span>
          </div>
          <div className="bucket-val mono">{formatUsd(inActiveTrades)}</div>
          <div className="bucket-desc">
            {openCount > 0
              ? `Across ${openCount} open position${openCount > 1 ? 's' : ''}. Max slice allowed: ${formatUsd(maxWorkingCapital)} (${maxAllocPct.toFixed(0)}%).`
              : `No coins held right now. Max slice allowed: ${formatUsd(maxWorkingCapital)} (${maxAllocPct.toFixed(0)}%).`}
          </div>
        </div>

        <div className="bucket">
          <div className="bucket-head">
            <span>
              <span
                className="bucket-dot"
                style={{ background: profitPositive ? '#0ecb81' : '#f6465d' }}
              />
              Profit &amp; Loss Breakdown
            </span>
            <span className="mono muted">Fees: {formatUsd(totalFees)}</span>
          </div>
          <div className={`bucket-val mono ${profitPositive ? 'pos' : 'neg'}`}>
            {formatUsd(totalProfit, true)}
          </div>
          <div className="bucket-split mono">
            <span>
              Closed:{' '}
              <strong className={realizedProfit >= 0 ? 'pos' : 'neg'}>
                {formatUsd(realizedProfit, true)}
              </strong>
            </span>
            <span>
              Open:{' '}
              <strong className={openUnrealized >= 0 ? 'pos' : 'neg'}>
                {formatUsd(openUnrealized, true)}
              </strong>
            </span>
          </div>
        </div>
      </div>

      {/* Visual Cash vs In-Trade Bar */}
      <div className="alloc-bar-wrap">
        <div className="alloc-bar">
          <div className="alloc-seg-cash" style={{ width: `${cashPct}%` }} />
          <div className="alloc-seg-trade" style={{ width: `${tradePct}%` }} />
        </div>
        <div className="alloc-legend mono">
          <span>
            <strong className="gold">■</strong> Available Cash: {formatUsd(availableCash)}
          </span>
          <span>
            <strong className="blue">■</strong> In Active Trades: {formatUsd(inActiveTrades)}
          </span>
        </div>
      </div>
    </section>
  );
}
