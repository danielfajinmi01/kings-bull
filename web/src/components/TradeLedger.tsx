import { useMemo, useState } from 'react';
import { ReceiptText } from 'lucide-react';
import { Bot, Trade } from '../types';
import { formatPrice, formatQty, formatTimeShort, formatUsd } from '../lib/format';

interface Props {
  trades: Trade[];
  bots: Bot[];
}

export function TradeLedger({ trades, bots }: Props) {
  const [filterBot, setFilterBot] = useState<string>('all');

  const filtered = useMemo(
    () => (filterBot === 'all' ? trades : trades.filter((t) => t.bot_id === filterBot)),
    [trades, filterBot]
  );

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">
            <ReceiptText size={17} color="#06b6d4" />
            Simulated Fill Ledger ({filtered.length})
          </h2>
          <p className="panel-sub">
            Every dummy fill includes real bid/ask spread, slippage, and exchange fees.
          </p>
        </div>

        <select
          aria-label="Filter trades by bot"
          value={filterBot}
          onChange={(e) => setFilterBot(e.target.value)}
          style={{
            background: '#090d16',
            color: '#f1f5f9',
            border: '1px solid rgba(148,163,184,0.25)',
            borderRadius: 10,
            padding: '7px 10px',
            fontSize: '0.82rem',
          }}
        >
          <option value="all">All bots</option>
          {bots.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </select>
      </div>

      {filtered.length === 0 ? (
        <p className="muted" style={{ fontSize: '0.86rem', margin: '8px 0 0' }}>
          No simulated fills yet for this selection. Bots are watching live Coinbase candles and will log every entry/exit here automatically.
        </p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Bot</th>
                <th>Side</th>
                <th>Pair</th>
                <th>Fill Price</th>
                <th>Quantity</th>
                <th>Fee + Slip</th>
                <th>Realized P&amp;L</th>
                <th>Trigger Reason</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((t) => (
                <tr key={t.id}>
                  <td className="mono muted">{formatTimeShort(t.executed_at)}</td>
                  <td>{t.bot_name}</td>
                  <td>
                    <span className={`side-pill ${t.side}`}>{t.side}</span>
                  </td>
                  <td className="mono">{t.product}</td>
                  <td className="mono">{formatPrice(t.price)}</td>
                  <td className="mono">{formatQty(t.qty, t.product)}</td>
                  <td className="mono muted">{formatUsd(t.fee + t.slippage)}</td>
                  <td
                    className={`mono ${
                      t.realized_pnl == null
                        ? 'muted'
                        : t.realized_pnl >= 0
                        ? 'pos'
                        : 'neg'
                    }`}
                  >
                    {t.realized_pnl == null ? '—' : formatUsd(t.realized_pnl, true)}
                  </td>
                  <td className="muted" style={{ whiteSpace: 'normal', minWidth: 220 }}>
                    {t.reason}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
