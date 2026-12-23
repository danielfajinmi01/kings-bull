import { MarketTick } from '../types';
import { formatPct, formatPrice, formatRelativeTime } from '../lib/format';

interface Props {
  ticks: MarketTick[];
}

export function TickerStrip({ ticks }: Props) {
  if (!ticks.length) {
    return (
      <div className="ticker-strip">
        {['BTC-USD', 'ETH-USD', 'SOL-USD'].map((pair) => (
          <div key={pair} className="ticker-card">
            <div className="ticker-top">
              <span className="ticker-pair">{pair}</span>
              <span className="tag">Connecting...</span>
            </div>
            <div className="ticker-price mono muted">—</div>
            <div className="ticker-meta">
              <span>Live Coinbase feed</span>
              <span>Waiting</span>
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="ticker-strip">
      {ticks.map((t) => {
        const chg = t.change_24h_pct;
        const spreadBps = t.price > 0 ? ((t.ask - t.bid) / t.price) * 10000 : 0;
        return (
          <div key={t.product} className="ticker-card">
            <div className="ticker-top">
              <span className="ticker-pair">{t.product}</span>
              {chg != null ? (
                <span className={`bot-pnl-pill mono ${chg >= 0 ? 'pos' : 'neg'}`}>
                  {formatPct(chg)} 24h
                </span>
              ) : (
                <span className="tag">LIVE</span>
              )}
            </div>
            <div className="ticker-price mono">{formatPrice(t.price)}</div>
            <div className="ticker-meta mono">
              <span>
                B {formatPrice(t.bid)} / A {formatPrice(t.ask)}
              </span>
              <span>
                {spreadBps.toFixed(1)} bps · {formatRelativeTime(t.updated_at)}
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
