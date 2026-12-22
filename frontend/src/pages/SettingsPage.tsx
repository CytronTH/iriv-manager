import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Cpu, Layers, Lock, Play, PowerOff, RefreshCw, Save } from "lucide-react";
import {
  api,
  type DetectedPort,
  type HardwareSettings,
  type NodeRedServiceStatus,
  type RemoteStatus,
  type UpdaterStatus,
  type UserInfo,
} from "../api/client";
import { SystemUpdateCard } from "../components/SystemUpdateCard";
import { SystemTimeBackupCards } from "../components/settings/SystemTimeBackupCards";
import { useI18n } from "../i18n";

export const SettingsPage: React.FC<{
  user: UserInfo;
  remoteStatus: RemoteStatus | null;
  onUpdaterStatusChange?: (status: UpdaterStatus) => void;
  onPasswordChanged: () => void;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ user, remoteStatus, onUpdaterStatusChange, onPasswordChanged, notify }) => {
  const { t } = useI18n();
  const [hw, setHw] = useState<HardwareSettings | null>(null);
  const [activePort, setActivePort] = useState("");
  const [activeDriver, setActiveDriver] = useState("");
  const [ports, setPorts] = useState<DetectedPort[]>([]);
  const [savingHw, setSavingHw] = useState(false);
  const [nrStatus, setNrStatus] = useState<NodeRedServiceStatus | null>(null);
  const [nrBusy, setNrBusy] = useState(false);
  const isAdmin = user.role === "admin";

  // Password form
  const [currentPass, setCurrentPass] = useState("");
  const [newPass, setNewPass] = useState("");
  const [confirmPass, setConfirmPass] = useState("");
  const [savingPass, setSavingPass] = useState(false);

  const loadSettings = useCallback(async () => {
    try {
      const [data, nr] = await Promise.all([
        api.getHardwareSettings(),
        api.getNodeRedServiceStatus().catch(() => null),
      ]);
      setHw(data.hardware);
      setActivePort(data.active_port);
      setActiveDriver(data.active_driver);
      setPorts(data.detected_ports);
      setNrStatus(nr);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load settings");
    }
  }, [notify]);

  const handleDisableNodeRed = async () => {
    if (!isAdmin) return;
    let confirmMsg = t("noderedSvcConfirmDisable");
    if (nrStatus?.has_custom_flows) {
      const tabsText =
        nrStatus.custom_tabs && nrStatus.custom_tabs.length > 0
          ? nrStatus.custom_tabs.join(", ")
          : `${nrStatus.custom_node_count ?? 0} custom nodes`;
      confirmMsg = `${t("noderedCustomFlowsWarnTitle")} (${tabsText})\n\n${confirmMsg}`;
    }
    if (!window.confirm(confirmMsg)) return;
    setNrBusy(true);
    try {
      const res = await api.disableNodeRedService();
      notify(res.ok ? "success" : "error", res.message);
      await loadSettings();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to disable Node-RED");
    } finally {
      setNrBusy(false);
    }
  };

  const handleEnableNodeRed = async () => {
    if (!isAdmin) return;
    setNrBusy(true);
    try {
      const res = await api.enableNodeRedService();
      notify(res.ok ? "success" : "error", res.message);
      await loadSettings();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to enable Node-RED");
    } finally {
      setNrBusy(false);
    }
  };

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  const handleSaveHw = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!hw) return;
    setSavingHw(true);
    try {
      const res = await api.updateHardwareSettings(hw);
      notify("success", res.message);
      await loadSettings();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to save hardware settings");
    } finally {
      setSavingHw(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (newPass !== confirmPass) {
      notify("error", t("passMismatch"));
      return;
    }
    setSavingPass(true);
    try {
      const res = await api.changePassword(currentPass, newPass);
      notify("success", res.message);
      setCurrentPass("");
      setNewPass("");
      setConfirmPass("");
      onPasswordChanged();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Password change failed");
    } finally {
      setSavingPass(false);
    }
  };

  if (!hw) {
    return <div className="text-sm text-slate-500 py-12 text-center">{t("loading")}</div>;
  }

  return (
    <div className="space-y-6">
      {/* System Auto-Updater */}
      <SystemUpdateCard
        user={user}
        remoteStatus={remoteStatus}
        onUpdaterStatusChange={onUpdaterStatusChange}
        notify={notify}
      />

      {/* System Identity / Timezone / Hardware RTC + Config Backup / Clone (v1.2) */}
      <SystemTimeBackupCards user={user} notify={notify} />

      {/* Node-RED Service Management */}
      {nrStatus && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-slate-900 text-amber-400 flex items-center justify-center shrink-0">
                <Layers className="w-4 h-4" />
              </div>
              <div>
                <h2 className="font-bold text-slate-900">{t("noderedSvcTitle")}</h2>
                <p className="text-xs text-slate-500 mt-0.5 max-w-2xl leading-relaxed">
                  {t("noderedSvcDesc")}
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={loadSettings}
              disabled={nrBusy}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-600 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${nrBusy ? "animate-spin" : ""}`} />
              {t("refresh")}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full font-semibold ${
                !nrStatus.installed
                  ? "bg-slate-100 text-slate-600"
                  : nrStatus.active
                  ? "bg-amber-100 text-amber-800"
                  : "bg-emerald-100 text-emerald-800"
              }`}
            >
              <span
                className={`w-2 h-2 rounded-full ${
                  !nrStatus.installed
                    ? "bg-slate-400"
                    : nrStatus.active
                    ? "bg-amber-500"
                    : "bg-emerald-500"
                }`}
              />
              {!nrStatus.installed
                ? t("noderedSvcNotInstalled")
                : nrStatus.active
                ? t("noderedSvcRunning")
                : t("noderedSvcStopped")}
            </span>

            {nrStatus.installed && (
              <span
                className={`px-2.5 py-1 rounded-full font-mono text-[11px] font-semibold ${
                  nrStatus.enabled ? "bg-slate-100 text-slate-700" : "bg-slate-100 text-slate-500"
                }`}
              >
                {nrStatus.enabled ? t("noderedSvcAutostartOn") : t("noderedSvcAutostartOff")}
              </span>
            )}

            {nrStatus.active && nrStatus.memory_mb != null && (
              <span className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-700 font-mono text-[11px] font-semibold">
                RAM: {nrStatus.memory_mb} MB
                {nrStatus.pid ? ` • PID ${nrStatus.pid}` : ""}
              </span>
            )}

            {nrStatus.flows_path && (
              <span className="text-[11px] font-mono text-slate-400 truncate max-w-full">
                {nrStatus.flows_path}
              </span>
            )}
          </div>

          {nrStatus.has_custom_flows && (
            <div className="rounded-xl bg-amber-50 border border-amber-300 p-3.5 text-xs text-amber-950 space-y-2">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div className="space-y-1.5 min-w-0">
                  <p className="font-bold text-amber-950">{t("noderedCustomFlowsWarnTitle")}</p>
                  <p className="text-amber-900 leading-relaxed">{t("noderedCustomFlowsWarnDesc")}</p>
                  <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                    {nrStatus.custom_tabs && nrStatus.custom_tabs.length > 0 && (
                      <>
                        <span className="font-semibold text-amber-900">{t("noderedCustomTabsLabel")}</span>
                        {nrStatus.custom_tabs.map((tab) => (
                          <span
                            key={tab}
                            className="px-2 py-0.5 rounded-md bg-white/90 border border-amber-300 font-mono text-[11px] font-semibold text-amber-950"
                          >
                            {tab}
                          </span>
                        ))}
                      </>
                    )}
                    {nrStatus.custom_node_count != null && nrStatus.custom_node_count > 0 && (
                      <span className="px-2 py-0.5 rounded-md bg-amber-200/70 font-mono text-[11px] font-semibold text-amber-950">
                        {t("noderedCustomNodesLabel")} {nrStatus.custom_node_count}
                      </span>
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}

          {nrStatus.installed && nrStatus.can_manage && isAdmin && (
            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              {(nrStatus.active || nrStatus.enabled) && (
                <button
                  type="button"
                  disabled={nrBusy}
                  onClick={handleDisableNodeRed}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  <PowerOff className="w-3.5 h-3.5" />
                  {t("noderedSvcDisableBtn")}
                </button>
              )}
              {(!nrStatus.active || !nrStatus.enabled) && (
                <button
                  type="button"
                  disabled={nrBusy}
                  onClick={handleEnableNodeRed}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-900 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  <Play className="w-3.5 h-3.5" />
                  {t("noderedSvcEnableBtn")}
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {/* Hardware & GPIO Settings */}
      <form
        onSubmit={handleSaveHw}
        className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Cpu className="w-5 h-5 text-emerald-600" />
            <h2 className="font-bold text-slate-900">{t("hwSettingsTitle")}</h2>
          </div>
          <span className="text-xs font-mono text-slate-500">
            Active: {activePort} ({activeDriver})
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">{t("serialPortLabel")}</label>
            <input
              type="text"
              value={hw.serial_port}
              onChange={(e) => setHw({ ...hw, serial_port: e.target.value })}
              placeholder="auto or /dev/ttyUSB2"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">{t("baudRateLabel")}</label>
            <select
              value={hw.serial_baudrate}
              onChange={(e) => setHw({ ...hw, serial_baudrate: Number(e.target.value) })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono bg-white"
            >
              <option value={9600}>9600</option>
              <option value={57600}>57600</option>
              <option value={115200}>115200</option>
              <option value={230400}>230400</option>
              <option value={460800}>460800</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("driverOverrideLabel")}
            </label>
            <select
              value={hw.driver_override}
              onChange={(e) =>
                setHw({ ...hw, driver_override: e.target.value as HardwareSettings["driver_override"] })
              }
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="auto">Auto-detect (Recommended)</option>
              <option value="quectel">Quectel (EC25 / EG25-G / EC200U)</option>
              <option value="simcom">SIMCom (SIM7600)</option>
              <option value="generic">Generic 3GPP AT</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">{t("gpioChipLabel")}</label>
            <input
              type="text"
              value={hw.gpio_chip}
              placeholder="auto (recommended for CM4/CM5)"
              onChange={(e) => setHw({ ...hw, gpio_chip: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
            <p className="text-[11px] text-slate-400 mt-1">{t("gpioChipHint")}</p>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">{t("gpioPinLabel")}</label>
            <input
              type="number"
              min={0}
              max={53}
              value={hw.gpio_pin}
              onChange={(e) => setHw({ ...hw, gpio_pin: Number(e.target.value) })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">{t("gpioPulseLabel")}</label>
            <input
              type="number"
              step={0.5}
              min={0.5}
              max={15}
              value={hw.gpio_pulse_seconds}
              onChange={(e) => setHw({ ...hw, gpio_pulse_seconds: Number(e.target.value) })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
          </div>
        </div>

        <button
          type="submit"
          disabled={savingHw}
          className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50 cursor-pointer"
        >
          <Save className="w-4 h-4" />
          {savingHw ? t("saving") : t("save")}
        </button>

        {/* Detected Serial Ports */}
        <div className="pt-4 border-t border-slate-100">
          <h3 className="text-xs font-semibold text-slate-600 mb-2">{t("detectedPortsTitle")}</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500 border-b border-slate-100">
                  <th className="py-1.5 pr-3">Device</th>
                  <th className="py-1.5 pr-3">Type</th>
                  <th className="py-1.5 pr-3">Vendor</th>
                  <th className="py-1.5 pr-3">VID:PID</th>
                  <th className="py-1.5">Description</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono">
                {ports.map((p) => {
                  const portKind =
                    p.port_kind ||
                    (p.is_known_modem
                      ? "cellular_modem"
                      : p.device.includes("ttyACM")
                      ? "onboard_serial"
                      : "usb_serial");
                  const badgeClass =
                    portKind === "cellular_modem"
                      ? "bg-emerald-100 text-emerald-800 border-emerald-200"
                      : portKind === "onboard_serial"
                      ? "bg-amber-100 text-amber-800 border-amber-200"
                      : "bg-slate-100 text-slate-600 border-slate-200";
                  const badgeLabel =
                    portKind === "cellular_modem"
                      ? t("portKindModem")
                      : portKind === "onboard_serial"
                      ? t("portKindOnboard")
                      : t("portKindUsb");
                  return (
                    <tr key={p.device}>
                      <td className="py-1.5 pr-3 font-semibold text-slate-900">{p.device}</td>
                      <td className="py-1.5 pr-3 font-sans">
                        <span
                          className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold border whitespace-nowrap ${badgeClass}`}
                        >
                          {badgeLabel}
                        </span>
                      </td>
                      <td className="py-1.5 pr-3">{p.manufacturer || "--"}</td>
                      <td className="py-1.5 pr-3">
                        {p.vid && p.pid ? `${p.vid}:${p.pid}` : "--"}
                      </td>
                      <td className="py-1.5 font-sans text-slate-600">{p.description}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </form>

      {/* Admin Password Security */}
      <form
        onSubmit={handleChangePassword}
        className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-4 max-w-xl"
      >
        <div className="flex items-center gap-2">
          <Lock className="w-5 h-5 text-slate-700" />
          <h2 className="font-bold text-slate-900">{t("securityTitle")}</h2>
        </div>

        <div>
          <label className="block text-xs font-semibold text-slate-700 mb-1">{t("currentPass")}</label>
          <input
            type="password"
            required
            value={currentPass}
            onChange={(e) => setCurrentPass(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
          />
        </div>

        <div>
          <label className="block text-xs font-semibold text-slate-700 mb-1">{t("newPass")}</label>
          <input
            type="password"
            required
            minLength={6}
            value={newPass}
            onChange={(e) => setNewPass(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
          />
        </div>

        <div>
          <label className="block text-xs font-semibold text-slate-700 mb-1">{t("confirmPass")}</label>
          <input
            type="password"
            required
            minLength={6}
            value={confirmPass}
            onChange={(e) => setConfirmPass(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
          />
        </div>

        <button
          type="submit"
          disabled={savingPass}
          className="px-5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-sm font-semibold disabled:opacity-50 cursor-pointer"
        >
          {savingPass ? t("saving") : t("changePassBtn")}
        </button>
      </form>
    </div>
  );
};
