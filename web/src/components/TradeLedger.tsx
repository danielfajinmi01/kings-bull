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
            <ReceiptText size={17} color="#f0b90b" />
            Trade History ({filtered.length})
          </h2>
          <p className="panel-sub">
            Every simulated Buy and Sell order, including coin price, fees, and exact profit or loss made.
          </p>
        </div>

        <select
          aria-label="Filter trades by bot"
          value={filterBot}
          onChange={(e) => setFilterBot(e.target.value)}
          style={{
            background: '#0b0e11',
            color: '#eaecef',
            border: '1px solid #2b3139',
            borderRadius: 8,
            padding: '7px 10px',
            fontSize: '0.8rem',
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
        <p className="muted" style={{ fontSize: '0.84rem', margin: '6px 0 0' }}>
          No completed orders yet for this filter. As soon as a bot buys or sells, it appears here with exact dollar profit/loss.
        </p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Bot</th>
                <th>Action</th>
                <th>Order Size</th>
                <th>Coin Price</th>
                <th>Quantity</th>
                <th>Fee</th>
                <th>Trade Profit / Loss</th>
                <th>Why It Traded</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((t) => (
                <tr key={t.id}>
                  <td className="mono muted">{formatTimeShort(t.executed_at)}</td>
                  <td style={{ fontWeight: 600 }}>{t.bot_name}</td>
                  <td>
                    <span className={`side-pill ${t.side}`}>
                      {t.side === 'buy' ? 'BOUGHT' : 'SOLD'}
                    </span>
                  </td>
                  <td className="mono">{formatUsd(t.quote_amount)}</td>
                  <td className="mono muted">{formatPrice(t.price)}</td>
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
                    style={{ fontWeight: t.realized_pnl != null ? 700 : 400 }}
                  >
                    {t.realized_pnl == null ? 'Open entry' : formatUsd(t.realized_pnl, true)}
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
