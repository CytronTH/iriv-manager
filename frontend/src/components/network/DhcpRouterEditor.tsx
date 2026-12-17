import React, { useState } from "react";
import {
  ShieldOff,
  Globe,
  Pin,
  Plus,
  Trash2,
  Users,
  BookmarkCheck,
  RefreshCw,
} from "lucide-react";
import type { DhcpLease, DhcpReservation, DhcpServerConfig } from "../../api/client";
import { useI18n } from "../../i18n";

interface DhcpRouterEditorProps {
  iface: string;
  value: DhcpServerConfig;
  onChange: (next: DhcpServerConfig) => void;
  availableWans: { key: string; label: string }[];
  leases: DhcpLease[];
  onRefreshLeases: () => void;
  showPresets?: boolean;
}

const SUBNET_PRESETS = [
  { label: "192.168.10.x", gw: "192.168.10.1", start: "192.168.10.100", end: "192.168.10.200" },
  { label: "192.168.20.x", gw: "192.168.20.1", start: "192.168.20.100", end: "192.168.20.200" },
  { label: "10.10.0.x", gw: "10.10.0.1", start: "10.10.0.100", end: "10.10.0.200" },
  { label: "10.42.0.x", gw: "10.42.0.1", start: "10.42.0.10", end: "10.42.0.100" },
];

export const DhcpRouterEditor: React.FC<DhcpRouterEditorProps> = ({
  iface,
  value,
  onChange,
  availableWans,
  leases,
  onRefreshLeases,
  showPresets = true,
}) => {
  const { t } = useI18n();
  const [newMac, setNewMac] = useState("");
  const [newIp, setNewIp] = useState("");
  const [newHost, setNewHost] = useState("");
  const [dnsText, setDnsText] = useState((value.dns_servers || []).join(", "));

  React.useEffect(() => {
    setDnsText((value.dns_servers || []).join(", "));
  }, [iface]);

  const update = (patch: Partial<DhcpServerConfig>) => {
    onChange({ ...value, ...patch });
  };

  const applyPreset = (p: (typeof SUBNET_PRESETS)[number]) => {
    update({
      gateway_ip: p.gw,
      prefix_length: 24,
      range_start: p.start,
      range_end: p.end,
    });
  };

  const handleDnsBlur = () => {
    const parsed = dnsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    update({ dns_servers: parsed });
  };

  const addReservation = () => {
    const mac = newMac.trim().toLowerCase().replace(/-/g, ":");
    const ip = newIp.trim();
    const hostname = newHost.trim();
    if (!mac || !ip) return;
    const nextList: DhcpReservation[] = [
      ...value.reservations.filter((r) => r.mac.toLowerCase() !== mac),
      { mac, ip, hostname },
    ];
    update({ reservations: nextList });
    setNewMac("");
    setNewIp("");
    setNewHost("");
  };

  const removeReservation = (mac: string) => {
    update({ reservations: value.reservations.filter((r) => r.mac !== mac) });
  };

  const pinLease = (lease: DhcpLease) => {
    const mac = lease.mac.toLowerCase();
    const nextList: DhcpReservation[] = [
      ...value.reservations.filter((r) => r.mac.toLowerCase() !== mac),
      { mac, ip: lease.ip, hostname: lease.hostname || "" },
    ];
    update({ reservations: nextList });
  };

  const selectableWans = availableWans.filter((w) => w.key !== iface);

  return (
    <div className="space-y-5">
      {/* Subnet & DHCP Pool */}
      <div className="bg-slate-50/80 rounded-xl border border-slate-200 p-4 space-y-4">
        {showPresets && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-slate-600">{t("dhcpPresetsLabel")}</span>
            {SUBNET_PRESETS.map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={() => applyPreset(p)}
                className="px-2.5 py-1 rounded-lg bg-white border border-slate-200 hover:border-emerald-400 hover:text-emerald-700 text-[11px] font-mono font-medium text-slate-700 transition cursor-pointer"
              >
                {p.label}
              </button>
            ))}
          </div>
        )}

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("dhcpGatewayIp")}
            </label>
            <input
              type="text"
              value={value.gateway_ip}
              onChange={(e) => update({ gateway_ip: e.target.value })}
              placeholder="192.168.20.1"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("dhcpPrefixLen")}
            </label>
            <input
              type="number"
              min={8}
              max={30}
              value={value.prefix_length}
              onChange={(e) => update({ prefix_length: Number(e.target.value) })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("dhcpLeaseTime")}
            </label>
            <select
              value={value.lease_time}
              onChange={(e) => update({ lease_time: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
            >
              <option value="1h">1h</option>
              <option value="6h">6h</option>
              <option value="12h">12h</option>
              <option value="24h">24h</option>
              <option value="7d">7d</option>
              <option value="infinite">infinite</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("dhcpRangeStart")}
            </label>
            <input
              type="text"
              value={value.range_start}
              onChange={(e) => update({ range_start: e.target.value })}
              placeholder="192.168.20.100"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("dhcpRangeEnd")}
            </label>
            <input
              type="text"
              value={value.range_end}
              onChange={(e) => update({ range_end: e.target.value })}
              placeholder="192.168.20.200"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("dhcpDnsServers")}
            </label>
            <input
              type="text"
              value={dnsText}
              onChange={(e) => setDnsText(e.target.value)}
              onBlur={handleDnsBlur}
              placeholder="8.8.8.8, 1.1.1.1"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono"
            />
          </div>
        </div>
      </div>

      {/* Internet Sharing (NAT) Policy */}
      <div className="space-y-2.5">
        <h4 className="text-xs font-bold uppercase tracking-wide text-slate-700">
          {t("natPolicyTitle")}
        </h4>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {(
            [
              {
                id: "isolated" as const,
                icon: ShieldOff,
                title: t("natIsolatedTitle"),
                desc: t("natIsolatedDesc"),
                activeCls: "border-slate-700 bg-slate-50 ring-1 ring-slate-700",
                iconCls: "text-slate-700",
              },
              {
                id: "auto_wan" as const,
                icon: Globe,
                title: t("natAutoWanTitle"),
                desc: t("natAutoWanDesc"),
                activeCls: "border-emerald-600 bg-emerald-50/70 ring-1 ring-emerald-600",
                iconCls: "text-emerald-600",
              },
              {
                id: "pin_wan" as const,
                icon: Pin,
                title: t("natPinWanTitle"),
                desc: t("natPinWanDesc"),
                activeCls: "border-sky-600 bg-sky-50/70 ring-1 ring-sky-600",
                iconCls: "text-sky-600",
              },
            ] as const
          ).map((opt) => {
            const Icon = opt.icon;
            const selected = value.internet_mode === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() =>
                  update({
                    internet_mode: opt.id,
                    pinned_wan:
                      opt.id === "pin_wan" && !value.pinned_wan && selectableWans.length > 0
                        ? selectableWans[0].key
                        : value.pinned_wan,
                  })
                }
                className={`text-left p-3.5 rounded-xl border transition cursor-pointer ${
                  selected
                    ? opt.activeCls
                    : "border-slate-200 bg-white hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center gap-2 mb-1">
                  <Icon className={`w-4 h-4 shrink-0 ${opt.iconCls}`} />
                  <span className="text-xs font-bold text-slate-900">{opt.title}</span>
                </div>
                <p className="text-[11px] text-slate-600 leading-relaxed">{opt.desc}</p>
              </button>
            );
          })}
        </div>

        {value.internet_mode === "pin_wan" && (
          <div className="bg-sky-50/70 border border-sky-200 rounded-xl p-3.5 flex flex-col sm:flex-row sm:items-center gap-3">
            <label className="text-xs font-semibold text-sky-900 shrink-0">
              {t("natPinWanSelectLabel")}:
            </label>
            <select
              value={value.pinned_wan}
              onChange={(e) => update({ pinned_wan: e.target.value })}
              className="px-3 py-1.5 rounded-xl border border-sky-300 bg-white text-xs font-mono font-semibold text-slate-900"
            >
              {selectableWans.map((w) => (
                <option key={w.key} value={w.key}>
                  {w.label}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* Static DHCP Reservations (MAC -> Fixed IP) */}
      <div className="border-t border-slate-100 pt-4 space-y-3">
        <div>
          <div className="flex items-center gap-2">
            <BookmarkCheck className="w-4 h-4 text-emerald-600" />
            <h4 className="text-xs font-bold text-slate-800">{t("dhcpReservationsTitle")}</h4>
          </div>
          <p className="text-[11px] text-slate-500 mt-0.5">{t("dhcpReservationsDesc")}</p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
          <input
            type="text"
            value={newMac}
            onChange={(e) => setNewMac(e.target.value)}
            placeholder={t("dhcpResMac")}
            className="sm:col-span-4 px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
          />
          <input
            type="text"
            value={newIp}
            onChange={(e) => setNewIp(e.target.value)}
            placeholder={t("dhcpResIp")}
            className="sm:col-span-3 px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
          />
          <input
            type="text"
            value={newHost}
            onChange={(e) => setNewHost(e.target.value)}
            placeholder={t("dhcpResHost")}
            className="sm:col-span-3 px-3 py-2 rounded-xl border border-slate-300 text-xs"
          />
          <button
            type="button"
            onClick={addReservation}
            className="sm:col-span-2 inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            {t("dhcpResAddBtn")}
          </button>
        </div>

        {value.reservations.length > 0 && (
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                <tr className="text-left">
                  <th className="py-2 px-3">MAC</th>
                  <th className="py-2 px-3">Reserved IP</th>
                  <th className="py-2 px-3">Hostname</th>
                  <th className="py-2 px-3 text-right">{t("actions")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono bg-white">
                {value.reservations.map((r) => (
                  <tr key={r.mac}>
                    <td className="py-2 px-3">{r.mac}</td>
                    <td className="py-2 px-3 font-semibold text-emerald-700">{r.ip}</td>
                    <td className="py-2 px-3 font-sans text-slate-700">{r.hostname || "--"}</td>
                    <td className="py-2 px-3 text-right">
                      <button
                        type="button"
                        onClick={() => removeReservation(r.mac)}
                        className="p-1 text-rose-600 hover:bg-rose-50 rounded-lg cursor-pointer"
                        title={t("delete")}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Active Connected DHCP Leases */}
      <div className="border-t border-slate-100 pt-4 space-y-2.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Users className="w-4 h-4 text-sky-600" />
            <h4 className="text-xs font-bold text-slate-800">{t("dhcpLeasesTitle")}</h4>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-sky-100 text-sky-800">
              {leases.length}
            </span>
          </div>
          <button
            type="button"
            onClick={onRefreshLeases}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold text-slate-600 hover:bg-slate-100 cursor-pointer"
          >
            <RefreshCw className="w-3 h-3" />
            {t("refresh")}
          </button>
        </div>

        {leases.length === 0 ? (
          <p className="text-xs text-slate-400 italic bg-slate-50 rounded-xl p-3 border border-slate-100">
            {t("dhcpLeasesEmpty")}
          </p>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                <tr className="text-left">
                  <th className="py-2 px-3">IP Address</th>
                  <th className="py-2 px-3">MAC Address</th>
                  <th className="py-2 px-3">Hostname</th>
                  <th className="py-2 px-3">Type</th>
                  <th className="py-2 px-3 text-right">{t("actions")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono bg-white">
                {leases.map((l) => (
                  <tr key={`${l.mac}-${l.ip}`}>
                    <td className="py-2 px-3 font-semibold text-slate-900">{l.ip}</td>
                    <td className="py-2 px-3 text-slate-600">{l.mac}</td>
                    <td className="py-2 px-3 font-sans text-slate-800">{l.hostname || "--"}</td>
                    <td className="py-2 px-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-sans font-semibold ${
                          l.is_static
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-slate-100 text-slate-600"
                        }`}
                      >
                        {l.is_static ? "Static" : "Dynamic"}
                      </span>
                    </td>
                    <td className="py-2 px-3 text-right">
                      {!l.is_static && (
                        <button
                          type="button"
                          onClick={() => pinLease(l)}
                          className="text-[11px] font-sans font-semibold text-emerald-700 hover:underline cursor-pointer"
                        >
                          {t("dhcpPinLeaseBtn")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
