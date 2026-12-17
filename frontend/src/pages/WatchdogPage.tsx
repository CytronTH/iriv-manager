import React, { useCallback, useEffect, useState } from "react";
import { ShieldAlert, Play, Download, Trash2, Save, Search } from "lucide-react";
import { api, type EventLog, type WatchdogConfig, type WatchdogStatus } from "../api/client";
import { useI18n } from "../i18n";

export const WatchdogPage: React.FC<{
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ notify }) => {
  const { t } = useI18n();
  const [wd, setWd] = useState<WatchdogStatus | null>(null);
  const [cfg, setCfg] = useState<WatchdogConfig | null>(null);
  const [targetsText, setTargetsText] = useState("");
  const [logs, setLogs] = useState<EventLog[]>([]);
  const [catFilter, setCatFilter] = useState("ALL");
  const [lvlFilter, setLvlFilter] = useState("ALL");
  const [search, setSearch] = useState("");
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [statusData, logData] = await Promise.all([
        api.getWatchdog(),
        api.listLogs({ limit: 150, category: catFilter, level: lvlFilter, search }),
      ]);
      setWd(statusData);
      setCfg((prev) => {
        if (!prev) {
          setTargetsText((statusData.config.ping_targets || []).join(", "));
          return statusData.config;
        }
        return prev;
      });
      setLogs(logData.logs);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load watchdog");
    }
  }, [catFilter, lvlFilter, search, notify]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    try {
      const targets = targetsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const nextCfg: WatchdogConfig = { ...cfg, ping_targets: targets };
      const res = await api.updateWatchdog(nextCfg);
      setCfg(nextCfg);
      notify("success", res.message);
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const handleCheckNow = async () => {
    setChecking(true);
    try {
      const res = await api.runWatchdogNow();
      setWd(res);
      notify(
        res.last_check_ok ? "success" : "warn",
        res.last_check_ok
          ? `Ping OK (${res.last_target}, ${res.last_rtt_ms ?? "-"} ms)`
          : `Check failed → ${res.last_action}`
      );
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Check failed");
    } finally {
      setChecking(false);
    }
  };

  const handleExportDiagnostics = async () => {
    try {
      const bundle = await api.exportDiagnostics();
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `iriv-manager-diagnostics-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.json`;
      a.click();
      URL.revokeObjectURL(url);
      notify("success", "Exported diagnostic bundle");
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Export failed");
    }
  };

  const handleClearLogs = async () => {
    if (!window.confirm("Clear all event logs?")) return;
    try {
      await api.clearLogs();
      notify("success", "Logs cleared");
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Clear failed");
    }
  };

  if (!wd || !cfg) {
    return <div className="text-sm text-slate-500 py-12 text-center">{t("loading")}</div>;
  }

  return (
    <div className="space-y-6">
      {/* Live Watchdog Status Banner */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-slate-100">
          <div>
            <div className="flex items-center gap-2">
              <ShieldAlert className="w-5 h-5 text-emerald-600" />
              <h2 className="font-bold text-slate-900">{t("watchdogTitle")}</h2>
            </div>
            <p className="text-xs text-slate-500 mt-1">{t("watchdogDesc")}</p>
          </div>
          <button
            disabled={checking}
            onClick={handleCheckNow}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
          >
            <Play className="w-3.5 h-3.5" />
            {t("checkNowBtn")}
          </button>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 pt-4 text-xs">
          <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
            <p className="text-slate-500">{t("lastCheck")}</p>
            <p className="font-mono font-semibold text-slate-900 mt-1">
              {wd.last_check_at ? new Date(wd.last_check_at).toLocaleTimeString() : "--"}
            </p>
            <p className="text-[11px] text-slate-500 font-mono">
              {wd.last_target ? `${wd.last_target} (${wd.last_rtt_ms ?? "--"} ms)` : ""}
            </p>
          </div>
          <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
            <p className="text-slate-500">{t("consecutiveFails")}</p>
            <p className="font-mono text-base font-bold text-slate-900 mt-1">
              {wd.consecutive_failures} / {wd.fail_threshold}
            </p>
          </div>
          <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
            <p className="text-slate-500">{t("lastAction")}</p>
            <p className="font-mono font-semibold text-emerald-700 mt-1 truncate">{wd.last_action}</p>
          </div>
          <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
            <p className="text-slate-500">{t("totalRecoveries")}</p>
            <p className="font-mono text-base font-bold text-slate-900 mt-1">{wd.total_recoveries}</p>
          </div>
        </div>
      </div>

      {/* Watchdog Settings Form */}
      <form
        onSubmit={handleSave}
        className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-4"
      >
        <div className="flex items-center justify-between">
          <label className="inline-flex items-center gap-2.5 text-sm font-semibold text-slate-900 cursor-pointer">
            <input
              type="checkbox"
              checked={cfg.enabled}
              onChange={(e) => setCfg({ ...cfg, enabled: e.target.checked })}
              className="w-4 h-4 rounded border-slate-300 text-emerald-600"
            />
            {t("watchdogTitle")} ({cfg.enabled ? t("enabled") : t("disabled")})
          </label>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="sm:col-span-2">
            <label className="block text-xs font-semibold text-slate-700 mb-1">{t("pingTargets")}</label>
            <input
              type="text"
              value={targetsText}
              onChange={(e) => setTargetsText(e.target.value)}
              placeholder="8.8.8.8, 1.1.1.1"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">{t("checkInterval")}</label>
            <input
              type="number"
              min={10}
              max={3600}
              value={cfg.interval_seconds}
              onChange={(e) => setCfg({ ...cfg, interval_seconds: Number(e.target.value) })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">{t("failThreshold")}</label>
            <input
              type="number"
              min={1}
              max={20}
              value={cfg.fail_threshold}
              onChange={(e) => setCfg({ ...cfg, fail_threshold: Number(e.target.value) })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2">
          <label className="flex items-center gap-2 text-xs text-slate-800 bg-slate-50 px-3.5 py-2.5 rounded-xl border border-slate-200/70 cursor-pointer">
            <input
              type="checkbox"
              checked={cfg.enable_interface_bounce}
              onChange={(e) => setCfg({ ...cfg, enable_interface_bounce: e.target.checked })}
              className="rounded border-slate-300 text-emerald-600"
            />
            {t("level1Toggle")}
          </label>
          <label className="flex items-center gap-2 text-xs text-slate-800 bg-slate-50 px-3.5 py-2.5 rounded-xl border border-slate-200/70 cursor-pointer">
            <input
              type="checkbox"
              checked={cfg.enable_soft_reset}
              onChange={(e) => setCfg({ ...cfg, enable_soft_reset: e.target.checked })}
              className="rounded border-slate-300 text-emerald-600"
            />
            {t("level2Toggle")}
          </label>
          <label className="flex items-center gap-2 text-xs text-slate-800 bg-slate-50 px-3.5 py-2.5 rounded-xl border border-slate-200/70 cursor-pointer">
            <input
              type="checkbox"
              checked={cfg.enable_hard_reset}
              onChange={(e) => setCfg({ ...cfg, enable_hard_reset: e.target.checked })}
              className="rounded border-slate-300 text-emerald-600"
            />
            {t("level3Toggle")}
          </label>
          <div className="flex items-center gap-2 bg-slate-50 px-3.5 py-2 rounded-xl border border-slate-200/70">
            <label className="text-xs text-slate-700 flex-1">{t("cooldownSec")}</label>
            <input
              type="number"
              min={30}
              max={7200}
              value={cfg.hard_reset_cooldown_seconds}
              onChange={(e) =>
                setCfg({ ...cfg, hard_reset_cooldown_seconds: Number(e.target.value) })
              }
              className="w-24 px-2.5 py-1 rounded-lg border border-slate-300 bg-white text-xs font-mono"
            />
          </div>
        </div>

        <button
          type="submit"
          disabled={saving}
          className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50 cursor-pointer"
        >
          <Save className="w-4 h-4" />
          {saving ? t("saving") : t("save")}
        </button>
      </form>

      {/* Event Logs */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <h3 className="font-semibold text-slate-900">{t("logsTitle")}</h3>
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={handleExportDiagnostics}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              {t("exportDiagBtn")}
            </button>
            <button
              onClick={handleClearLogs}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-xs font-semibold cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
              {t("clearLogsBtn")}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-2 mb-4">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("searchLogsPlaceholder")}
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs"
            />
          </div>
          <select
            value={catFilter}
            onChange={(e) => setCatFilter(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
          >
            <option value="ALL">{t("allCategories")}</option>
            <option value="SYSTEM">SYSTEM</option>
            <option value="MODEM">MODEM</option>
            <option value="NETWORK">NETWORK</option>
            <option value="WATCHDOG">WATCHDOG</option>
            <option value="REMOTE">REMOTE</option>
            <option value="TERMINAL">TERMINAL</option>
            <option value="AT">AT</option>
            <option value="AUTH">AUTH</option>
          </select>
          <select
            value={lvlFilter}
            onChange={(e) => setLvlFilter(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
          >
            <option value="ALL">{t("allLevels")}</option>
            <option value="INFO">INFO</option>
            <option value="WARN">WARN</option>
            <option value="ERROR">ERROR</option>
          </select>
        </div>

        <div className="overflow-x-auto max-h-[420px] overflow-y-auto">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-white">
              <tr className="text-left text-slate-500 border-b border-slate-200">
                <th className="py-2 pr-3">Timestamp</th>
                <th className="py-2 pr-3">Level</th>
                <th className="py-2 pr-3">Category</th>
                <th className="py-2">Message</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logs.map((log) => (
                <tr key={log.id} className="hover:bg-slate-50">
                  <td className="py-2 pr-3 font-mono text-slate-500 whitespace-nowrap">
                    {new Date(log.timestamp).toLocaleString()}
                  </td>
                  <td className="py-2 pr-3">
                    <span
                      className={`px-2 py-0.5 rounded-full font-semibold text-[10px] ${
                        log.level === "ERROR"
                          ? "bg-rose-100 text-rose-700"
                          : log.level === "WARN"
                          ? "bg-amber-100 text-amber-800"
                          : "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {log.level}
                    </span>
                  </td>
                  <td className="py-2 pr-3 font-mono text-slate-600">{log.category}</td>
                  <td className="py-2 text-slate-800">{log.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
