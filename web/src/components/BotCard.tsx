import { Info, Lock, Pause, Play, RotateCcw, Trash2 } from 'lucide-react';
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
  canControl: boolean;
  onAction: (botId: string, action: 'pause' | 'resume' | 'reset' | 'delete') => void;
  onRequireAuth: () => void;
}

function detectRegime(bot: Bot): { label: string; cls: string } | null {
  if (bot.strategy === 'buy_hold' || bot.status !== 'running') return null;
  const sig = (bot.last_signal || '').toUpperCase();
  const reason = (bot.last_reason || '').toLowerCase();
  if (sig === 'COOLDOWN' || reason.includes('cooldown') || reason.includes('streak guard')) {
    return { label: 'Cooldown', cls: 'regime-chop' };
  }
  if (
    reason.includes('downtrend') ||
    reason.includes('below macro') ||
    reason.includes('below ema100') ||
    reason.includes('falling knife') ||
    reason.includes('btc leader below')
  ) {
    return { label: 'Downtrend', cls: 'regime-bear' };
  }
  if (
    reason.includes('chop') ||
    reason.includes('sideways') ||
    reason.includes('weak trend') ||
    reason.includes('low vol') ||
    reason.includes('adx') && reason.includes('<')
  ) {
    return { label: 'Choppy', cls: 'regime-chop' };
  }
  if (
    reason.includes('riding trend') ||
    reason.includes('confirmed uptrend') ||
    reason.includes('uptrend dip') ||
    reason.includes('above ema100') ||
    reason.includes('breakout')
  ) {
    return { label: 'Uptrend', cls: 'regime-bull' };
  }
  return { label: 'Scanning', cls: 'regime-neutral' };
}

export function BotCard({ bot, busy, canControl, onAction, onRequireAuth }: Props) {
  const isBench = bot.strategy === 'buy_hold';
  const hasPos = bot.base_qty > 0;
  const pnlPos = bot.net_pnl >= 0;
  const inTradeValue = Math.max(0, bot.equity - bot.cash);
  const coinSymbol = bot.product.split('-')[0] || bot.product;
  const regime = detectRegime(bot);
  const tradeBudget = bot.starting_capital * bot.allocation_pct;
  const roiOnBudget = tradeBudget > 0 ? (bot.net_pnl / tradeBudget) * 100 : 0;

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
      {/* Header */}
      <div className="bot-head">
        <div>
          <h3 className="bot-name">{bot.name}</h3>
          <div className="bot-tags">
            <span className="tag" style={{ color: '#f0b90b' }}>{bot.product}</span>
            <span className="tag">{strategyLabel(bot.strategy)}</span>
            {!isBench && <span className="tag">{timeframeLabel(bot.timeframe_sec)}</span>}
            {regime && <span className={`tag ${regime.cls}`}>{regime.label}</span>}
          </div>
        </div>
        <span className={`tag ${bot.status}`}>
          {bot.status === 'circuit_breaker' ? 'DAILY STOP' : bot.status.toUpperCase()}
        </span>
      </div>

      {/* 1. Headline: How much PROFIT / LOSS this bot has made */}
      <div className="bot-profit-banner">
        <div>
          <div className="money-pill-label">
            {pnlPos ? 'Bot Profit Made' : 'Bot Loss So Far'}
          </div>
          <div className={`bot-profit-num mono ${pnlPos ? 'pos' : 'neg'}`}>
            {formatUsd(bot.net_pnl, true)}
          </div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div className={`mono ${pnlPos ? 'pos' : 'neg'}`} style={{ fontSize: '0.92rem', fontWeight: 700 }}>
            {formatPct(bot.net_return_pct)}
          </div>
          <div className="muted mono" style={{ fontSize: '0.72rem' }}>
            Total: {formatUsd(bot.equity)}
          </div>
          {!isBench && bot.allocation_pct < 0.995 && (
            <div className="muted mono" style={{ fontSize: '0.68rem' }}>
              {formatPct(roiOnBudget)} on {formatUsd(tradeBudget)} slice
            </div>
          )}
        </div>
      </div>

      {/* 2. Clear separation: Available Cash vs Money In Active Trade */}
      <div className="bot-money-row">
        <div className="money-pill">
          <span className="money-pill-label">
            <span className="gold">●</span> Available Cash
          </span>
          <span className="money-pill-val mono">{formatUsd(bot.cash)}</span>
        </div>
        <div className="money-pill">
          <span className="money-pill-label">
            <span className="blue">●</span> In {coinSymbol} Trade
          </span>
          <span className="money-pill-val mono">{formatUsd(inTradeValue)}</span>
        </div>
      </div>

      {/* 3. Position & Safety Net (Stop-Loss / Take-Profit) */}
      {hasPos ? (
        <div className="position-box">
          <div className="row-between">
            <strong className="mono">HOLDING {formatQty(bot.base_qty, bot.product)}</strong>
            <span className={`mono ${unrealized >= 0 ? 'pos' : 'neg'}`} style={{ fontWeight: 700 }}>
              {formatUsd(unrealized, true)} open
            </span>
          </div>
          <div className="row-between mono muted" style={{ fontSize: '0.73rem' }}>
            <span>Bought at {formatPrice(bot.avg_entry_price)}</span>
            <span>Now {formatPrice(bot.last_bid)}</span>
          </div>
          {stopPrice != null && tpPrice != null ? (
            <>
              <div className="range-bar">
                <div className="range-marker" style={{ left: `${markerPct}%` }} />
              </div>
              <div className="row-between mono" style={{ fontSize: '0.71rem' }}>
                <span className="neg">Stop-Loss {formatPrice(stopPrice)}</span>
                {bot.trailing_stop_pct > 0 && (
                  <span className="muted">Trail {(bot.trailing_stop_pct * 100).toFixed(1)}%</span>
                )}
                <span className="pos">Target {formatPrice(tpPrice)}</span>
              </div>
            </>
          ) : stopPrice != null ? (
            <div className="row-between mono" style={{ fontSize: '0.71rem', marginTop: 4 }}>
              <span className="neg">Stop-Loss {formatPrice(stopPrice)}</span>
              <span className="muted">Exit: Trend / Channel Signal</span>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="position-box flat">
          <div className="row-between">
            <span>Sitting safely in USD cash</span>
            <span className="mono">
              Next trade: {formatUsd(Math.min(bot.cash, bot.starting_capital * bot.allocation_pct))}
            </span>
          </div>
        </div>
      )}

      {/* 4. Plain-English Status + Coin Market Price */}
      <div className="brain-box">
        <Info size={15} style={{ flexShrink: 0, marginTop: 2, color: '#f0b90b' }} />
        <div style={{ width: '100%' }}>
          <div>
            <strong className="mono" style={{ color: '#eaecef', marginRight: 6 }}>
              {bot.last_signal}
            </strong>
            <span>{bot.last_reason || 'Waiting for next price update...'}</span>
          </div>
          {bot.last_price > 0 && (
            <div className="muted mono" style={{ fontSize: '0.71rem', marginTop: 4 }}>
              Live {coinSymbol} market rate: {formatPrice(bot.last_price)}
            </div>
          )}
        </div>
      </div>

      {/* Compact stats footer */}
      <div className="bot-stats-footer mono">
        <span>
          Wins/Losses: <strong>{bot.wins}W / {bot.losses}L</strong>
        </span>
        <span>
          Max Drop: <strong className="neg">-{bot.max_drawdown_pct.toFixed(2)}%</strong>
        </span>
        <span>
          Fees: <strong>{formatUsd(bot.total_fees + bot.total_slippage)}</strong>
        </span>
      </div>

      {/* Controls */}
      <div className="bot-actions">
        {canControl ? (
          <>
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
                  className="btn btn-sm btn-green"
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
                  if (
                    window.confirm(
                      `Reset "${bot.name}" back to ${formatUsd(bot.starting_capital)} cash and clear its trade history?`
                    )
                  ) {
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
          </>
        ) : (
          <div className="lock-bar">
            <span className="lock-bar-label">
              <Lock size={13} /> View-only mode
            </span>
            <button type="button" className="btn btn-sm" onClick={onRequireAuth}>
              Owner Login
            </button>
          </div>
        )}
      </div>
    </article>
  );
}
