import { useMemo, useState } from 'react';
import { LineChart } from 'lucide-react';
import { Bot, EquitySnapshot } from '../types';
import { formatPct, formatTimeShort } from '../lib/format';

interface Props {
  bots: Bot[];
  snapshots: Record<string, EquitySnapshot[]>;
}

const COLORS = ['#10b981', '#06b6d4', '#f59e0b', '#94a3b8', '#a78bfa', '#fb7185'];

export function EquityChart({ bots, snapshots }: Props) {
  const [hidden, setHidden] = useState<Record<string, boolean>>({});

  const toggle = (id: string) =>
    setHidden((prev) => ({ ...prev, [id]: !prev[id] }));

  const chartData = useMemo(() => {
    const series = bots.map((bot, idx) => {
      const raw = snapshots[bot.id] || [];
      const points = raw.map((s) => ({
        t: Date.parse(s.recorded_at),
        retPct:
          bot.starting_capital > 0
            ? ((s.equity - bot.starting_capital) / bot.starting_capital) * 100
            : 0,
        equity: s.equity,
        recordedAt: s.recorded_at,
      }));
      // Append current live equity as the rightmost point
      if (bot.updated_at) {
        const nowT = Date.parse(bot.updated_at);
        if (!points.length || nowT > points[points.length - 1].t) {
          points.push({
            t: nowT,
            retPct: bot.net_return_pct,
            equity: bot.equity,
            recordedAt: bot.updated_at,
          });
        }
      }
      return {
        bot,
        color: bot.strategy === 'buy_hold' ? '#94a3b8' : COLORS[idx % COLORS.length],
        dashed: bot.strategy === 'buy_hold',
        points,
      };
    });

    const visible = series.filter((s) => !hidden[s.bot.id] && s.points.length > 0);
    const allPts = visible.flatMap((s) => s.points);
    const minT = allPts.length ? Math.min(...allPts.map((p) => p.t)) : Date.now() - 3600_000;
    const maxT = allPts.length ? Math.max(...allPts.map((p) => p.t)) : Date.now();
    const rawMinY = allPts.length ? Math.min(0, ...allPts.map((p) => p.retPct)) : -1;
    const rawMaxY = allPts.length ? Math.max(0, ...allPts.map((p) => p.retPct)) : 1;
    const pad = Math.max(0.25, (rawMaxY - rawMinY) * 0.2);

    return {
      series,
      visible,
      minT,
      maxT: maxT > minT ? maxT : minT + 60_000,
      minY: rawMinY - pad,
      maxY: rawMaxY + pad,
    };
  }, [bots, snapshots, hidden]);

  const W = 860;
  const H = 240;
  const padL = 56;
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
  const zeroY = yOf(0);

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">
            <LineChart size={17} color="#10b981" />
            Strategy Return Curve (% vs Starting Capital)
          </h2>
          <p className="panel-sub">
            Net liquidation return over time. Dashed gray line = Buy &amp; Hold benchmark.
          </p>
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
              <span className={`mono ${s.bot.net_return_pct >= 0 ? 'pos' : 'neg'}`}>
                {formatPct(s.bot.net_return_pct)}
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="chart-wrap">
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" height="auto" role="img" aria-label="Equity return curve">
          {yTicks.map((val, i) => {
            const y = yOf(val);
            return (
              <g key={i}>
                <line
                  x1={padL}
                  x2={W - padR}
                  y1={y}
                  y2={y}
                  stroke="rgba(148,163,184,0.12)"
                  strokeWidth="1"
                />
                <text
                  x={padL - 8}
                  y={y + 4}
                  textAnchor="end"
                  fill="#64748b"
                  fontSize="11"
                  fontFamily="ui-monospace, monospace"
                >
                  {formatPct(val)}
                </text>
              </g>
            );
          })}

          {/* 0% breakeven baseline */}
          <line
            x1={padL}
            x2={W - padR}
            y1={zeroY}
            y2={zeroY}
            stroke="rgba(148,163,184,0.38)"
            strokeWidth="1"
            strokeDasharray="4 4"
          />

          {/* Time labels */}
          <text
            x={padL}
            y={H - 6}
            fill="#64748b"
            fontSize="11"
            fontFamily="ui-monospace, monospace"
          >
            {formatTimeShort(new Date(chartData.minT).toISOString())}
          </text>
          <text
            x={W - padR}
            y={H - 6}
            textAnchor="end"
            fill="#64748b"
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
                  cy={yOf(p.retPct)}
                  r="4"
                  fill={s.color}
                />
              );
            }
            const d = s.points
              .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${xOf(p.t).toFixed(1)} ${yOf(p.retPct).toFixed(1)}`)
              .join(' ');
            const last = s.points[s.points.length - 1];
            return (
              <g key={s.bot.id}>
                <path
                  d={d}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={s.dashed ? 1.8 : 2.4}
                  strokeDasharray={s.dashed ? '6 4' : undefined}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
                <circle cx={xOf(last.t)} cy={yOf(last.retPct)} r="3.5" fill={s.color} />
              </g>
            );
          })}
        </svg>
      </div>
    </section>
  );
}
