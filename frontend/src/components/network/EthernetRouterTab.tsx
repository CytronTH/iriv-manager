import React, { useEffect, useState } from "react";
import { Network, Router, Globe, Sliders, Save } from "lucide-react";
import {
  api,
  type DhcpServerConfig,
  type InterfacePortConfig,
  type NetworkStateResponse,
} from "../../api/client";
import { useI18n } from "../../i18n";
import { DhcpRouterEditor } from "./DhcpRouterEditor";

interface EthernetRouterTabProps {
  data: NetworkStateResponse;
  wifiAvailable?: boolean;
  onReload: () => Promise<void>;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
  guardLockout: (targetIface: string, action: () => Promise<void>) => void;
}

const DEFAULT_DHCP_FOR = (iface: string): DhcpServerConfig => {
  const oct3 = iface === "eth0" ? 10 : 20;
  return {
    gateway_ip: `192.168.${oct3}.1`,
    prefix_length: 24,
    range_start: `192.168.${oct3}.100`,
    range_end: `192.168.${oct3}.200`,
    lease_time: "12h",
    dns_servers: ["8.8.8.8", "1.1.1.1"],
    internet_mode: "isolated",
    pinned_wan: "",
    reservations: [],
  };
};

export const EthernetRouterTab: React.FC<EthernetRouterTabProps> = ({
  data,
  wifiAvailable = true,
  onReload,
  notify,
  guardLockout,
}) => {
  const { t } = useI18n();
  const hasWifi = wifiAvailable !== false;

  const ethPorts = Array.from(
    new Set([
      "eth0",
      "eth1",
      ...Object.keys(data.board_network.interfaces || {}),
      ...data.interfaces.filter((i) => i.role === "ethernet").map((i) => i.name),
    ])
  );

  const [selectedPort, setSelectedPort] = useState<string>(ethPorts.includes("eth1") ? "eth1" : ethPorts[0] || "eth0");
  const [form, setForm] = useState<InterfacePortConfig>(() => {
    const saved = data.board_network.interfaces?.[selectedPort];
    return {
      mode: saved?.mode || "dhcp_client",
      static_ip: saved?.static_ip || "",
      prefix_length: saved?.prefix_length || 24,
      gateway: saved?.gateway || "",
      dns_servers: saved?.dns_servers || ["8.8.8.8", "1.1.1.1"],
      dhcp: saved?.dhcp || DEFAULT_DHCP_FOR(selectedPort),
    };
  });
  const [staticDnsText, setStaticDnsText] = useState((form.dns_servers || []).join(", "));
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const saved = data.board_network.interfaces?.[selectedPort];
    const next: InterfacePortConfig = {
      mode: saved?.mode || "dhcp_client",
      static_ip: saved?.static_ip || "",
      prefix_length: saved?.prefix_length || 24,
      gateway: saved?.gateway || "",
      dns_servers: saved?.dns_servers || ["8.8.8.8", "1.1.1.1"],
      dhcp: saved?.dhcp || DEFAULT_DHCP_FOR(selectedPort),
    };
    setForm(next);
    setStaticDnsText((next.dns_servers || []).join(", "));
  }, [selectedPort, data.board_network.interfaces]);

  const cellName = data.config.cellular_interface || "usb0";
  const availableWans = [
    ...ethPorts.map((p) => ({ key: p, label: `${p} (Ethernet)` })),
    ...(hasWifi ? [{ key: "wlan0", label: "wlan0 (Wi-Fi Client)" }] : []),
    { key: "cellular", label: `4G LTE (${cellName})` },
  ];

  const doSave = async () => {
    setSaving(true);
    try {
      const payload: InterfacePortConfig = {
        ...form,
        dns_servers: staticDnsText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        dhcp: form.mode === "router" ? form.dhcp || DEFAULT_DHCP_FOR(selectedPort) : form.dhcp,
      };
      const res = await api.updateInterfaceConfig(selectedPort, payload);
      notify(res.ok ? "success" : "error", res.message);
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to update interface");
    } finally {
      setSaving(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    guardLockout(selectedPort, doSave);
  };

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5">
        <div>
          <div className="flex items-center gap-2">
            <Router className="w-5 h-5 text-emerald-600" />
            <h2 className="font-semibold text-slate-900">{t("ethPortsTitle")}</h2>
          </div>
          <p className="text-xs text-slate-500 mt-1">{t("ethPortsDesc")}</p>
        </div>

        {/* Port Selector Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {ethPorts.map((port) => {
            const live = data.interfaces.find((i) => i.name === port);
            const cfg = data.board_network.interfaces?.[port];
            const mode = cfg?.mode || "dhcp_client";
            const isSelected = selectedPort === port;
            const isCurrentSession = data.client_interface === port;
            const leaseCount = (data.dhcp_leases?.[port] || []).length;

            return (
              <button
                key={port}
                type="button"
                onClick={() => setSelectedPort(port)}
                className={`text-left p-4 rounded-xl border transition cursor-pointer ${
                  isSelected
                    ? "border-emerald-600 bg-emerald-50/60 ring-1 ring-emerald-600"
                    : "border-slate-200 bg-white hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Network className="w-4 h-4 text-indigo-600" />
                    <span className="font-mono font-bold text-sm text-slate-900">{port}</span>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold ${
                      live?.state === "UP"
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-slate-200 text-slate-600"
                    }`}
                  >
                    {live?.state || "DOWN"}
                  </span>
                </div>
                <div className="mt-2 font-mono text-xs text-slate-700">
                  {live?.ipv4 ? `${live.ipv4}/${live.prefix_length}` : "--"}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <span
                    className={`px-2 py-0.5 rounded-md text-[10px] font-semibold ${
                      mode === "router"
                        ? "bg-sky-100 text-sky-800"
                        : mode === "static"
                        ? "bg-violet-100 text-violet-800"
                        : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {mode === "router"
                      ? `${t("netRouterModeBadge")} (${leaseCount})`
                      : mode === "static"
                      ? "Static IP"
                      : "DHCP Client"}
                  </span>
                  {isCurrentSession && (
                    <span className="px-2 py-0.5 rounded-md text-[10px] font-semibold bg-amber-100 text-amber-800">
                      {t("netCurrentSessionBadge")}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>

        {/* Mode & Configuration Form for Selected Port */}
        <form onSubmit={handleSubmit} className="pt-4 border-t border-slate-100 space-y-5">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {(
              [
                {
                  id: "dhcp_client" as const,
                  icon: Globe,
                  title: t("ethModeDhcpClient"),
                  desc: t("ethModeDhcpClientDesc"),
                },
                {
                  id: "static" as const,
                  icon: Sliders,
                  title: t("ethModeStatic"),
                  desc: t("ethModeStaticDesc"),
                },
                {
                  id: "router" as const,
                  icon: Router,
                  title: t("ethModeRouter"),
                  desc: t("ethModeRouterDesc"),
                },
              ] as const
            ).map((m) => {
              const Icon = m.icon;
              const active = form.mode === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() =>
                    setForm({
                      ...form,
                      mode: m.id,
                      dhcp: form.dhcp || DEFAULT_DHCP_FOR(selectedPort),
                    })
                  }
                  className={`text-left p-3.5 rounded-xl border transition cursor-pointer ${
                    active
                      ? "border-emerald-600 bg-emerald-50/60 ring-1 ring-emerald-600"
                      : "border-slate-200 bg-white hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center gap-2 mb-1">
                    <Icon className="w-4 h-4 text-emerald-600 shrink-0" />
                    <span className="text-xs font-bold text-slate-900">{m.title}</span>
                  </div>
                  <p className="text-[11px] text-slate-600 leading-relaxed">{m.desc}</p>
                </button>
              );
            })}
          </div>

          {form.mode === "static" && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 bg-slate-50/80 p-4 rounded-xl border border-slate-200">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("staticIpAddr")} *
                </label>
                <input
                  type="text"
                  required
                  value={form.static_ip}
                  onChange={(e) => setForm({ ...form, static_ip: e.target.value })}
                  placeholder="192.168.50.10"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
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
                  value={form.prefix_length}
                  onChange={(e) => setForm({ ...form, prefix_length: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {t("gatewayAddr")}
                </label>
                <input
                  type="text"
                  value={form.gateway}
                  onChange={(e) => setForm({ ...form, gateway: e.target.value })}
                  placeholder="192.168.50.1 (optional)"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">DNS</label>
                <input
                  type="text"
                  value={staticDnsText}
                  onChange={(e) => setStaticDnsText(e.target.value)}
                  placeholder="8.8.8.8, 1.1.1.1"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
                />
              </div>
            </div>
          )}

          {form.mode === "router" && form.dhcp && (
            <DhcpRouterEditor
              iface={selectedPort}
              value={form.dhcp}
              onChange={(nextDhcp) => setForm({ ...form, dhcp: nextDhcp })}
              availableWans={availableWans}
              leases={data.dhcp_leases?.[selectedPort] || []}
              onRefreshLeases={onReload}
            />
          )}

          <div className="pt-2 flex items-center justify-end">
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50 cursor-pointer"
            >
              <Save className="w-4 h-4" />
              {saving ? t("saving") : `${t("ethSaveBtn")} ${selectedPort}`}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
