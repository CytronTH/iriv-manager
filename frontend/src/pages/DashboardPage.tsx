import React, { useCallback, useEffect, useState } from "react";
import {
  RefreshCw,
  Power,
  RotateCcw,
  Cpu,
  Activity,
  ArrowDownLeft,
  ArrowUpRight,
  Clock,
  Lock,
  TrendingUp,
  Gauge,
  Save,
} from "lucide-react";
import {
  api,
  type FullStatus,
  type SimQuotaStatus,
  type TelemetryHistoryResponse,
  type UserInfo,
} from "../api/client";
import { SignalGauge } from "../components/SignalGauge";
import { SimulatorBar } from "../components/SimulatorBar";
import { SimSoftResetButton } from "../components/SimSoftResetButton";
import { TrendChart } from "../components/TrendChart";
import type { PageId } from "../components/Layout";
import {
  DEFAULT_SOFT_REBOOT_COOLDOWN_SEC,
  useSoftRebootCooldown,
} from "../hooks/useSoftRebootCooldown";
import { useI18n } from "../i18n";

function formatBytes(bytes: number): string {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let val = bytes;
  let i = 0;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i += 1;
  }
  return `${val.toFixed(i === 0 ? 0 : 2)} ${units[i]}`;
}

function formatUptime(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}h ${m}m ${s}s`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

export const DashboardPage: React.FC<{
  user: UserInfo;
  onNavigate: (page: PageId) => void;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ user, onNavigate, notify }) => {
  const { t } = useI18n();
  const isAdmin = user.role === "admin";
  const [status, setStatus] = useState<FullStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [historyRange, setHistoryRange] = useState<"24h" | "7d" | "30d">("24h");
  const [history, setHistory] = useState<TelemetryHistoryResponse | null>(null);
  const [quota, setQuota] = useState<SimQuotaStatus | null>(null);
  const [quotaEnabled, setQuotaEnabled] = useState(false);
  const [quotaGb, setQuotaGb] = useState(20);
  const [resetDay, setResetDay] = useState(1);
  const [savingQuota, setSavingQuota] = useState(false);
  const { cooldown: rebootCooldown, startCooldown, syncFromServer } = useSoftRebootCooldown();

  const loadStatus = useCallback(async () => {
    try {
      const data = await api.getStatus();
      setStatus(data);
      syncFromServer(data.soft_reboot_cooldown_remaining);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load status");
    } finally {
      setLoading(false);
    }
  }, [notify, syncFromServer]);

  useEffect(() => {
    loadStatus();
    const timer = setInterval(loadStatus, 3500);
    return () => clearInterval(timer);
  }, [loadStatus]);

  useEffect(() => {
    api.getTelemetryHistory(historyRange).then(setHistory).catch(() => {});
  }, [historyRange]);

  const loadQuota = useCallback(async () => {
    try {
      const q = await api.getSimQuota();
      setQuota(q);
      setQuotaEnabled(q.config.quota_enabled);
      setQuotaGb(q.config.quota_gb);
      setResetDay(q.config.reset_day);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    loadQuota();
  }, [loadQuota]);

  const handleSaveQuota = async () => {
    if (!isAdmin || !quota) return;
    setSavingQuota(true);
    try {
      const res = await api.updateSimQuota({
        enabled: true,
        quota_enabled: quotaEnabled,
        quota_gb: quotaGb,
        reset_day: resetDay,
        warn_percent: quota.config.warn_percent,
        crit_percent: quota.config.crit_percent,
      });
      setQuota(res.data);
      notify("success", res.message);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to save SIM quota");
    } finally {
      setSavingQuota(false);
    }
  };

  const handleResetQuota = async () => {
    if (!isAdmin || !window.confirm(t("simQuotaConfirmReset"))) return;
    setSavingQuota(true);
    try {
      const res = await api.resetSimQuota();
      setQuota(res.data);
      notify("success", res.message);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Reset quota failed");
    } finally {
      setSavingQuota(false);
    }
  };

  const runAction = async (kind: "connect" | "reboot" | "hard") => {
    if (kind === "reboot" && rebootCooldown > 0) return;
    if (kind === "hard" && !window.confirm(t("confirmHardReset"))) return;
    setActionBusy(kind);
    try {
      if (kind === "reboot") {
        const res = await api.softReboot();
        if (res.ok) {
          startCooldown(res.data?.cooldown_remaining ?? DEFAULT_SOFT_REBOOT_COOLDOWN_SEC);
        } else if (res.data?.cooldown_remaining) {
          startCooldown(res.data.cooldown_remaining);
        }
        notify(res.ok ? "success" : "warn", res.message);
      } else {
        const res =
          kind === "connect" ? await api.connectActive() : await api.hardResetGpio();
        notify(res.ok ? "success" : "error", res.message);
      }
      await loadStatus();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Action failed");
    } finally {
      setActionBusy(null);
    }
  };

  if (loading && !status) {
    return <div className="text-sm text-slate-500 py-12 text-center">{t("loading")}</div>;
  }
  if (!status) return null;

  const stateMeta = (() => {
    switch (status.connection_state) {
      case "CONNECTED":
        return { label: t("stateConnected"), dot: "bg-emerald-500", badge: "bg-emerald-50 text-emerald-700 border-emerald-200" };
      case "SEARCHING":
        return { label: t("stateSearching"), dot: "bg-sky-500 animate-pulse", badge: "bg-sky-50 text-sky-700 border-sky-200" };
      case "SIM_LOCKED":
        return { label: t("stateSimLocked"), dot: "bg-amber-500", badge: "bg-amber-50 text-amber-800 border-amber-200" };
      case "NO_SIM":
        return { label: t("stateNoSim"), dot: "bg-rose-500", badge: "bg-rose-50 text-rose-700 border-rose-200" };
      case "MODEM_OFFLINE":
        return { label: t("stateOffline"), dot: "bg-rose-600", badge: "bg-rose-50 text-rose-700 border-rose-200" };
      default:
        return { label: t("stateDisconnected"), dot: "bg-slate-400", badge: "bg-slate-100 text-slate-700 border-slate-200" };
    }
  })();

  const routingLabel =
    status.routing_mode === "cellular_primary"
      ? t("routingCellPrimary")
      : status.routing_mode === "custom"
      ? t("routingCustom")
      : t("routingEthPrimary");

  return (
    <div>
      {status.mode === "mock" && <SimulatorBar onChanged={loadStatus} notify={notify} />}

      {status.connection_state === "SIM_LOCKED" && (
        <div className="mb-5 flex items-center justify-between gap-3 bg-amber-50 border border-amber-300 rounded-2xl p-4 text-amber-950">
          <div className="flex items-center gap-2.5 text-sm font-medium">
            <Lock className="w-5 h-5 text-amber-600 shrink-0" />
            <span>{t("simPinLockedBanner")}</span>
          </div>
          <button
            onClick={() => onNavigate("sim")}
            className="px-3.5 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold shrink-0 cursor-pointer"
          >
            {t("unlockSimBtn")}
          </button>
        </div>
      )}

      {/* Hero Connection Overview Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs mb-6">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4 pb-5 border-b border-slate-100">
          <div>
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-lg font-bold text-slate-900">{t("connOverview")}</h2>
              <span className={`inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-semibold border ${stateMeta.badge}`}>
                <span className={`w-2 h-2 rounded-full ${stateMeta.dot}`} />
                {stateMeta.label}
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-1">
              {status.modem.manufacturer} {status.modem.model} • {status.modem.port}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              disabled={actionBusy !== null}
              onClick={() => runAction("connect")}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${actionBusy === "connect" ? "animate-spin" : ""}`} />
              {t("btnReconnect")}
            </button>
            <button
              disabled={actionBusy !== null || rebootCooldown > 0}
              onClick={() => runAction("reboot")}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold transition disabled:opacity-50 cursor-pointer disabled:cursor-not-allowed"
            >
              <RotateCcw className={`w-3.5 h-3.5 ${actionBusy === "reboot" ? "animate-spin" : ""}`} />
              <span className="tabular-nums">
                {rebootCooldown > 0 ? `${t("btnSoftReboot")} (${rebootCooldown}s)` : t("btnSoftReboot")}
              </span>
            </button>
            <button
              disabled={actionBusy !== null}
              onClick={() => runAction("hard")}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
            >
              <Power className="w-3.5 h-3.5" />
              {t("btnHardReset")}
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4 pt-5">
          <div>
            <p className="text-xs text-slate-500">{t("cellularIp")}</p>
            <p className="font-mono text-base font-bold text-slate-900 mt-0.5">
              {status.cellular_ip || "--"}
            </p>
            <p className="text-[11px] text-slate-400 font-mono">
              {status.cellular_interface?.name || "usb0"} ({status.cellular_interface?.ip_mode?.toUpperCase() || "DHCP"})
            </p>
          </div>

          <div>
            <p className="text-xs text-slate-500">{t("pdpIp")}</p>
            <p className="font-mono text-sm font-semibold text-slate-800 mt-1">
              {status.pdp_ip || "--"}
            </p>
          </div>

          <div>
            <p className="text-xs text-slate-500">{t("carrier")}</p>
            <p className="text-sm font-semibold text-slate-900 mt-1">
              {status.network_registration.operator || "--"}
            </p>
            <p className="text-[11px] text-slate-400">{status.network_registration.registration}</p>
          </div>

          <div>
            <p className="text-xs text-slate-500">{t("networkTech")}</p>
            <p className="text-sm font-semibold text-slate-900 mt-1">{status.signal.rat || "--"}</p>
            <p className="text-[11px] text-slate-400 font-mono">{status.signal.band || "--"}</p>
          </div>

          <div>
            <p className="text-xs text-slate-500">{t("activeProfile")}</p>
            <p className="text-sm font-semibold text-emerald-700 mt-1 truncate">
              {status.active_profile?.name || "--"}
            </p>
            <p className="text-[11px] text-slate-400 font-mono truncate">
              APN: {status.active_profile?.apn || "--"}
            </p>
          </div>

          <div>
            <p className="text-xs text-slate-500">{t("uptime")}</p>
            <p className="font-mono text-sm font-semibold text-slate-900 mt-1 flex items-center gap-1">
              <Clock className="w-3.5 h-3.5 text-slate-400" />
              {formatUptime(status.uptime_seconds)}
            </p>
          </div>
        </div>
      </div>

      {/* Main 2-column grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <div className="lg:col-span-7">
          <SignalGauge signal={status.signal} />
        </div>

        <div className="lg:col-span-5 flex flex-col gap-6">
          {/* SIM & Modem Identity */}
          <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
            <div className="flex items-center gap-2 mb-3.5">
              <Cpu className="w-5 h-5 text-slate-700" />
              <h3 className="font-semibold text-slate-900">{t("simModemTitle")}</h3>
            </div>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 text-xs">
              <div>
                <dt className="text-slate-500">{t("simState")}</dt>
                <dd className="mt-0.5 flex flex-wrap items-center gap-1.5">
                  <span
                    className={`font-mono font-semibold ${
                      status.sim.state === "NOT INSERTED"
                        ? "text-rose-600"
                        : status.sim.state === "READY"
                        ? "text-emerald-700"
                        : "text-slate-900"
                    }`}
                  >
                    {status.sim.state}
                  </span>
                  {(status.sim.state === "NOT INSERTED" ||
                    (rebootCooldown > 0 &&
                      status.sim.state !== "READY" &&
                      status.sim.state !== "SIM PIN" &&
                      status.sim.state !== "SIM PUK")) && (
                    <SimSoftResetButton
                      busy={actionBusy === "reboot"}
                      cooldown={rebootCooldown}
                      onTrigger={() => runAction("reboot")}
                    />
                  )}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">{t("usbMode")}</dt>
                <dd className="font-mono font-semibold text-slate-900 mt-0.5">{status.modem.usb_mode}</dd>
              </div>
              <div className="col-span-2">
                <dt className="text-slate-500">ICCID</dt>
                <dd className="font-mono text-slate-800 mt-0.5 break-all">{status.sim.iccid || "--"}</dd>
              </div>
              <div>
                <dt className="text-slate-500">IMEI</dt>
                <dd className="font-mono text-slate-800 mt-0.5">{status.modem.imei || "--"}</dd>
              </div>
              <div>
                <dt className="text-slate-500">IMSI</dt>
                <dd className="font-mono text-slate-800 mt-0.5">{status.sim.imsi || "--"}</dd>
              </div>
              <div>
                <dt className="text-slate-500">{t("firmware")}</dt>
                <dd className="font-mono text-slate-800 mt-0.5 truncate">{status.modem.firmware || "--"}</dd>
              </div>
              <div>
                <dt className="text-slate-500">{t("driver")}</dt>
                <dd className="font-mono text-slate-800 mt-0.5 uppercase">{status.modem.driver}</dd>
              </div>
            </dl>
          </div>

          {/* Traffic & Failover Summary */}
          <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
            <div className="flex items-center gap-2 mb-3.5">
              <Activity className="w-5 h-5 text-sky-600" />
              <h3 className="font-semibold text-slate-900">{t("trafficRoutingTitle")}</h3>
            </div>
            <div className="grid grid-cols-2 gap-3 mb-3">
              <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
                <div className="flex items-center gap-1.5 text-xs text-slate-500">
                  <ArrowDownLeft className="w-3.5 h-3.5 text-emerald-600" />
                  {t("receivedData")}
                </div>
                <p className="font-mono text-sm font-bold text-slate-900 mt-1">
                  {formatBytes(status.cellular_interface?.rx_bytes || 0)}
                </p>
              </div>
              <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
                <div className="flex items-center gap-1.5 text-xs text-slate-500">
                  <ArrowUpRight className="w-3.5 h-3.5 text-sky-600" />
                  {t("transmittedData")}
                </div>
                <p className="font-mono text-sm font-bold text-slate-900 mt-1">
                  {formatBytes(status.cellular_interface?.tx_bytes || 0)}
                </p>
              </div>
            </div>
            <div className="flex items-center justify-between text-xs pt-2 border-t border-slate-100">
              <span className="text-slate-500">{t("routingModeLabel")}</span>
              <span className="font-semibold text-slate-800">{routingLabel}</span>
            </div>
          </div>
        </div>
      </div>

      {/* 4G Signal Trends & Monthly SIM Data Quota (v1.2) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <div className="lg:col-span-7 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <TrendingUp className="w-4 h-4 text-emerald-600" />
              <h3 className="font-semibold text-slate-900 text-sm">{t("telemetry4gTrendsTitle")}</h3>
            </div>
            <div className="flex gap-1">
              {(["24h", "7d", "30d"] as const).map((r) => (
                <button
                  key={r}
                  type="button"
                  onClick={() => setHistoryRange(r)}
                  className={`px-2 py-0.5 rounded-lg text-xs font-semibold cursor-pointer ${
                    historyRange === r ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {r}
                </button>
              ))}
            </div>
          </div>
          {history && (
            <TrendChart
              title="4G RSRP (dBm) & SINR (dB)"
              timestamps={history.samples.map((s) => s.ts_epoch)}
              series={[
                { key: "rsrp", label: "RSRP", color: "#10b981", unit: " dBm", values: history.samples.map((s) => s.rsrp) },
                { key: "sinr", label: "SINR", color: "#6366f1", unit: " dB", values: history.samples.map((s) => s.sinr) },
              ]}
            />
          )}
        </div>

        {quota && (
          <div className="lg:col-span-5 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3.5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Gauge className="w-4 h-4 text-indigo-600" />
                <h3 className="font-semibold text-slate-900 text-sm">{t("simQuotaTitle")}</h3>
              </div>
              <span className="font-mono text-[11px] text-slate-500">Cycle: {quota.billing_cycle}</span>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-baseline justify-between text-xs">
                <span className="font-mono font-bold text-slate-900">
                  {quota.used_gb} GB / {quota.quota_gb} GB
                </span>
                <span className="font-mono font-semibold text-slate-600">{quota.used_percent}%</span>
              </div>
              <div className="w-full h-2.5 bg-slate-100 rounded-full overflow-hidden">
                <div
                  className={`h-full transition-all ${
                    quota.status === "critical"
                      ? "bg-rose-500"
                      : quota.status === "warning"
                      ? "bg-amber-500"
                      : "bg-emerald-500"
                  }`}
                  style={{ width: `${Math.min(100, quota.used_percent)}%` }}
                />
              </div>
              <p className="text-[11px] font-mono text-slate-500">
                Rx: {formatBytes(quota.rx_bytes)} • Tx: {formatBytes(quota.tx_bytes)}
              </p>
            </div>

            {isAdmin && (
              <div className="pt-2 border-t border-slate-100 space-y-2.5 text-xs">
                <label className="inline-flex items-center gap-2 font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={quotaEnabled}
                    onChange={(e) => setQuotaEnabled(e.target.checked)}
                  />
                  {t("simQuotaEnableLabel")}
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] text-slate-500 mb-0.5">Quota (GB)</label>
                    <input
                      type="number"
                      step={0.5}
                      min={0.5}
                      value={quotaGb}
                      onChange={(e) => setQuotaGb(Number(e.target.value))}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-500 mb-0.5">Reset Day (1–28)</label>
                    <input
                      type="number"
                      min={1}
                      max={28}
                      value={resetDay}
                      onChange={(e) => setResetDay(Number(e.target.value))}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono text-xs"
                    />
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={savingQuota}
                    onClick={handleSaveQuota}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                  >
                    <Save className="w-3.5 h-3.5" />
                    {t("save")}
                  </button>
                  <button
                    type="button"
                    disabled={savingQuota}
                    onClick={handleResetQuota}
                    className="px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold cursor-pointer"
                  >
                    {t("simQuotaResetBtn")}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Recent Events */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-semibold text-slate-900">{t("recentEvents")}</h3>
          <button
            onClick={() => onNavigate("watchdog")}
            className="text-xs font-semibold text-emerald-700 hover:underline cursor-pointer"
          >
            {t("navWatchdog")} →
          </button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-500 border-b border-slate-100">
                <th className="py-2 pr-3 font-medium">Time</th>
                <th className="py-2 pr-3 font-medium">Level</th>
                <th className="py-2 pr-3 font-medium">Category</th>
                <th className="py-2 font-medium">Message</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {status.recent_logs.map((log) => (
                <tr key={log.id}>
                  <td className="py-2 pr-3 font-mono text-slate-500 whitespace-nowrap">
                    {new Date(log.timestamp).toLocaleTimeString()}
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
