import React, { useMemo, useState } from "react";

export interface TrendSeries {
  key: string;
  label: string;
  color: string;
  unit: string;
  values: (number | null)[];
}

interface TrendChartProps {
  title: string;
  timestamps: number[];
  series: TrendSeries[];
  minY?: number;
  maxY?: number;
  height?: number;
  emptyText?: string;
}

function formatTs(epoch: number): string {
  const d = new Date(epoch * 1000);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const mo = String(d.getMonth() + 1).padStart(2, "0");
  return `${dd}/${mo} ${hh}:${mm}`;
}

export const TrendChart: React.FC<TrendChartProps> = ({
  title,
  timestamps,
  series,
  minY,
  maxY,
  height = 175,
  emptyText = "No telemetry samples yet",
}) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const width = 640;
  const padL = 42;
  const padR = 14;
  const padT = 14;
  const padB = 26;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;

  const { yMin, yMax, paths } = useMemo(() => {
    const allVals: number[] = [];
    for (const s of series) {
      for (const v of s.values) {
        if (v !== null && Number.isFinite(v)) allVals.push(v);
      }
    }
    let lo = minY !== undefined ? minY : allVals.length ? Math.min(...allVals) : 0;
    let hi = maxY !== undefined ? maxY : allVals.length ? Math.max(...allVals) : 100;
    if (lo === hi) {
      lo -= 5;
      hi += 5;
    } else if (minY === undefined || maxY === undefined) {
      const span = hi - lo;
      if (minY === undefined) lo = Math.floor(lo - span * 0.1);
      if (maxY === undefined) hi = Math.ceil(hi + span * 0.1);
    }

    const n = timestamps.length;
    const xOf = (i: number) => (n <= 1 ? padL : padL + (i / (n - 1)) * innerW);
    const yOf = (v: number) => padT + innerH - ((v - lo) / (hi - lo)) * innerH;

    const computedPaths = series.map((s) => {
      const segments: string[] = [];
      let open = false;
      s.values.forEach((v, idx) => {
        if (v === null || !Number.isFinite(v)) {
          open = false;
          return;
        }
        const x = xOf(idx).toFixed(1);
        const y = Math.max(padT, Math.min(padT + innerH, yOf(v))).toFixed(1);
        segments.push(`${open ? "L" : "M"}${x},${y}`);
        open = true;
      });
      return { ...s, d: segments.join(" ") };
    });

    return { yMin: lo, yMax: hi, paths: computedPaths };
  }, [series, timestamps, minY, maxY, innerW, innerH]);

  const n = timestamps.length;
  const gridTicks = [0, 0.5, 1];
  const activeIdx = hoverIdx !== null && hoverIdx < n ? hoverIdx : n > 0 ? n - 1 : null;

  return (
    <div className="bg-slate-50/70 rounded-xl border border-slate-200/80 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
        <span className="text-xs font-bold text-slate-800">{title}</span>
        <div className="flex flex-wrap items-center gap-3 text-[11px]">
          {series.map((s) => {
            const val = activeIdx !== null ? s.values[activeIdx] : null;
            return (
              <span key={s.key} className="inline-flex items-center gap-1.5 font-mono text-slate-700">
                <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: s.color }} />
                <span className="font-sans text-slate-500">{s.label}:</span>
                <strong>{val !== null && val !== undefined ? `${val}${s.unit}` : "--"}</strong>
              </span>
            );
          })}
          {activeIdx !== null && (
            <span className="font-mono text-[10px] text-slate-400">
              {formatTs(timestamps[activeIdx])}
            </span>
          )}
        </div>
      </div>

      {n === 0 ? (
        <div className="h-32 flex items-center justify-center text-xs text-slate-400">{emptyText}</div>
      ) : (
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="w-full h-auto select-none overflow-visible"
          onMouseLeave={() => setHoverIdx(null)}
          onMouseMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const relX = ((e.clientX - rect.left) / rect.width) * width;
            const ratio = Math.max(0, Math.min(1, (relX - padL) / innerW));
            setHoverIdx(Math.round(ratio * (n - 1)));
          }}
        >
          {/* Horizontal grid lines */}
          {gridTicks.map((t) => {
            const y = padT + innerH * (1 - t);
            const labelVal = Math.round(yMin + (yMax - yMin) * t);
            return (
              <g key={t}>
                <line x1={padL} y1={y} x2={width - padR} y2={y} stroke="#e2e8f0" strokeDasharray="3,3" />
                <text x={padL - 6} y={y + 3} textAnchor="end" fontSize="10" fill="#64748b" fontFamily="monospace">
                  {labelVal}
                </text>
              </g>
            );
          })}

          {/* X-axis start/mid/end labels */}
          {[0, Math.floor((n - 1) / 2), n - 1].map((idx, i) => {
            const x = n <= 1 ? padL : padL + (idx / (n - 1)) * innerW;
            const anchor = i === 0 ? "start" : i === 2 ? "end" : "middle";
            return (
              <text
                key={`${idx}-${i}`}
                x={x}
                y={height - 6}
                textAnchor={anchor}
                fontSize="10"
                fill="#94a3b8"
                fontFamily="monospace"
              >
                {formatTs(timestamps[idx])}
              </text>
            );
          })}

          {/* Series paths */}
          {paths.map((p) =>
            p.d ? (
              <path
                key={p.key}
                d={p.d}
                fill="none"
                stroke={p.color}
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            ) : null
          )}

          {/* Hover crosshair */}
          {hoverIdx !== null && hoverIdx < n && (
            <line
              x1={n <= 1 ? padL : padL + (hoverIdx / (n - 1)) * innerW}
              y1={padT}
              x2={n <= 1 ? padL : padL + (hoverIdx / (n - 1)) * innerW}
              y2={padT + innerH}
              stroke="#94a3b8"
              strokeWidth="1"
              strokeDasharray="2,2"
            />
          )}
        </svg>
      )}
    </div>
  );
};
