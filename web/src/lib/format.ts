export function num(val: unknown, fallback = 0): number {
  if (typeof val === 'number') return Number.isFinite(val) ? val : fallback;
  if (typeof val === 'string' && val.trim() !== '') {
    const parsed = Number(val);
    return Number.isFinite(parsed) ? parsed : fallback;
  }
  return fallback;
}

export function formatUsd(value: number, signed = false): string {
  const abs = Math.abs(value);
  const formatted = abs.toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: abs < 1 && abs > 0 ? 4 : 2,
  });
  if (signed) {
    const sign = value > 0 ? '+' : value < 0 ? '-' : '';
    return `${sign}$${formatted}`;
  }
  return value < 0 ? `-$${formatted}` : `$${formatted}`;
}

export function formatPrice(value: number): string {
  if (!Number.isFinite(value) || value === 0) return '$0.00';
  if (value >= 1000) {
    return '$' + value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  if (value >= 1) {
    return '$' + value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 4 });
  }
  return '$' + value.toLocaleString('en-US', { minimumFractionDigits: 4, maximumFractionDigits: 6 });
}

export function formatPct(value: number, signed = true): string {
  const sign = signed && value > 0 ? '+' : '';
  return `${sign}${value.toFixed(2)}%`;
}

export function formatQty(qty: number, product: string): string {
  const base = product.split('-')[0] || '';
  if (qty === 0) return `0 ${base}`;
  const digits = qty >= 10 ? 3 : qty >= 0.1 ? 5 : 6;
  return `${qty.toFixed(digits)} ${base}`;
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '—';
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 5) return 'just now';
  if (diffSec < 60) return `${diffSec}s ago`;
  const min = Math.floor(diffSec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ${min % 60}m ago`;
  return new Date(ts).toLocaleDateString();
}

export function formatTimeShort(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function timeframeLabel(sec: number): string {
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.round(sec / 60)}m`;
  if (sec < 86400) return `${Math.round(sec / 3600)}h`;
  return `${Math.round(sec / 86400)}d`;
}

export function strategyLabel(strategy: string): string {
  switch (strategy) {
    case 'ema_crossover':
      return 'EMA 12/26 Trend';
    case 'rsi_reversion':
      return 'RSI(14) Uptrend Dip';
    case 'donchian_breakout':
      return 'Donchian 20/10 Breakout';
    case 'buy_hold':
      return 'Buy & Hold Benchmark';
    default:
      return strategy;
  }
}
