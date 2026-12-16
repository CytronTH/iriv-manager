import React, { useCallback, useEffect, useState } from "react";
import { Network, Usb, Save, Route } from "lucide-react";
import {
  api,
  type NetworkConfig,
  type NetworkInterface,
  type RouteEntry,
} from "../api/client";
import { useI18n } from "../i18n";

export const NetworkPage: React.FC<{
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ notify }) => {
  const { t } = useI18n();
  const [backend, setBackend] = useState("");
  const [config, setConfig] = useState<NetworkConfig | null>(null);
  const [usbMode, setUsbMode] = useState<"ECM" | "QMI" | "MBIM" | "RNDIS">("ECM");
  const [currentUsbMode, setCurrentUsbMode] = useState("UNKNOWN");
  const [rebootAfterUsb, setRebootAfterUsb] = useState(true);
  const [interfaces, setInterfaces] = useState<NetworkInterface[]>([]);
  const [routes, setRoutes] = useState<RouteEntry[]>([]);
  const [savingNet, setSavingNet] = useState(false);
  const [savingUsb, setSavingUsb] = useState(false);

  const loadNetwork = useCallback(async () => {
    try {
      const data = await api.getNetwork();
      setBackend(data.backend);
      setConfig(data.config);
      setCurrentUsbMode(data.usb_mode);
      if (["ECM", "QMI", "MBIM", "RNDIS"].includes(data.usb_mode)) {
        setUsbMode(data.usb_mode as "ECM" | "QMI" | "MBIM" | "RNDIS");
      }
      setInterfaces(data.interfaces);
      setRoutes(data.routes);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load network state");
    }
  }, [notify]);

  useEffect(() => {
    loadNetwork();
  }, [loadNetwork]);

  const handleSaveNetwork = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!config) return;
    setSavingNet(true);
    try {
      const res = await api.updateNetworkConfig(config);
      notify(res.ok ? "success" : "error", res.message);
      await loadNetwork();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to update network config");
    } finally {
      setSavingNet(false);
    }
  };

  const handleUsbMode = async () => {
    setSavingUsb(true);
    try {
      const res = await api.setUsbMode(usbMode, rebootAfterUsb);
      notify(res.ok ? "success" : "error", res.message);
      await loadNetwork();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to switch USB mode");
    } finally {
      setSavingUsb(false);
    }
  };

  if (!config) {
    return <div className="text-sm text-slate-500 py-12 text-center">{t("loading")}</div>;
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Linux Static IP & Failover Form */}
        <form
          onSubmit={handleSaveNetwork}
          className="lg:col-span-8 bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5"
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Network className="w-5 h-5 text-emerald-600" />
              <h2 className="font-semibold text-slate-900">{t("linuxIpTitle")}</h2>
            </div>
            <span className="text-xs font-mono px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-600">
              Backend: {backend}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                {t("cellularInterface")}
              </label>
              <input
                type="text"
                value={config.cellular_interface}
                onChange={(e) => setConfig({ ...config, cellular_interface: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("ipModeLabel")}</label>
              <select
                value={config.ip_mode}
                onChange={(e) =>
                  setConfig({ ...config, ip_mode: e.target.value as "dhcp" | "static" })
                }
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="dhcp">{t("ipModeDhcp")}</option>
                <option value="static">{t("ipModeStatic")}</option>
              </select>
            </div>

            {config.ip_mode === "static" && (
              <>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {t("staticIpAddr")} *
                  </label>
                  <input
                    type="text"
                    required
                    value={config.static_ip}
                    onChange={(e) => setConfig({ ...config, static_ip: e.target.value })}
                    placeholder="10.55.12.20"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {t("prefixLen")}
                  </label>
                  <input
                    type="number"
                    min={8}
                    max={32}
                    value={config.prefix_length}
                    onChange={(e) => setConfig({ ...config, prefix_length: Number(e.target.value) })}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {t("gatewayAddr")}
                  </label>
                  <input
                    type="text"
                    value={config.gateway}
                    onChange={(e) => setConfig({ ...config, gateway: e.target.value })}
                    placeholder="10.55.12.1"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
                  />
                </div>
              </>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("dnsPrimary")}</label>
              <input
                type="text"
                value={config.dns_primary}
                onChange={(e) => setConfig({ ...config, dns_primary: e.target.value })}
                placeholder="8.8.8.8"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("dnsSecondary")}</label>
              <input
                type="text"
                value={config.dns_secondary}
                onChange={(e) => setConfig({ ...config, dns_secondary: e.target.value })}
                placeholder="1.1.1.1"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
              />
            </div>
          </div>

          {/* Failover Routing Priority */}
          <div className="pt-4 border-t border-slate-100 space-y-4">
            <div className="flex items-center gap-2">
              <Route className="w-5 h-5 text-sky-600" />
              <h3 className="font-semibold text-slate-900">{t("failoverTitle")}</h3>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("routingModeLabel")}
                </label>
                <select
                  value={config.routing_mode}
                  onChange={(e) =>
                    setConfig({
                      ...config,
                      routing_mode: e.target.value as NetworkConfig["routing_mode"],
                    })
                  }
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="eth_primary">{t("routingEthPrimary")}</option>
                  <option value="cellular_primary">{t("routingCellPrimary")}</option>
                  <option value="custom">{t("routingCustom")}</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">{t("ethInterface")}</label>
                <input
                  type="text"
                  value={config.eth_interface}
                  onChange={(e) => setConfig({ ...config, eth_interface: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
                />
              </div>

              {config.routing_mode === "custom" && (
                <>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      {t("ethMetric")}
                    </label>
                    <input
                      type="number"
                      min={10}
                      max={2000}
                      value={config.eth_metric}
                      onChange={(e) => setConfig({ ...config, eth_metric: Number(e.target.value) })}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      {t("cellMetric")}
                    </label>
                    <input
                      type="number"
                      min={10}
                      max={2000}
                      value={config.cellular_metric}
                      onChange={(e) => setConfig({ ...config, cellular_metric: Number(e.target.value) })}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
                    />
                  </div>
                </>
              )}
            </div>
          </div>

          <button
            type="submit"
            disabled={savingNet}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50 cursor-pointer"
          >
            <Save className="w-4 h-4" />
            {savingNet ? t("saving") : t("saveNetworkBtn")}
          </button>
        </form>

        {/* USB Network Mode Card */}
        <div className="lg:col-span-4 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs h-fit space-y-4">
          <div className="flex items-center gap-2">
            <Usb className="w-5 h-5 text-slate-700" />
            <h3 className="font-semibold text-slate-900 text-sm">{t("usbModeTitle")}</h3>
          </div>
          <p className="text-xs text-slate-500 leading-relaxed">{t("usbModeDesc")}</p>

          <div className="text-xs bg-slate-50 px-3 py-2 rounded-xl border border-slate-100 flex justify-between">
            <span className="text-slate-500">Current:</span>
            <span className="font-mono font-bold text-emerald-700">{currentUsbMode}</span>
          </div>

          <div className="grid grid-cols-2 gap-2">
            {(["ECM", "QMI", "RNDIS", "MBIM"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setUsbMode(m)}
                className={`py-2.5 px-3 rounded-xl text-xs font-mono font-semibold border transition cursor-pointer ${
                  usbMode === m
                    ? "bg-emerald-600 text-white border-emerald-600"
                    : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
                }`}
              >
                {m} {m === "ECM" ? "★" : ""}
              </button>
            ))}
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={rebootAfterUsb}
              onChange={(e) => setRebootAfterUsb(e.target.checked)}
              className="rounded border-slate-300 text-emerald-600"
            />
            {t("usbRebootCheck")}
          </label>

          <button
            type="button"
            disabled={savingUsb}
            onClick={handleUsbMode}
            className="w-full py-2.5 px-4 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
          >
            {savingUsb ? t("applying") : t("applyUsbMode")}
          </button>
        </div>
      </div>

      {/* Live Interfaces & Routes */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
          <h3 className="font-semibold text-slate-900 text-sm mb-3">{t("interfacesTableTitle")}</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500 border-b border-slate-100">
                  <th className="py-2 pr-2">Interface</th>
                  <th className="py-2 pr-2">State</th>
                  <th className="py-2 pr-2">IPv4</th>
                  <th className="py-2 pr-2">Gateway</th>
                  <th className="py-2">Metric</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono">
                {interfaces.map((iface) => (
                  <tr key={iface.name}>
                    <td className="py-2 pr-2 font-semibold text-slate-900">{iface.name}</td>
                    <td className="py-2 pr-2">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] ${
                          iface.state === "UP"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-slate-100 text-slate-600"
                        }`}
                      >
                        {iface.state}
                      </span>
                    </td>
                    <td className="py-2 pr-2">{iface.ipv4 ? `${iface.ipv4}/${iface.prefix_length}` : "--"}</td>
                    <td className="py-2 pr-2">{iface.gateway || "--"}</td>
                    <td className="py-2">{iface.metric}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
          <h3 className="font-semibold text-slate-900 text-sm mb-3">{t("routesTableTitle")}</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500 border-b border-slate-100">
                  <th className="py-2 pr-2">Destination</th>
                  <th className="py-2 pr-2">Gateway</th>
                  <th className="py-2 pr-2">Dev</th>
                  <th className="py-2">Metric</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono">
                {routes.map((r, i) => (
                  <tr key={i} className={i === 0 && r.dst === "default" ? "bg-emerald-50/50" : ""}>
                    <td className="py-2 pr-2 font-semibold">{r.dst}</td>
                    <td className="py-2 pr-2">{r.gateway || "--"}</td>
                    <td className="py-2 pr-2 text-emerald-700 font-semibold">{r.dev}</td>
                    <td className="py-2">{r.metric}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
};
