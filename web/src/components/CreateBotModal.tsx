import { FormEvent, useState } from 'react';
import { X } from 'lucide-react';
import { CreateBotInput } from '../types';

interface Props {
  onClose: () => void;
  onCreate: (input: CreateBotInput) => Promise<void>;
}

const PRODUCTS = ['BTC-USD', 'ETH-USD', 'SOL-USD', 'AVAX-USD', 'LINK-USD', 'DOGE-USD'];

export function CreateBotModal({ onClose, onCreate }: Props) {
  const [name, setName] = useState('Night Owl BTC');
  const [product, setProduct] = useState('BTC-USD');
  const [strategy, setStrategy] = useState('ema_crossover');
  const [timeframe, setTimeframe] = useState(300);
  const [capital, setCapital] = useState('10000');
  const [allocationPct, setAllocationPct] = useState('25');
  const [feePct, setFeePct] = useState('0.25');
  const [stopLossPct, setStopLossPct] = useState('2.0');
  const [takeProfitPct, setTakeProfitPct] = useState('4.0');
  const [trailingPct, setTrailingPct] = useState('1.5');
  const [dailyLossPct, setDailyLossPct] = useState('5.0');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await onCreate({
        name: name.trim() || `${product} Paper Bot`,
        product,
        strategy,
        timeframe_sec: timeframe,
        starting_capital: Number(capital),
        allocation_pct: Number(allocationPct) / 100,
        fee_rate: Number(feePct) / 100,
        slippage_rate: 0.0005,
        stop_loss_pct: Number(stopLossPct) / 100,
        take_profit_pct: Number(takeProfitPct) / 100,
        trailing_stop_pct: Number(trailingPct) / 100,
        max_daily_loss_pct: Number(dailyLossPct) / 100,
        cooldown_sec: 900,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create bot');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>Launch New Paper Bot</h2>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Close">
            <X size={15} />
          </button>
        </div>

        {error && <div className="banner">{error}</div>}

        <form onSubmit={handleSubmit} className="form-grid">
          <div className="field full">
            <label>Bot Name</label>
            <input value={name} onChange={(e) => setName(e.target.value)} required />
          </div>

          <div className="field">
            <label>Crypto Pair (Coinbase Live)</label>
            <select value={product} onChange={(e) => setProduct(e.target.value)}>
              {PRODUCTS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label>Strategy Rule</label>
            <select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
              <option value="ema_crossover">EMA 9/21 Trend Follower</option>
              <option value="rsi_reversion">RSI(14) Mean Reversion</option>
              <option value="donchian_breakout">Donchian 20/10 Breakout</option>
              <option value="buy_hold">Buy &amp; Hold Benchmark</option>
            </select>
          </div>

          <div className="field">
            <label>Candle Timeframe</label>
            <select value={timeframe} onChange={(e) => setTimeframe(Number(e.target.value))}>
              <option value={60}>1 minute (fast)</option>
              <option value={300}>5 minutes (balanced)</option>
              <option value={900}>15 minutes (swing)</option>
              <option value={3600}>1 hour (calm)</option>
            </select>
          </div>

          <div className="field">
            <label>Dummy Capital ($ USD)</label>
            <input
              type="number"
              min="100"
              step="100"
              value={capital}
              onChange={(e) => setCapital(e.target.value)}
              required
            />
          </div>

          <div className="field">
            <label>Position Size (% of capital)</label>
            <input
              type="number"
              min="5"
              max="100"
              step="5"
              value={allocationPct}
              onChange={(e) => setAllocationPct(e.target.value)}
            />
          </div>

          <div className="field">
            <label>Fee per Side (%)</label>
            <input
              type="number"
              min="0"
              max="2"
              step="0.05"
              value={feePct}
              onChange={(e) => setFeePct(e.target.value)}
            />
          </div>

          <div className="field">
            <label>Stop-Loss (%)</label>
            <input
              type="number"
              min="0"
              max="25"
              step="0.5"
              value={stopLossPct}
              onChange={(e) => setStopLossPct(e.target.value)}
            />
          </div>

          <div className="field">
            <label>Take-Profit (%)</label>
            <input
              type="number"
              min="0"
              max="50"
              step="0.5"
              value={takeProfitPct}
              onChange={(e) => setTakeProfitPct(e.target.value)}
            />
          </div>

          <div className="field">
            <label>Trailing Stop (% — 0 to disable)</label>
            <input
              type="number"
              min="0"
              max="20"
              step="0.5"
              value={trailingPct}
              onChange={(e) => setTrailingPct(e.target.value)}
            />
          </div>

          <div className="field">
            <label>Daily Max Loss Breaker (%)</label>
            <input
              type="number"
              min="0"
              max="25"
              step="0.5"
              value={dailyLossPct}
              onChange={(e) => setDailyLossPct(e.target.value)}
            />
          </div>

          <div className="field full" style={{ flexDirection: 'row', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? 'Launching...' : 'Start Paper Bot'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
