import { Brain, Pause, Play, RotateCcw, Trash2 } from 'lucide-react';
import { Bot } from '../types';
import {
  formatPct,
  formatPrice,
  formatQty,
  formatUsd,
  strategyLabel,
  timeframeLabel,
} from '../lib/format';

interface Props {
  bot: Bot;
  busy: boolean;
  onAction: (botId: string, action: 'pause' | 'resume' | 'reset' | 'delete') => void;
}

export function BotCard({ bot, busy, onAction }: Props) {
  const isBench = bot.strategy === 'buy_hold';
  const hasPos = bot.base_qty > 0;
  const pnlPos = bot.net_pnl >= 0;

  const stopPrice =
    hasPos && bot.stop_loss_pct > 0 ? bot.avg_entry_price * (1 - bot.stop_loss_pct) : null;
  const tpPrice =
    hasPos && bot.take_profit_pct > 0 ? bot.avg_entry_price * (1 + bot.take_profit_pct) : null;

  let markerPct = 50;
  if (hasPos && stopPrice != null && tpPrice != null && tpPrice > stopPrice) {
    const raw = ((bot.last_bid - stopPrice) / (tpPrice - stopPrice)) * 100;
    markerPct = Math.max(2, Math.min(98, raw));
  }

  const unrealized =
    hasPos && bot.avg_entry_price > 0
      ? bot.base_qty * bot.last_bid * (1 - bot.slippage_rate) * (1 - bot.fee_rate) -
        bot.base_qty * bot.avg_entry_price * (1 + bot.fee_rate)
      : 0;

  return (
    <article className={`bot-card ${isBench ? 'benchmark' : ''}`}>
      <div className="bot-head">
        <div>
          <h3 className="bot-name">{bot.name}</h3>
          <div className="bot-tags">
            <span className="tag">{bot.product}</span>
            <span className="tag">{strategyLabel(bot.strategy)}</span>
            {!isBench && <span className="tag">{timeframeLabel(bot.timeframe_sec)}</span>}
          </div>
        </div>
        <span className={`tag ${bot.status}`}>
          {bot.status === 'circuit_breaker' ? 'BREAKER' : bot.status.toUpperCase()}
        </span>
      </div>

      <div className="bot-equity-row">
        <div className="bot-equity mono">{formatUsd(bot.equity)}</div>
        <div className={`bot-pnl-pill mono ${pnlPos ? 'pos' : 'neg'}`}>
          {formatUsd(bot.net_pnl, true)} ({formatPct(bot.net_return_pct)})
        </div>
      </div>

      <div className="bot-metrics mono">
        <div className="metric-item">
          <span className="metric-label">Record</span>
          <span className="metric-val">
            {bot.wins}W / {bot.losses}L ({bot.trades_count})
          </span>
        </div>
        <div className="metric-item">
          <span className="metric-label">Max DD</span>
          <span className="metric-val neg">-{bot.max_drawdown_pct.toFixed(2)}%</span>
        </div>
        <div className="metric-item">
          <span className="metric-label">Fees+Slip</span>
          <span className="metric-val">{formatUsd(bot.total_fees + bot.total_slippage)}</span>
        </div>
      </div>

      {hasPos ? (
        <div className="position-box">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <strong className="mono">LONG {formatQty(bot.base_qty, bot.product)}</strong>
            <span className={`mono ${unrealized >= 0 ? 'pos' : 'neg'}`}>
              {formatUsd(unrealized, true)} open
            </span>
          </div>
          <div className="ticker-meta mono">
            <span>Entry {formatPrice(bot.avg_entry_price)}</span>
            <span>Bid {formatPrice(bot.last_bid)}</span>
          </div>
          {stopPrice != null && tpPrice != null && (
            <>
              <div className="range-bar">
                <div className="range-marker" style={{ left: `${markerPct}%` }} />
              </div>
              <div className="ticker-meta mono">
                <span className="neg">SL {formatPrice(stopPrice)}</span>
                <span className="pos">TP {formatPrice(tpPrice)}</span>
              </div>
            </>
          )}
        </div>
      ) : (
        <div className="position-box flat">
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <span>100% Cash (Waiting for setup)</span>
            <span className="mono">
              Order size: {formatUsd(Math.min(bot.cash, bot.starting_capital * bot.allocation_pct))}
            </span>
          </div>
        </div>
      )}

      <div className="brain-box">
        <Brain size={15} style={{ flexShrink: 0, marginTop: 2, color: '#06b6d4' }} />
        <div>
          <strong className="mono" style={{ color: '#e2e8f0', marginRight: 6 }}>
            {bot.last_signal}
          </strong>
          <span>{bot.last_reason || 'Waiting for next live tick...'}</span>
        </div>
      </div>

      <div className="bot-actions">
        <div style={{ display: 'flex', gap: 6 }}>
          {bot.status === 'running' ? (
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy}
              onClick={() => onAction(bot.id, 'pause')}
            >
              <Pause size={13} /> Pause
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={busy}
              onClick={() => onAction(bot.id, 'resume')}
            >
              <Play size={13} /> Resume
            </button>
          )}
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy}
            onClick={() => {
              if (window.confirm(`Reset "${bot.name}" back to ${formatUsd(bot.starting_capital)} dummy cash and clear its trades?`)) {
                onAction(bot.id, 'reset');
              }
            }}
          >
            <RotateCcw size={13} /> Reset
          </button>
        </div>

        {!isBench && (
          <button
            type="button"
            className="btn btn-sm btn-danger"
            disabled={busy}
            title="Delete bot"
            onClick={() => {
              if (window.confirm(`Delete "${bot.name}" and its simulated history?`)) {
                onAction(bot.id, 'delete');
              }
            }}
          >
            <Trash2 size={13} />
          </button>
        )}
      </div>
    </article>
  );
}
