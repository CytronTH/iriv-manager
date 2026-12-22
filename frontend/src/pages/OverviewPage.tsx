import React, { useCallback, useEffect, useState } from "react";
import {
  Server,
  Cpu,
  HardDrive,
  Thermometer,
  MemoryStick,
  Radio,
  ArrowRight,
  Clock,
  Terminal,
  Sliders,
  Boxes,
  Cloud,
  TerminalSquare,
  Monitor,
  RotateCcw,
  Power,
  Sparkles,
  AlertTriangle,
  Layers,
  Wifi,
  WifiOff,
  Info,
  TrendingUp,
} from "lucide-react";
import { api, type SystemOverview, type TelemetryHistoryResponse, type UserInfo } from "../api/client";
import type { PageId } from "../components/Layout";
import { OledPreviewCanvas } from "../components/OledPreviewCanvas";
import { SimulatorBar } from "../components/SimulatorBar";
import { TrendChart } from "../components/TrendChart";
import { useI18n } from "../i18n";

function formatDuration(sec: number): string {
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (d > 0) return `${d}d ${h}h ${m}m`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m ${sec % 60}s`;
}

function gaugeColor(pct: number): string {
  if (pct >= 85) return "bg-rose-500";
  if (pct >= 65) return "bg-amber-500";
  return "bg-emerald-500";
}

export const OverviewPage: React.FC<{
  user: UserInfo;
  onNavigate: (page: PageId) => void;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ user, onNavigate, notify }) => {
  const { t } = useI18n();
  const [overview, setOverview] = useState<SystemOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [powerModal, setPowerModal] = useState<"reboot" | "shutdown" | null>(null);
  const [powerBusy, setPowerBusy] = useState(false);
  const [historyRange, setHistoryRange] = useState<"24h" | "7d" | "30d">("24h");
  const [history, setHistory] = useState<TelemetryHistoryResponse | null>(null);
  const isAdmin = user.role === "admin";

  const loadOverview = useCallback(async () => {
    try {
      const data = await api.getSystemOverview();
      setOverview(data);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load system overview");
    } finally {
      setLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    loadOverview();
    const timer = setInterval(loadOverview, 4000);
    return () => clearInterval(timer);
  }, [loadOverview]);

  useEffect(() => {
    api
      .getTelemetryHistory(historyRange)
      .then(setHistory)
      .catch(() => {});
  }, [historyRange]);

  const handleConfirmPowerAction = async () => {
    if (!powerModal) return;
    setPowerBusy(true);
    try {
      const res =
        powerModal === "reboot" ? await api.rebootSystem() : await api.shutdownSystem();
      notify("warn", res.message);
      setPowerModal(null);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Power action failed");
    } finally {
      setPowerBusy(false);
    }
  };

  if (loading && !overview) {
    return <div className="text-sm text-slate-500 py-12 text-center">{t("loading")}</div>;
  }
  if (!overview) return null;

  const { system, modules } = overview;
  const cellularMod = modules.find((m) => m.id === "cellular");
  const remoteMod = modules.find((m) => m.id === "remote");
  const oledMod = modules.find((m) => m.id === "oled");
  const tempPct = system.temperature_c !== null ? Math.min(100, Math.round((system.temperature_c / 85) * 100)) : 0;
  const caps = system.capabilities;
  const showAiHatRow = Boolean(caps?.has_ai_hat_slot || system.ai_hat?.detected);
  const nrSvc = overview.nodered_service;
  const nrHasConflict = Boolean(nrSvc?.active && (nrSvc.oled_conflict || nrSvc.wifi_conflict));
  const nrStockOnlyRunning = Boolean(nrSvc?.active && !nrHasConflict && !nrSvc.has_custom_flows);

  return (
    <div className="space-y-6">
      {overview.mode === "mock" && <SimulatorBar onChanged={loadOverview} notify={notify} />}

      {/* Board Identity Hero */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4 pb-5 border-b border-slate-100">
          <div className="flex items-start gap-3.5">
            <div className="w-11 h-11 rounded-2xl bg-slate-900 text-emerald-400 flex items-center justify-center shrink-0">
              <Server className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900">{t("overviewTitle")}</h2>
              <p className="text-xs text-slate-500 mt-0.5">{t("overviewSubtitle")}</p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-slate-100 text-slate-700 font-mono">
              <Clock className="w-3.5 h-3.5 text-slate-500" />
              {t("systemUptime")}: <strong>{formatDuration(system.system_uptime_seconds)}</strong>
            </span>
            <button
              type="button"
              onClick={() => setPowerModal("reboot")}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-50 hover:bg-amber-100 border border-amber-200 text-amber-800 font-semibold cursor-pointer transition-colors"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              {t("rebootBoardBtn")}
            </button>
            <button
              type="button"
              disabled={!isAdmin}
              title={!isAdmin ? t("powerShutdownAdminOnly") : undefined}
              onClick={() => isAdmin && setPowerModal("shutdown")}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-rose-50 hover:bg-rose-100 border border-rose-200 text-rose-700 font-semibold cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed transition-colors"
            >
              <Power className="w-3.5 h-3.5" />
              {t("shutdownBoardBtn")}
            </button>
          </div>
        </div>

        <dl className="grid grid-cols-2 lg:grid-cols-3 gap-4 pt-4 text-xs">
          <div>
            <dt className="text-slate-500">{t("boardInfoTitle")}</dt>
            <dd className="font-semibold text-slate-900 mt-0.5">
              {system.board_sku || system.board_model}
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Hostname</dt>
            <dd className="font-mono font-semibold text-slate-900 mt-0.5">{system.hostname}</dd>
          </div>
          <div>
            <dt className="text-slate-500">{t("boardSerialLabel")}</dt>
            <dd className="font-mono font-semibold text-slate-900 mt-0.5">
              {system.serial_number || "—"}
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">OS</dt>
            <dd className="text-slate-800 mt-0.5 truncate">{system.os_name}</dd>
          </div>
          <div>
            <dt className="text-slate-500">Kernel / Arch</dt>
            <dd className="font-mono text-slate-800 mt-0.5">
              {system.kernel} ({system.architecture})
            </dd>
          </div>
          {showAiHatRow && (
            <div>
              <dt className="text-slate-500">{t("aiHatLabel")}</dt>
              <dd className="mt-0.5">
                {system.ai_hat?.detected ? (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-violet-100 text-violet-800 font-semibold font-mono text-[11px]">
                    <Sparkles className="w-3 h-3" />
                    {system.ai_hat.model}
                    {system.ai_hat.firmware ? ` • FW ${system.ai_hat.firmware}` : ""}
                  </span>
                ) : (
                  <span className="text-slate-400">{t("aiHatNotDetected")}</span>
                )}
              </dd>
            </div>
          )}
        </dl>

        {caps && (
          <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-slate-500 font-medium mr-1">{t("boardCapabilitiesLabel")}:</span>
            {caps.has_rtc_pcf85063 && (
              <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200 font-medium">
                PCF85063 RTC
              </span>
            )}
            {caps.has_adc_ads1115 && (
              <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200 font-medium">
                ADS1115 ADC
              </span>
            )}
            {system.board_family === "edgeai" && (
              <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200 font-medium">
                Dual GbE
              </span>
            )}
            {caps.has_pwm_lighting && (
              <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200 font-medium">
                PWM L0/L1
              </span>
            )}
            <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200 font-medium">
              {caps.has_rs232 ? "RS485 & RS232" : "RS485"}
            </span>
            {caps.has_wifi ? (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 font-medium">
                <Wifi className="w-3 h-3" />
                Wi-Fi
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-slate-100 text-slate-500 border border-slate-200 font-medium">
                <WifiOff className="w-3 h-3" />
                No Wi-Fi
              </span>
            )}
          </div>
        )}

        {nrHasConflict && nrSvc && (
          <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 text-amber-800">
              <Layers className="w-4 h-4 text-amber-600 shrink-0" />
              <span>
                <strong>{t("noderedSvcBannerConflict")}</strong>
                {nrSvc.memory_mb != null ? ` (${nrSvc.memory_mb} MB RAM)` : ""}
              </span>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("settings")}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-100 hover:bg-amber-200 text-amber-900 font-semibold cursor-pointer"
            >
              {t("noderedSvcManageLink")}
              <ArrowRight className="w-3 h-3" />
            </button>
          </div>
        )}

        {nrStockOnlyRunning && nrSvc && (
          <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 text-slate-600">
              <Info className="w-4 h-4 text-sky-600 shrink-0" />
              <span>
                {t("noderedSvcBannerInfo")}
                {nrSvc.memory_mb != null ? ` (${nrSvc.memory_mb} MB RAM)` : ""}
              </span>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("settings")}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
            >
              {t("noderedSvcManageLink")}
              <ArrowRight className="w-3 h-3" />
            </button>
          </div>
        )}
      </div>

      {/* Power Action Confirmation Modal */}
      {powerModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl border border-slate-200 shadow-xl max-w-md w-full p-6 space-y-4">
            <div className="flex items-start gap-3">
              <div
                className={`w-10 h-10 rounded-xl flex items-center justify-center shrink-0 ${
                  powerModal === "shutdown"
                    ? "bg-rose-100 text-rose-700"
                    : "bg-amber-100 text-amber-700"
                }`}
              >
                <AlertTriangle className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  {powerModal === "shutdown"
                    ? t("powerConfirmShutdownTitle")
                    : t("powerConfirmRebootTitle")}
                </h3>
                <p className="text-xs text-slate-600 mt-1 leading-relaxed">
                  {powerModal === "shutdown"
                    ? t("powerConfirmShutdownDesc")
                    : t("powerConfirmRebootDesc")}
                </p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={powerBusy}
                onClick={() => setPowerModal(null)}
                className="px-4 py-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
              >
                {t("cancel")}
              </button>
              <button
                type="button"
                disabled={powerBusy}
                onClick={handleConfirmPowerAction}
                className={`px-4 py-2 rounded-xl text-xs font-semibold text-white cursor-pointer disabled:opacity-50 ${
                  powerModal === "shutdown"
                    ? "bg-rose-600 hover:bg-rose-700"
                    : "bg-amber-600 hover:bg-amber-700"
                }`}
              >
                {powerBusy
                  ? t("loading")
                  : powerModal === "shutdown"
                  ? t("shutdownBoardBtn")
                  : t("rebootBoardBtn")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Hardware Telemetry 4 Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
              <Cpu className="w-4 h-4 text-emerald-600" />
              {t("cpuUsage")}
            </span>
            <span className="font-mono text-sm font-bold text-slate-900">{system.cpu_percent}%</span>
          </div>
          <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
            <div className={`h-full ${gaugeColor(system.cpu_percent)}`} style={{ width: `${system.cpu_percent}%` }} />
          </div>
          <p className="text-[11px] text-slate-500 font-mono mt-2">
            {system.cpu_cores} cores • load {system.load_avg.join(", ")}
          </p>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
              <MemoryStick className="w-4 h-4 text-sky-600" />
              {t("memoryUsage")}
            </span>
            <span className="font-mono text-sm font-bold text-slate-900">{system.memory_percent}%</span>
          </div>
          <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
            <div className={`h-full ${gaugeColor(system.memory_percent)}`} style={{ width: `${system.memory_percent}%` }} />
          </div>
          <p className="text-[11px] text-slate-500 font-mono mt-2">
            {system.memory_used_mb} / {system.memory_total_mb} MB
          </p>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
              <HardDrive className="w-4 h-4 text-indigo-600" />
              {t("diskUsage")}
            </span>
            <span className="font-mono text-sm font-bold text-slate-900">{system.disk_percent}%</span>
          </div>
          <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
            <div className={`h-full ${gaugeColor(system.disk_percent)}`} style={{ width: `${system.disk_percent}%` }} />
          </div>
          <p className="text-[11px] text-slate-500 font-mono mt-2">
            {system.disk_used_gb} / {system.disk_total_gb} GB
          </p>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
              <Thermometer className="w-4 h-4 text-amber-600" />
              {t("socTemp")}
            </span>
            <span className="font-mono text-sm font-bold text-slate-900">
              {system.temperature_c !== null ? `${system.temperature_c} °C` : "--"}
            </span>
          </div>
          <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
            <div className={`h-full ${gaugeColor(tempPct)}`} style={{ width: `${tempPct}%` }} />
          </div>
          <p className="text-[11px] text-slate-500 mt-2">
            Thermal zone 0 ({system.som_model && system.som_model !== "Unknown" ? `${system.som_model} SoC` : "SoC"})
          </p>
        </div>
      </div>

      {/* Telemetry History Trend Charts (v1.2) */}
      {history && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <TrendingUp className="w-4 h-4 text-emerald-600" />
              <h3 className="font-bold text-slate-900 text-sm">{t("telemetryTrendsTitle")}</h3>
              {history.summary.wan_uptime_pct !== null && (
                <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 font-mono text-[10px] font-semibold">
                  WAN Uptime: {history.summary.wan_uptime_pct}%
                </span>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              {(["24h", "7d", "30d"] as const).map((r) => (
                <button
                  key={r}
                  type="button"
                  onClick={() => setHistoryRange(r)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-semibold cursor-pointer ${
                    historyRange === r
                      ? "bg-slate-900 text-white"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {r}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <TrendChart
              title={t("telemetryCpuRamChart")}
              timestamps={history.samples.map((s) => s.ts_epoch)}
              minY={0}
              maxY={100}
              series={[
                { key: "cpu", label: "CPU", color: "#10b981", unit: "%", values: history.samples.map((s) => s.cpu_pct) },
                { key: "mem", label: "RAM", color: "#0284c7", unit: "%", values: history.samples.map((s) => s.mem_pct) },
              ]}
            />
            <TrendChart
              title={t("telemetryTempChart")}
              timestamps={history.samples.map((s) => s.ts_epoch)}
              minY={20}
              maxY={85}
              series={[
                { key: "temp", label: "SoC Temp", color: "#f59e0b", unit: "°C", values: history.samples.map((s) => s.temp_c) },
              ]}
            />
          </div>
        </div>
      )}

      {/* Installed Feature Modules */}
      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <Boxes className="w-5 h-5 text-slate-700" />
          <h3 className="font-bold text-slate-900">{t("installedModulesTitle")}</h3>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Cellular Manager Feature Card */}
          {cellularMod && (
            <div className="lg:col-span-6 bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs flex flex-col justify-between">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-600 flex items-center justify-center">
                      <Radio className="w-5 h-5" />
                    </div>
                    <div>
                      <h4 className="font-bold text-slate-900">Cellular Manager</h4>
                      <p className="text-xs text-slate-500">{cellularMod.summary.modem_model || "4G LTE Modem"}</p>
                    </div>
                  </div>
                  <span
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold border ${
                      cellularMod.status === "CONNECTED"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : cellularMod.status === "SIM_LOCKED"
                        ? "bg-amber-50 text-amber-800 border-amber-200"
                        : "bg-slate-100 text-slate-700 border-slate-200"
                    }`}
                  >
                    <span
                      className={`w-2 h-2 rounded-full ${
                        cellularMod.status === "CONNECTED"
                          ? "bg-emerald-500"
                          : cellularMod.status === "SIM_LOCKED"
                          ? "bg-amber-500"
                          : "bg-slate-400"
                      }`}
                    />
                    {cellularMod.status}
                  </span>
                </div>

                <p className="text-xs text-slate-600 mb-4">{t("moduleCellularDesc")}</p>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 bg-slate-50 rounded-xl p-3.5 border border-slate-100 text-xs">
                  <div>
                    <span className="text-slate-500">{t("cellularIp")}</span>
                    <p className="font-mono font-bold text-slate-900 mt-0.5">
                      {cellularMod.summary.cellular_ip || "--"}
                    </p>
                  </div>
                  <div>
                    <span className="text-slate-500">{t("carrier")}</span>
                    <p className="font-semibold text-slate-900 mt-0.5">
                      {cellularMod.summary.carrier || "--"}
                    </p>
                  </div>
                  <div>
                    <span className="text-slate-500">Signal / RAT</span>
                    <p className="font-mono font-semibold text-slate-900 mt-0.5">
                      {cellularMod.summary.rat || "--"} ({cellularMod.summary.rsrp ?? "--"} dBm)
                    </p>
                  </div>
                  <div>
                    <span className="text-slate-500">APN</span>
                    <p className="font-mono font-semibold text-emerald-700 mt-0.5 truncate">
                      {cellularMod.summary.active_apn || "--"}
                    </p>
                  </div>
                </div>
              </div>

              <div className="mt-5 pt-4 border-t border-slate-100 flex flex-wrap gap-2">
                <button
                  onClick={() => onNavigate("dashboard")}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
                >
                  {t("openModuleBtn")}
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={() => onNavigate("sim")}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold cursor-pointer"
                >
                  <Sliders className="w-3.5 h-3.5" />
                  {t("quickSimSetup")}
                </button>
                <button
                  onClick={() => onNavigate("console")}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold cursor-pointer"
                >
                  <Terminal className="w-3.5 h-3.5" />
                  {t("quickAtConsole")}
                </button>
              </div>
            </div>
          )}

          {/* Remote Support & Web Terminal Module Card */}
          {remoteMod && (
            <div className="lg:col-span-6 bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs flex flex-col justify-between">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-xl bg-sky-50 border border-sky-200 text-sky-600 flex items-center justify-center">
                      <Cloud className="w-5 h-5" />
                    </div>
                    <div>
                      <h4 className="font-bold text-slate-900">Remote Support</h4>
                      <p className="text-xs text-slate-500">Cloudflare Tunnel + Web Terminal</p>
                    </div>
                  </div>
                  <span
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold border ${
                      remoteMod.summary.tunnel_state === "running"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : "bg-slate-100 text-slate-700 border-slate-200"
                    }`}
                  >
                    <span
                      className={`w-2 h-2 rounded-full ${
                        remoteMod.summary.tunnel_state === "running"
                          ? "bg-emerald-500 animate-pulse"
                          : "bg-slate-400"
                      }`}
                    />
                    {remoteMod.status}
                  </span>
                </div>

                <p className="text-xs text-slate-600 mb-4">{t("remoteModuleDesc")}</p>

                <div className="grid grid-cols-2 gap-3 bg-slate-50 rounded-xl p-3.5 border border-slate-100 text-xs">
                  <div>
                    <span className="text-slate-500">Tunnel URL</span>
                    <p className="font-mono font-semibold text-slate-900 mt-0.5 truncate">
                      {remoteMod.summary.public_url || "--"}
                    </p>
                  </div>
                  <div>
                    <span className="text-slate-500">Web Terminals</span>
                    <p className="font-mono font-semibold text-slate-900 mt-0.5">
                      {remoteMod.summary.active_terminals ?? 0} active
                    </p>
                  </div>
                </div>
              </div>

              <div className="mt-5 pt-4 border-t border-slate-100 flex flex-wrap gap-2">
                <button
                  onClick={() => onNavigate("remote")}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-sky-600 hover:bg-sky-700 text-white text-xs font-semibold cursor-pointer"
                >
                  {t("remoteOpenModuleBtn")}
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={() => onNavigate("terminal")}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold cursor-pointer"
                >
                  <TerminalSquare className="w-3.5 h-3.5" />
                  {t("remoteOpenTerminalBtn")}
                </button>
              </div>
            </div>
          )}

          {/* OLED Display Module Card */}
          {oledMod && (
            <div className="lg:col-span-12 bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs flex flex-col md:flex-row md:items-center md:justify-between gap-5">
              <div className="space-y-3 flex-1 min-w-0">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-xl bg-indigo-50 border border-indigo-200 text-indigo-600 flex items-center justify-center">
                      <Monitor className="w-5 h-5" />
                    </div>
                    <div>
                      <h4 className="font-bold text-slate-900">OLED Display</h4>
                      <p className="text-xs text-slate-500 font-mono">
                        {oledMod.summary.driver || "SSD1306"} · {oledMod.summary.resolution || "128x64"} · i2c-
                        {oledMod.summary.i2c_bus ?? 1} @ {oledMod.summary.i2c_address || "0x3c"}
                      </p>
                    </div>
                  </div>
                  <span
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold border ${
                      oledMod.status === "ACTIVE"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : oledMod.status === "DIMMED"
                        ? "bg-amber-50 text-amber-800 border-amber-200"
                        : "bg-slate-100 text-slate-700 border-slate-200"
                    }`}
                  >
                    <span
                      className={`w-2 h-2 rounded-full ${
                        oledMod.status === "ACTIVE"
                          ? "bg-emerald-500"
                          : oledMod.status === "DIMMED"
                          ? "bg-amber-500"
                          : "bg-slate-400"
                      }`}
                    />
                    {oledMod.status}
                  </span>
                </div>

                <p className="text-xs text-slate-600">{t("oledModuleDesc")}</p>

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <button
                    onClick={() => onNavigate("oled")}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer"
                  >
                    {t("oledOpenModuleBtn")}
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                  <span className="text-xs font-mono text-slate-500">
                    Page: <strong className="text-slate-800 uppercase">{oledMod.summary.current_page || "system"}</strong>
                  </span>
                </div>
              </div>

              {oledMod.summary.preview_data_url && (
                <div className="shrink-0 self-center">
                  <OledPreviewCanvas
                    previewDataUrl={oledMod.summary.preview_data_url}
                    width={128}
                    height={oledMod.summary.resolution === "128x32" ? 32 : 64}
                    theme={oledMod.summary.preview_theme || "yellow_blue"}
                    state={oledMod.status as "ACTIVE" | "DIMMED" | "SLEEPING" | "OFF" | "RELEASED"}
                    scale={2}
                    compact
                  />
                </div>
              )}
            </div>
          )}

          {/* Extensible Platform Note Card */}
          <div className="lg:col-span-12 bg-slate-900 text-slate-100 rounded-2xl p-5 sm:p-6 flex flex-col md:flex-row md:items-center md:justify-between gap-4 border border-slate-800">
            <div>
              <span className="text-[11px] font-mono uppercase tracking-wider text-emerald-400">
                IRIV Manager Platform v{overview.version}
              </span>
              <h4 className="font-bold text-white text-base mt-1">Modular Architecture</h4>
              <p className="text-xs text-slate-300 mt-2 leading-relaxed">{t("futureModulesHint")}</p>
            </div>

            <div className="mt-5 pt-4 border-t border-slate-800 space-y-2 text-xs">
              {overview.interfaces.map((iface) => (
                <div key={iface.name} className="flex items-center justify-between font-mono">
                  <span className="text-slate-400">
                    {iface.name} ({iface.role})
                  </span>
                  <span className="text-emerald-300">{iface.ipv4 || iface.state}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Recent Platform Logs */}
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
              {overview.recent_logs.map((log) => (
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
