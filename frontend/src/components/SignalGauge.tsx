import React from "react";
import { Signal } from "lucide-react";
import { useI18n } from "../i18n";

interface SignalProps {
  signal: {
    csq: number | null;
    rssi_dbm: number | null;
    rsrp: number | null;
    rsrq: number | null;
    sinr: number | null;
    rat: string;
    band: string;
    pci: number | null;
    cell_id: string;
    quality: string;
  };
}

function clampPct(value: number | null, min: number, max: number): number {
  if (value === null) return 0;
  return Math.max(0, Math.min(100, Math.round(((value - min) / (max - min)) * 100)));
}

function barColor(pct: number): string {
  if (pct >= 75) return "bg-emerald-500";
  if (pct >= 50) return "bg-sky-500";
  if (pct >= 25) return "bg-amber-500";
  return "bg-rose-500";
}

export const SignalGauge: React.FC<SignalProps> = ({ signal }) => {
  const { t } = useI18n();

  const qualityBadge = () => {
    switch (signal.quality) {
      case "EXCELLENT":
        return { label: t("signalExcellent"), cls: "bg-emerald-100 text-emerald-800 border-emerald-200", bars: 5 };
      case "GOOD":
        return { label: t("signalGood"), cls: "bg-sky-100 text-sky-800 border-sky-200", bars: 4 };
      case "FAIR":
        return { label: t("signalFair"), cls: "bg-amber-100 text-amber-800 border-amber-200", bars: 3 };
      case "POOR":
        return { label: t("signalPoor"), cls: "bg-rose-100 text-rose-800 border-rose-200", bars: 1 };
      default:
        return { label: t("signalNone"), cls: "bg-slate-100 text-slate-600 border-slate-200", bars: 0 };
    }
  };

  const badge = qualityBadge();
  const metrics = [
    {
      name: "RSSI",
      value: signal.rssi_dbm !== null ? `${signal.rssi_dbm} dBm` : "--",
      pct: clampPct(signal.rssi_dbm, -113, -51),
      tip: t("rssiTip"),
    },
    {
      name: "RSRP",
      value: signal.rsrp !== null ? `${signal.rsrp} dBm` : "--",
      pct: clampPct(signal.rsrp, -125, -65),
      tip: t("rsrpTip"),
    },
    {
      name: "RSRQ",
      value: signal.rsrq !== null ? `${signal.rsrq} dB` : "--",
      pct: clampPct(signal.rsrq, -20, -3),
      tip: t("rsrqTip"),
    },
    {
      name: "SINR",
      value: signal.sinr !== null ? `${signal.sinr} dB` : "--",
      pct: clampPct(signal.sinr, -5, 25),
      tip: t("sinrTip"),
    },
  ];

  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <Signal className="w-5 h-5 text-emerald-600" />
          <h3 className="font-semibold text-slate-900">{t("signalTitle")}</h3>
        </div>
        <div className="flex items-center gap-3">
          {/* 5-bar RF visual indicator */}
          <div className="flex items-end gap-0.5 h-5" aria-label={badge.label}>
            {[1, 2, 3, 4, 5].map((n) => (
              <span
                key={n}
                style={{ height: `${n * 4}px` }}
                className={`w-1.5 rounded-xs ${
                  n <= badge.bars
                    ? badge.bars >= 4
                      ? "bg-emerald-500"
                      : badge.bars === 3
                      ? "bg-amber-500"
                      : "bg-rose-500"
                    : "bg-slate-200"
                }`}
              />
            ))}
          </div>
          <span className={`text-xs font-semibold px-2.5 py-1 rounded-full border ${badge.cls}`}>
            {badge.label}
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        {metrics.map((m) => (
          <div key={m.name} className="bg-slate-50 rounded-xl p-3 border border-slate-100">
            <div className="flex items-baseline justify-between mb-1.5">
              <span className="text-xs font-semibold text-slate-500 tracking-wide">{m.name}</span>
              <span className="font-mono text-sm font-semibold text-slate-900">{m.value}</span>
            </div>
            <div className="w-full h-2 bg-slate-200 rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-500 ${barColor(m.pct)}`}
                style={{ width: `${m.pct}%` }}
              />
            </div>
            <p className="text-[11px] text-slate-500 mt-1.5">{m.tip}</p>
          </div>
        ))}
      </div>

      <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap gap-x-6 gap-y-1 text-xs text-slate-600">
        <span>
          RAT: <strong className="font-mono text-slate-900">{signal.rat || "--"}</strong>
        </span>
        <span>
          Band: <strong className="font-mono text-slate-900">{signal.band || "--"}</strong>
        </span>
        <span>
          CSQ: <strong className="font-mono text-slate-900">{signal.csq ?? "--"}</strong>
        </span>
        {signal.cell_id && (
          <span>
            Cell ID: <strong className="font-mono text-slate-900">{signal.cell_id}</strong>
          </span>
        )}
        {signal.pci !== null && (
          <span>
            PCI: <strong className="font-mono text-slate-900">{signal.pci}</strong>
          </span>
        )}
      </div>
    </div>
  );
};
