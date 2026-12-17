import React, { useCallback, useEffect, useState } from "react";
import { Cpu, Lock, Save } from "lucide-react";
import {
  api,
  type DetectedPort,
  type HardwareSettings,
  type RemoteStatus,
  type UpdaterStatus,
  type UserInfo,
} from "../api/client";
import { SystemUpdateCard } from "../components/SystemUpdateCard";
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

  // Password form
  const [currentPass, setCurrentPass] = useState("");
  const [newPass, setNewPass] = useState("");
  const [confirmPass, setConfirmPass] = useState("");
  const [savingPass, setSavingPass] = useState(false);

  const loadSettings = useCallback(async () => {
    try {
      const data = await api.getHardwareSettings();
      setHw(data.hardware);
      setActivePort(data.active_port);
      setActiveDriver(data.active_driver);
      setPorts(data.detected_ports);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load settings");
    }
  }, [notify]);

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
              onChange={(e) => setHw({ ...hw, gpio_chip: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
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
                  <th className="py-1.5 pr-3">Vendor</th>
                  <th className="py-1.5 pr-3">VID:PID</th>
                  <th className="py-1.5">Description</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono">
                {ports.map((p) => (
                  <tr key={p.device}>
                    <td className="py-1.5 pr-3 font-semibold text-slate-900">{p.device}</td>
                    <td className="py-1.5 pr-3">{p.manufacturer || "--"}</td>
                    <td className="py-1.5 pr-3">
                      {p.vid && p.pid ? `${p.vid}:${p.pid}` : "--"}
                    </td>
                    <td className="py-1.5 font-sans text-slate-600">{p.description}</td>
                  </tr>
                ))}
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
