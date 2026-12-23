import { Radio } from 'lucide-react';
import { MarketTick } from '../types';
import { formatPct, formatPrice, formatRelativeTime } from '../lib/format';

interface Props {
  ticks: MarketTick[];
}

export function TickerStrip({ ticks }: Props) {
  const latestUpdate = ticks.reduce<string | null>((acc, t) => {
    if (!acc || Date.parse(t.updated_at) > Date.parse(acc)) return t.updated_at;
    return acc;
  }, null);

  return (
    <div className="market-strip" aria-label="Live coin market prices">
      <div className="market-strip-label">
        <Radio size={13} color="#f0b90b" />
        <span>Live Coin Market Prices</span>
        {latestUpdate && (
          <span className="mono" style={{ color: '#5e6673', fontWeight: 500 }}>
            · {formatRelativeTime(latestUpdate)}
          </span>
        )}
      </div>

      <div className="market-pills">
        {ticks.length === 0 ? (
          <span className="muted" style={{ fontSize: '0.8rem' }}>
            Waiting for live Coinbase prices...
          </span>
        ) : (
          ticks.map((t) => {
            const chg = t.change_24h_pct;
            return (
              <div key={t.product} className="market-item">
                <span className="market-pair">{t.product.replace('-USD', '')}</span>
                <span className="mono">{formatPrice(t.price)}</span>
                {chg != null && (
                  <span className={`market-chg mono ${chg >= 0 ? 'pos' : 'neg'}`}>
                    {formatPct(chg)}
                  </span>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
