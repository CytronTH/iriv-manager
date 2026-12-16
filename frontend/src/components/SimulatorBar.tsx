import React, { useEffect, useState } from "react";
import { FlaskConical, WifiOff, Wifi } from "lucide-react";
import { api, type SimulatorState } from "../api/client";
import { useI18n } from "../i18n";

export const SimulatorBar: React.FC<{
  onChanged: () => void;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ onChanged, notify }) => {
  const { t } = useI18n();
  const [sim, setSim] = useState<SimulatorState | null>(null);
  const [busy, setBusy] = useState(false);

  const loadSim = async () => {
    try {
      const res = await api.getSimulator();
      if (res.enabled && res.state) setSim(res.state);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadSim();
  }, []);

  if (!sim) return null;

  const update = async (patch: Record<string, unknown>) => {
    setBusy(true);
    try {
      const res = await api.updateSimulator(patch);
      setSim(res.state);
      onChanged();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Simulator update failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-amber-50 border border-amber-300/80 rounded-2xl p-4 mb-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-amber-950">
          <FlaskConical className="w-4 h-4 text-amber-700" />
          <span className="text-sm font-semibold">{t("simBarTitle")}</span>
          <span className="text-xs px-2 py-0.5 rounded-full bg-amber-200/70 text-amber-900 font-mono">
            {t("simPinHint")}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <select
            disabled={busy}
            value={sim.sim_state}
            onChange={(e) => update({ sim_state: e.target.value })}
            className="bg-white border border-amber-300 rounded-lg px-2.5 py-1.5 font-medium text-slate-800"
            aria-label="Simulated SIM state"
          >
            <option value="READY">SIM: READY</option>
            <option value="SIM PIN">SIM: PIN LOCKED (1234)</option>
            <option value="NOT INSERTED">SIM: NOT INSERTED</option>
          </select>

          <select
            disabled={busy}
            value={sim.signal_preset}
            onChange={(e) => update({ signal_preset: e.target.value })}
            className="bg-white border border-amber-300 rounded-lg px-2.5 py-1.5 font-medium text-slate-800"
            aria-label="Simulated Signal Preset"
          >
            <option value="EXCELLENT">Signal: EXCELLENT (-74 dBm)</option>
            <option value="GOOD">Signal: GOOD (-86 dBm)</option>
            <option value="FAIR">Signal: FAIR (-99 dBm)</option>
            <option value="POOR">Signal: POOR (-112 dBm)</option>
            <option value="NO_SIGNAL">Signal: NO SIGNAL</option>
          </select>

          <button
            disabled={busy}
            onClick={() => update({ simulate_outage: !sim.simulate_outage })}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition cursor-pointer ${
              sim.simulate_outage
                ? "bg-rose-600 text-white hover:bg-rose-700"
                : "bg-white border border-amber-300 text-slate-800 hover:bg-amber-100"
            }`}
          >
            {sim.simulate_outage ? <WifiOff className="w-3.5 h-3.5" /> : <Wifi className="w-3.5 h-3.5" />}
            {sim.simulate_outage ? t("simOutageOn") : t("simOutageOff")}
          </button>
        </div>
      </div>
    </div>
  );
};
