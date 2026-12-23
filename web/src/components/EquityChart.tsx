import { useMemo, useState } from 'react';
import { LineChart } from 'lucide-react';
import { Bot, EquitySnapshot } from '../types';
import { formatPct, formatTimeShort, formatUsd } from '../lib/format';

interface Props {
  bots: Bot[];
  snapshots: Record<string, EquitySnapshot[]>;
}

type ChartMode = 'profit' | 'pct' | 'equity';

const COLORS = ['#f0b90b', '#0ecb81', '#3b82f6', '#848e9c', '#a78bfa', '#f6465d'];

export function EquityChart({ bots, snapshots }: Props) {
  const [hidden, setHidden] = useState<Record<string, boolean>>({});
  const [mode, setMode] = useState<ChartMode>('profit');

  const toggle = (id: string) =>
    setHidden((prev) => ({ ...prev, [id]: !prev[id] }));

  const chartData = useMemo(() => {
    const series = bots.map((bot, idx) => {
      const raw = snapshots[bot.id] || [];
      const toY = (equity: number) => {
        if (mode === 'profit') return equity - bot.starting_capital;
        if (mode === 'pct') {
          return bot.starting_capital > 0
            ? ((equity - bot.starting_capital) / bot.starting_capital) * 100
            : 0;
        }
        return equity;
      };

      const points = raw.map((s) => ({
        t: Date.parse(s.recorded_at),
        y: toY(s.equity),
        recordedAt: s.recorded_at,
      }));

      if (bot.updated_at) {
        const nowT = Date.parse(bot.updated_at);
        if (!points.length || nowT > points[points.length - 1].t) {
          points.push({
            t: nowT,
            y: toY(bot.equity),
            recordedAt: bot.updated_at,
          });
        }
      }

      return {
        bot,
        color: bot.strategy === 'buy_hold' ? '#848e9c' : COLORS[idx % COLORS.length],
        dashed: bot.strategy === 'buy_hold',
        points,
      };
    });

    const visible = series.filter((s) => !hidden[s.bot.id] && s.points.length > 0);
    const allPts = visible.flatMap((s) => s.points);
    const minT = allPts.length ? Math.min(...allPts.map((p) => p.t)) : Date.now() - 3600_000;
    const maxT = allPts.length ? Math.max(...allPts.map((p) => p.t)) : Date.now();

    const baseFloor = mode === 'equity' ? (allPts.length ? Math.min(...allPts.map((p) => p.y)) : 0) : 0;
    const rawMinY = allPts.length ? Math.min(baseFloor, ...allPts.map((p) => p.y)) : -10;
    const rawMaxY = allPts.length ? Math.max(baseFloor, ...allPts.map((p) => p.y)) : 10;
    const minSpan = mode === 'pct' ? 0.5 : mode === 'profit' ? 20 : 50;
    const pad = Math.max(minSpan * 0.25, (rawMaxY - rawMinY) * 0.22);

    return {
      series,
      visible,
      minT,
      maxT: maxT > minT ? maxT : minT + 60_000,
      minY: rawMinY - pad,
      maxY: rawMaxY + pad,
    };
  }, [bots, snapshots, hidden, mode]);

  const W = 860;
  const H = 235;
  const padL = 72;
  const padR = 18;
  const padT = 16;
  const padB = 28;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const xOf = (t: number) =>
    padL + ((t - chartData.minT) / (chartData.maxT - chartData.minT)) * plotW;
  const yOf = (y: number) =>
    padT + (1 - (y - chartData.minY) / (chartData.maxY - chartData.minY)) * plotH;

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map(
    (f) => chartData.minY + f * (chartData.maxY - chartData.minY)
  );

  const fmtTick = (val: number) => {
    if (mode === 'pct') return formatPct(val);
    if (mode === 'profit') return formatUsd(val, true);
    return formatUsd(val, false);
  };

  const zeroY = mode !== 'equity' ? yOf(0) : null;

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">
            <LineChart size={17} color="#0ecb81" />
            {mode === 'profit'
              ? 'Bot Profit & Loss Over Time ($)'
              : mode === 'pct'
              ? 'Strategy Return Over Time (%)'
              : 'Total Account Balance Over Time ($)'}
          </h2>
          <p className="panel-sub">
            {mode === 'profit'
              ? 'Starts at $0.00 — above the dashed line is profit made, below is loss.'
              : 'Compare every bot against the dashed gray Buy & Hold benchmark.'}
          </p>
        </div>

        <div className="segmented" role="tablist" aria-label="Chart display mode">
          <button
            type="button"
            className={mode === 'profit' ? 'active' : ''}
            onClick={() => setMode('profit')}
          >
            Profit ($)
          </button>
          <button
            type="button"
            className={mode === 'pct' ? 'active' : ''}
            onClick={() => setMode('pct')}
          >
            Return (%)
          </button>
          <button
            type="button"
            className={mode === 'equity' ? 'active' : ''}
            onClick={() => setMode('equity')}
          >
            Total ($)
          </button>
        </div>
      </div>

      <div className="chart-legend">
        {chartData.series.map((s) => (
          <button
            key={s.bot.id}
            type="button"
            onClick={() => toggle(s.bot.id)}
            className={`legend-pill ${hidden[s.bot.id] ? 'dim' : ''}`}
          >
            <span className="legend-swatch" style={{ background: s.color }} />
            <span>{s.bot.name}</span>
            <span className={`mono ${s.bot.net_pnl >= 0 ? 'pos' : 'neg'}`}>
              {mode === 'pct'
                ? formatPct(s.bot.net_return_pct)
                : mode === 'equity'
                ? formatUsd(s.bot.equity)
                : formatUsd(s.bot.net_pnl, true)}
            </span>
          </button>
        ))}
      </div>

      <div style={{ width: '100%', overflow: 'hidden' }}>
        <svg
          viewBox={`0 0 ${W} ${H}`}
          style={{ width: '100%', height: 'auto', display: 'block' }}
          role="img"
          aria-label="Bot performance chart"
        >
          {yTicks.map((val, i) => {
            const y = yOf(val);
            return (
              <g key={i}>
                <line
                  x1={padL}
                  x2={W - padR}
                  y1={y}
                  y2={y}
                  stroke="#2b3139"
                  strokeWidth="1"
                />
                <text
                  x={padL - 8}
                  y={y + 4}
                  textAnchor="end"
                  fill="#848e9c"
                  fontSize="11"
                  fontFamily="ui-monospace, monospace"
                >
                  {fmtTick(val)}
                </text>
              </g>
            );
          })}

          {zeroY != null && (
            <line
              x1={padL}
              x2={W - padR}
              y1={zeroY}
              y2={zeroY}
              stroke="#5e6673"
              strokeWidth="1.2"
              strokeDasharray="4 4"
            />
          )}

          <text
            x={padL}
            y={H - 6}
            fill="#848e9c"
            fontSize="11"
            fontFamily="ui-monospace, monospace"
          >
            {formatTimeShort(new Date(chartData.minT).toISOString())}
          </text>
          <text
            x={W - padR}
            y={H - 6}
            textAnchor="end"
            fill="#848e9c"
            fontSize="11"
            fontFamily="ui-monospace, monospace"
          >
            {formatTimeShort(new Date(chartData.maxT).toISOString())}
          </text>

          {chartData.visible.map((s) => {
            if (s.points.length === 1) {
              const p = s.points[0];
              return (
                <circle
                  key={s.bot.id}
                  cx={xOf(p.t)}
                  cy={yOf(p.y)}
                  r="4.5"
                  fill={s.color}
                />
              );
            }
            const d = s.points
              .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${xOf(p.t).toFixed(1)} ${yOf(p.y).toFixed(1)}`)
              .join(' ');
            const last = s.points[s.points.length - 1];
            return (
              <g key={s.bot.id}>
                <path
                  d={d}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={s.dashed ? 1.8 : 2.5}
                  strokeDasharray={s.dashed ? '6 4' : undefined}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
                <circle cx={xOf(last.t)} cy={yOf(last.y)} r="4" fill={s.color} />
              </g>
            );
          })}
        </svg>
      </div>
    </section>
  );
}
