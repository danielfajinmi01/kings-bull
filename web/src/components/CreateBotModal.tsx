import { FormEvent, useState } from 'react';
import { X } from 'lucide-react';
import { CreateBotInput } from '../types';

interface Props {
  onClose: () => void;
  onCreate: (input: CreateBotInput) => Promise<void>;
}

const PRODUCTS = ['BTC-USD', 'ETH-USD', 'SOL-USD', 'AVAX-USD', 'LINK-USD', 'DOGE-USD'];
const CAPITAL_PRESETS = ['500', '1000', '5000', '10000'];

export function CreateBotModal({ onClose, onCreate }: Props) {
  const [name, setName] = useState('My $1,000 BTC Bot');
  const [product, setProduct] = useState('BTC-USD');
  const [strategy, setStrategy] = useState('ema_crossover');
  const [timeframe, setTimeframe] = useState(21600);
  const [capital, setCapital] = useState('1000');
  const [allocationPct, setAllocationPct] = useState('50');
  const [feePct, setFeePct] = useState('0.25');
  const [stopLossPct, setStopLossPct] = useState('7.0');
  const [takeProfitPct, setTakeProfitPct] = useState('0');
  const [trailingPct, setTrailingPct] = useState('0');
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
        cooldown_sec: Math.max(timeframe * 2, 1800),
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
          <h2>Create New Paper Bot</h2>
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

          <div className="field full">
            <label>Starting Dummy Cash ($ USD)</label>
            <input
              type="number"
              min="100"
              step="50"
              value={capital}
              onChange={(e) => setCapital(e.target.value)}
              required
            />
            <div className="preset-row">
              {CAPITAL_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  className={`preset-btn mono ${capital === preset ? 'active' : ''}`}
                  onClick={() => setCapital(preset)}
                >
                  ${Number(preset).toLocaleString()}
                </button>
              ))}
            </div>
          </div>

          <div className="field">
            <label>Coin Pair</label>
            <select value={product} onChange={(e) => setProduct(e.target.value)}>
              {PRODUCTS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label>Trading Rule</label>
            <select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
              <option value="ema_crossover">Trend Follower (EMA 12/26)</option>
              <option value="rsi_reversion">Uptrend Dip Buyer (RSI 14)</option>
              <option value="donchian_breakout">Breakout Hunter (20/10)</option>
              <option value="buy_hold">Buy &amp; Hold Benchmark</option>
            </select>
          </div>

          <div className="field">
            <label>Candle Speed</label>
            <select value={timeframe} onChange={(e) => setTimeframe(Number(e.target.value))}>
              <option value={60}>1 minute (high fee churn)</option>
              <option value={300}>5 minutes (fast)</option>
              <option value={900}>15 minutes (intraday)</option>
              <option value={3600}>1 hour (swing)</option>
              <option value={21600}>6 hours (recommended low-fee)</option>
              <option value={86400}>1 day (macro position)</option>
            </select>
          </div>

          <div className="field">
            <label>Cash Used Per Trade (%)</label>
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
            <label>Safety Stop-Loss (%)</label>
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
            <label>Profit Target (%)</label>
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
            <label>Trailing Profit Lock (%)</label>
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
            <label>Exchange Fee / Side (%)</label>
            <input
              type="number"
              min="0"
              max="2"
              step="0.05"
              value={feePct}
              onChange={(e) => setFeePct(e.target.value)}
            />
          </div>

          <div className="field full">
            <label>Daily Max Loss Protection (% — auto-pauses bot for the day if hit)</label>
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
            <button type="submit" className="btn btn-gold" disabled={submitting}>
              {submitting ? 'Creating...' : 'Launch Paper Bot'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
