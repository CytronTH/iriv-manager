import React, { useEffect, useState } from "react";
import {
  Wifi,
  WifiOff,
  RadioTower,
  AlertTriangle,
  CheckCircle2,
  RotateCcw,
  Search,
  Lock,
  Eye,
  EyeOff,
  Save,
} from "lucide-react";
import {
  api,
  type DhcpServerConfig,
  type NetworkStateResponse,
  type WifiConfig,
  type WifiScanResult,
} from "../../api/client";
import { useI18n } from "../../i18n";
import { DhcpRouterEditor } from "./DhcpRouterEditor";

interface WifiApTabProps {
  data: NetworkStateResponse;
  wifiAvailable?: boolean;
  onReload: () => Promise<void>;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
  guardLockout: (targetIface: string, action: () => Promise<void>) => void;
}

const DEFAULT_AP_DHCP: DhcpServerConfig = {
  gateway_ip: "10.42.0.1",
  prefix_length: 24,
  range_start: "10.42.0.10",
  range_end: "10.42.0.100",
  lease_time: "12h",
  dns_servers: ["8.8.8.8", "1.1.1.1"],
  internet_mode: "isolated",
  pinned_wan: "",
  reservations: [],
};

export const WifiApTab: React.FC<WifiApTabProps> = ({
  data,
  wifiAvailable = true,
  onReload,
  notify,
  guardLockout,
}) => {
  const { t } = useI18n();
  const hasWifi = wifiAvailable !== false;
  const [wifi, setWifi] = useState<WifiConfig>(data.board_network.wifi);
  const [showApPass, setShowApPass] = useState(false);
  const [showClientPass, setShowClientPass] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanResults, setScanResults] = useState<WifiScanResult[]>([]);
  const [saving, setSaving] = useState(false);
  const [takingOver, setTakingOver] = useState(false);
  const [restoring, setRestoring] = useState(false);

  useEffect(() => {
    setWifi(data.board_network.wifi);
  }, [data.board_network.wifi]);

  const nr = data.nodered_hotspot;
  const cellName = data.config.cellular_interface || "usb0";
  const availableWans = [
    { key: "eth0", label: "eth0 (Ethernet)" },
    { key: "eth1", label: "eth1 (Ethernet)" },
    { key: "cellular", label: `4G LTE (${cellName})` },
  ];

  const handleTakeover = async () => {
    setTakingOver(true);
    try {
      const res = await api.takeoverNodeRedHotspot();
      notify(res.ok ? "success" : "error", res.message);
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Node-RED takeover failed");
    } finally {
      setTakingOver(false);
    }
  };

  const handleRestore = async () => {
    setRestoring(true);
    try {
      const res = await api.restoreNodeRedHotspot();
      notify(res.ok ? "success" : "error", res.message);
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Node-RED restore failed");
    } finally {
      setRestoring(false);
    }
  };

  const handleScan = async () => {
    if (!hasWifi) return;
    setScanning(true);
    try {
      const res = await api.scanWifi(wifi.interface || "wlan0");
      setScanResults(res.networks);
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Wi-Fi scan failed");
    } finally {
      setScanning(false);
    }
  };

  const doSave = async () => {
    if (!hasWifi) return;
    setSaving(true);
    try {
      const payload: WifiConfig = {
        ...wifi,
        ap_dhcp: wifi.mode === "ap" ? wifi.ap_dhcp || DEFAULT_AP_DHCP : wifi.ap_dhcp,
      };
      const res = await api.updateWifi(payload);
      notify(res.ok ? "success" : "error", res.message);
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to apply Wi-Fi config");
    } finally {
      setSaving(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!hasWifi) return;
    guardLockout(wifi.interface || "wlan0", doSave);
  };

  return (
    <div className="space-y-6">
      {/* Non-WiFi Hardware Info Banner */}
      {!hasWifi && (
        <div className="bg-slate-50 border border-slate-300 rounded-2xl p-5 flex items-start gap-3">
          <div className="w-10 h-10 rounded-xl bg-slate-200/80 text-slate-600 flex items-center justify-center shrink-0">
            <WifiOff className="w-5 h-5" />
          </div>
          <div>
            <h3 className="font-bold text-sm text-slate-900">{t("wifiNoHwTitle")}</h3>
            <p className="text-xs text-slate-600 mt-1 leading-relaxed">{t("wifiNoHwDesc")}</p>
          </div>
        </div>
      )}

      {/* Node-RED Hotspot Conflict / Takeover Banner */}
      {hasWifi && nr.detected && nr.active_conflict && (
        <div className="bg-amber-50 border border-amber-300 rounded-2xl p-5 space-y-3">
          <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="w-10 h-10 rounded-xl bg-amber-200/70 flex items-center justify-center shrink-0">
                <AlertTriangle className="w-5 h-5 text-amber-800" />
              </div>
              <div>
                <h3 className="font-bold text-sm text-amber-950">{t("noderedConflictTitle")}</h3>
                <p className="text-xs text-amber-900/90 mt-1 leading-relaxed">
                  {t("noderedConflictDesc")}
                </p>
                <div className="mt-2 space-y-1">
                  <p className="text-[11px] font-mono text-amber-900/80">
                    File: {nr.flows_path}
                  </p>
                  {nr.matched_nodes.map((node) => (
                    <div
                      key={node.id}
                      className="text-[11px] font-mono bg-white/80 border border-amber-200 rounded-lg px-2.5 py-1.5 text-slate-800"
                    >
                      [{node.tab_name || "Flow"}] {node.name}: <code>{node.command}</code>
                    </div>
                  ))}
                </div>
              </div>
            </div>
            <button
              type="button"
              disabled={takingOver}
              onClick={handleTakeover}
              className="px-4 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold shrink-0 disabled:opacity-50 cursor-pointer"
            >
              {takingOver ? t("noderedTakingOver") : t("noderedTakeoverBtn")}
            </button>
          </div>
        </div>
      )}

      {nr.taken_over && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-2xl p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
            <div>
              <h3 className="font-semibold text-xs sm:text-sm text-emerald-950">
                {t("noderedManagedTitle")}
              </h3>
              <p className="text-xs text-emerald-800 mt-0.5">{t("noderedManagedDesc")}</p>
              {nr.backup_path && (
                <p className="text-[11px] font-mono text-emerald-700/90 mt-1">
                  {t("noderedBackupLabel")} {nr.backup_path}
                </p>
              )}
            </div>
          </div>
          {nr.backup_path && (
            <button
              type="button"
              disabled={restoring}
              onClick={handleRestore}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-300 bg-white hover:bg-emerald-100 text-emerald-900 text-xs font-semibold shrink-0 disabled:opacity-50 cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              {t("noderedRestoreBtn")}
            </button>
          )}
        </div>
      )}

      {/* Wi-Fi 3-Mode Control Card */}
      <form
        onSubmit={handleSubmit}
        className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5"
      >
        <div>
          <div className="flex items-center gap-2">
            <Wifi className="w-5 h-5 text-sky-600" />
            <h2 className="font-semibold text-slate-900">{t("wifiTitle")}</h2>
          </div>
          <p className="text-xs text-slate-500 mt-1">{t("wifiDesc")}</p>
        </div>

        {/* 3-Mode Selector */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {(
            [
              {
                id: "ap" as const,
                icon: RadioTower,
                title: t("wifiModeAp"),
                desc: t("wifiModeApDesc"),
              },
              {
                id: "client" as const,
                icon: Wifi,
                title: t("wifiModeClient"),
                desc: t("wifiModeClientDesc"),
              },
              {
                id: "disabled" as const,
                icon: WifiOff,
                title: t("wifiModeOff"),
                desc: t("wifiModeOffDesc"),
              },
            ] as const
          ).map((m) => {
            const Icon = m.icon;
            const selected = wifi.mode === m.id;
            return (
              <button
                key={m.id}
                type="button"
                disabled={!hasWifi}
                onClick={() =>
                  setWifi({
                    ...wifi,
                    mode: m.id,
                    ap_dhcp: wifi.ap_dhcp || DEFAULT_AP_DHCP,
                  })
                }
                className={`text-left p-4 rounded-xl border transition disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer ${
                  selected
                    ? "border-sky-600 bg-sky-50/70 ring-1 ring-sky-600"
                    : "border-slate-200 bg-white hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center gap-2 mb-1">
                  <Icon className={`w-4 h-4 shrink-0 ${selected ? "text-sky-600" : "text-slate-600"}`} />
                  <span className="text-xs font-bold text-slate-900">{m.title}</span>
                </div>
                <p className="text-[11px] text-slate-600 leading-relaxed">{m.desc}</p>
              </button>
            );
          })}
        </div>

        {/* Access Point Settings */}
        {hasWifi && wifi.mode === "ap" && (
          <div className="space-y-5 pt-2">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 bg-slate-50/80 rounded-xl border border-slate-200 p-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("wifiApSsid")} *
                </label>
                <input
                  type="text"
                  required
                  maxLength={32}
                  value={wifi.ap_ssid}
                  onChange={(e) => setWifi({ ...wifi, ap_ssid: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("wifiApPassword")}
                </label>
                <div className="relative">
                  <input
                    type={showApPass ? "text" : "password"}
                    maxLength={63}
                    value={wifi.ap_password}
                    onChange={(e) => setWifi({ ...wifi, ap_password: e.target.value })}
                    className="w-full px-3 py-2 pr-9 rounded-xl border border-slate-300 bg-white text-sm font-mono"
                  />
                  <button
                    type="button"
                    onClick={() => setShowApPass((v) => !v)}
                    className="absolute right-2.5 top-2.5 text-slate-400 hover:text-slate-600 cursor-pointer"
                  >
                    {showApPass ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("wifiApBand")}
                </label>
                <select
                  value={wifi.ap_band}
                  onChange={(e) =>
                    setWifi({
                      ...wifi,
                      ap_band: e.target.value as "bg" | "a",
                      ap_channel: e.target.value === "a" ? 36 : 6,
                    })
                  }
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm"
                >
                  <option value="bg">2.4 GHz (b/g/n)</option>
                  <option value="a">5 GHz (a/n/ac)</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("wifiApChannel")}
                </label>
                <input
                  type="number"
                  min={1}
                  max={165}
                  value={wifi.ap_channel}
                  onChange={(e) => setWifi({ ...wifi, ap_channel: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
                />
              </div>
            </div>

            {wifi.ap_dhcp && (
              <DhcpRouterEditor
                iface={wifi.interface || "wlan0"}
                value={wifi.ap_dhcp}
                onChange={(nextDhcp) => setWifi({ ...wifi, ap_dhcp: nextDhcp })}
                availableWans={availableWans}
                leases={data.dhcp_leases?.[wifi.interface || "wlan0"] || []}
                onRefreshLeases={onReload}
                showPresets={false}
              />
            )}
          </div>
        )}

        {/* Wi-Fi Client (STA) Settings */}
        {hasWifi && wifi.mode === "client" && (
          <div className="space-y-4 bg-slate-50/80 rounded-xl border border-slate-200 p-4">
            <div className="flex items-center justify-between gap-2">
              <h4 className="text-xs font-bold text-slate-800">{t("wifiModeClient")}</h4>
              <button
                type="button"
                disabled={!hasWifi || scanning}
                onClick={handleScan}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
              >
                <Search className="w-3.5 h-3.5" />
                {scanning ? t("wifiScanning") : t("wifiScanBtn")}
              </button>
            </div>

            {scanResults.length > 0 && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {scanResults.map((net) => (
                  <button
                    key={net.ssid}
                    type="button"
                    onClick={() => setWifi({ ...wifi, client_ssid: net.ssid })}
                    className={`flex items-center justify-between gap-2 p-3 rounded-xl border text-left transition cursor-pointer ${
                      wifi.client_ssid === net.ssid
                        ? "border-sky-600 bg-sky-50"
                        : "border-slate-200 bg-white hover:bg-slate-50"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-slate-900 truncate flex items-center gap-1.5">
                        <span>{net.ssid}</span>
                        {net.in_use && (
                          <span className="px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700 text-[10px]">
                            Connected
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 font-mono">
                        {net.freq} • {net.security}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0 text-xs font-mono font-bold text-sky-700">
                      {net.security !== "OPEN" && <Lock className="w-3 h-3 text-slate-400" />}
                      {net.signal}%
                    </div>
                  </button>
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("wifiClientSsid")} *
                </label>
                <input
                  type="text"
                  required
                  value={wifi.client_ssid}
                  onChange={(e) => setWifi({ ...wifi, client_ssid: e.target.value })}
                  placeholder="Factory-Office-5G"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("wifiClientPassword")}
                </label>
                <div className="relative">
                  <input
                    type={showClientPass ? "text" : "password"}
                    value={wifi.client_password}
                    onChange={(e) => setWifi({ ...wifi, client_password: e.target.value })}
                    className="w-full px-3 py-2 pr-9 rounded-xl border border-slate-300 bg-white text-sm font-mono"
                  />
                  <button
                    type="button"
                    onClick={() => setShowClientPass((v) => !v)}
                    className="absolute right-2.5 top-2.5 text-slate-400 hover:text-slate-600 cursor-pointer"
                  >
                    {showClientPass ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        <div className="pt-2 flex items-center justify-end">
          <button
            type="submit"
            disabled={!hasWifi || saving}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
          >
            <Save className="w-4 h-4" />
            {saving ? t("saving") : t("wifiSaveBtn")}
          </button>
        </div>
      </form>
    </div>
  );
};
