import React, { useEffect, useState } from "react";
import {
  ArrowUp,
  ArrowDown,
  GripVertical,
  Route,
  Save,
  Plus,
  Trash2,
  SlidersHorizontal,
  Wifi,
  Network,
  Radio,
  CheckCircle2,
  AlertCircle,
} from "lucide-react";
import {
  api,
  type NetworkInterface,
  type NetworkStateResponse,
  type WanPriorityItem,
} from "../../api/client";
import { useI18n } from "../../i18n";

interface WanRoutingTabProps {
  data: NetworkStateResponse;
  wifiAvailable?: boolean;
  onReload: () => Promise<void>;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}

export const WanRoutingTab: React.FC<WanRoutingTabProps> = ({
  data,
  wifiAvailable = true,
  onReload,
  notify,
}) => {
  const { t } = useI18n();
  const hasWifi = wifiAvailable !== false;
  const [items, setItems] = useState<WanPriorityItem[]>(() =>
    data.board_network.wan_priority.filter((it) => hasWifi || it.interface !== "wlan0")
  );
  const [useCustomMetrics, setUseCustomMetrics] = useState<boolean>(
    data.board_network.use_custom_metrics
  );
  const [dragIdx, setDragIdx] = useState<number | null>(null);
  const [savingWan, setSavingWan] = useState(false);

  // Static route form
  const [srDest, setSrDest] = useState("");
  const [srGw, setSrGw] = useState("");
  const [srIface, setSrIface] = useState("eth1");
  const [srMetric, setSrMetric] = useState(100);
  const [srComment, setSrComment] = useState("");
  const [addingRoute, setAddingRoute] = useState(false);

  useEffect(() => {
    setItems(
      data.board_network.wan_priority.filter((it) => hasWifi || it.interface !== "wlan0")
    );
    setUseCustomMetrics(data.board_network.use_custom_metrics);
  }, [data.board_network.wan_priority, data.board_network.use_custom_metrics, hasWifi]);

  const cellIfaceName = data.config.cellular_interface || "usb0";
  const activePrimaryDev = data.routes.find((r) => r.dst === "default")?.dev || "";

  const resolveIfaceName = (key: string) => (key === "cellular" ? cellIfaceName : key);

  const findLiveIface = (key: string): NetworkInterface | undefined => {
    const real = resolveIfaceName(key);
    return data.interfaces.find((i) => i.name === real);
  };

  const blockedReasonLabel = (reason: string): string => {
    switch (reason) {
      case "router_dhcp":
        return t("wanBlockedRouter");
      case "wifi_ap":
        return t("wanBlockedAp");
      case "wifi_disabled":
        return t("wanBlockedWifiOff");
      case "hardware_absent":
        return t("wanBlockedNoHw");
      case "static_no_gateway":
        return t("wanBlockedNoGw");
      default:
        return "";
    }
  };

  const moveItem = (from: number, to: number) => {
    if (to < 0 || to >= items.length || from === to) return;
    const next = [...items];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    setItems(next);
  };

  const toggleItem = (idx: number) => {
    const next = items.map((it, i) => (i === idx ? { ...it, enabled: !it.enabled } : it));
    setItems(next);
  };

  const updateCustomMetric = (idx: number, metric: number) => {
    const next = items.map((it, i) => (i === idx ? { ...it, custom_metric: metric } : it));
    setItems(next);
  };

  const handleSaveWan = async () => {
    setSavingWan(true);
    try {
      const hiddenWlan = !hasWifi
        ? data.board_network.wan_priority.find((it) => it.interface === "wlan0")
        : undefined;
      const payloadItems = hiddenWlan ? [...items, { ...hiddenWlan, enabled: false }] : items;
      const res = await api.updateWanPriority(payloadItems, useCustomMetrics);
      notify(res.ok ? "success" : "warn", res.message);
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to apply WAN priority");
    } finally {
      setSavingWan(false);
    }
  };

  const handleAddStaticRoute = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!srDest.trim()) return;
    setAddingRoute(true);
    try {
      const res = await api.addStaticRoute({
        destination: srDest.trim(),
        gateway: srGw.trim(),
        interface: srIface,
        metric: srMetric,
        comment: srComment.trim(),
      });
      notify(res.ok ? "success" : "error", res.message);
      if (res.ok) {
        setSrDest("");
        setSrGw("");
        setSrComment("");
      }
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to add static route");
    } finally {
      setAddingRoute(false);
    }
  };

  const handleDeleteStaticRoute = async (id: string) => {
    try {
      const res = await api.deleteStaticRoute(id);
      notify(res.ok ? "success" : "warn", res.message);
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to remove static route");
    }
  };

  const ifaceIcon = (key: string) => {
    if (key === "wlan0") return <Wifi className="w-4 h-4 text-sky-600" />;
    if (key === "cellular") return <Radio className="w-4 h-4 text-emerald-600" />;
    return <Network className="w-4 h-4 text-indigo-600" />;
  };

  const ifaceDisplayTitle = (key: string) => {
    if (key === "cellular") return `4G LTE Cellular (${cellIfaceName})`;
    if (key === "wlan0") return "Wi-Fi (wlan0)";
    if (key === "eth0") return "Ethernet 0 (eth0)";
    if (key === "eth1") return "Ethernet 1 (eth1)";
    return key;
  };

  const staticRouteIfaces = Array.from(
    new Set([
      "eth0",
      "eth1",
      ...(hasWifi ? ["wlan0"] : []),
      cellIfaceName,
      ...data.interfaces.map((i) => i.name),
    ])
  ).filter((name) => hasWifi || name !== "wlan0");

  return (
    <div className="space-y-6">
      {/* Multi-WAN Priority Order Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Route className="w-5 h-5 text-emerald-600" />
              <h2 className="font-semibold text-slate-900">{t("wanPriorityTitle")}</h2>
            </div>
            <p className="text-xs text-slate-500 mt-1 leading-relaxed">{t("wanPriorityDesc")}</p>
          </div>
          <span className="text-xs font-mono px-2.5 py-1 rounded-full bg-slate-100 text-slate-600 self-start">
            Backend: {data.backend}
          </span>
        </div>

        {/* Visual Drag-and-Drop / Arrow Ordered List */}
        <div className="space-y-2.5">
          {items.map((item, idx) => {
            const realName = resolveIfaceName(item.interface);
            const live = findLiveIface(item.interface);
            const planEntry = data.wan_plan[realName];
            const blocked = Boolean(planEntry?.blocked_reason);
            const effectiveMetric = useCustomMetrics ? item.custom_metric : (idx + 1) * 100;
            const isActivePrimary = activePrimaryDev === realName && !blocked && item.enabled;

            return (
              <div
                key={item.interface}
                draggable
                onDragStart={() => setDragIdx(idx)}
                onDragOver={(e) => e.preventDefault()}
                onDrop={() => {
                  if (dragIdx !== null) moveItem(dragIdx, idx);
                  setDragIdx(null);
                }}
                onDragEnd={() => setDragIdx(null)}
                className={`flex flex-col sm:flex-row sm:items-center gap-3 p-3.5 rounded-xl border transition ${
                  dragIdx === idx
                    ? "opacity-60 border-emerald-400 bg-emerald-50/40"
                    : isActivePrimary
                    ? "border-emerald-400 bg-emerald-50/50"
                    : blocked || !item.enabled
                    ? "border-slate-200 bg-slate-50/70"
                    : "border-slate-200 bg-white hover:border-slate-300"
                }`}
              >
                <div className="flex items-center gap-3 flex-1 min-w-0">
                  <GripVertical className="w-4 h-4 text-slate-400 cursor-grab shrink-0 hidden sm:block" />

                  {/* Rank badge */}
                  <span
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold shrink-0 ${
                      idx === 0 && item.enabled && !blocked
                        ? "bg-emerald-600 text-white"
                        : "bg-slate-200/80 text-slate-700"
                    }`}
                  >
                    {idx === 0 ? t("wanRankPrimary") : `${t("wanRankBackup")} ${idx}`}
                  </span>

                  <div className="w-8 h-8 rounded-lg bg-slate-100 flex items-center justify-center shrink-0">
                    {ifaceIcon(item.interface)}
                  </div>

                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-slate-900">
                        {ifaceDisplayTitle(item.interface)}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold ${
                          live?.state === "UP"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-slate-200 text-slate-600"
                        }`}
                      >
                        {live?.state || "DOWN"}
                      </span>
                      {isActivePrimary && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-600 text-white">
                          <CheckCircle2 className="w-3 h-3" />
                          {t("netActiveWanBadge")}
                        </span>
                      )}
                    </div>

                    <div className="text-[11px] text-slate-500 mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono">
                      <span>IP: {live?.ipv4 ? `${live.ipv4}/${live.prefix_length}` : "--"}</span>
                      <span>GW: {live?.gateway || "--"}</span>
                      <span className="text-slate-400">Metric: {effectiveMetric}</span>
                    </div>

                    {blocked && (
                      <div className="mt-1 inline-flex items-center gap-1 text-[11px] text-amber-700 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded-md">
                        <AlertCircle className="w-3 h-3 shrink-0" />
                        <span>{blockedReasonLabel(planEntry.blocked_reason)}</span>
                      </div>
                    )}
                  </div>
                </div>

                {/* Controls: Custom Metric (if advanced), WAN Toggle, Up/Down Arrows */}
                <div className="flex items-center justify-between sm:justify-end gap-3 pt-2 sm:pt-0 border-t sm:border-t-0 border-slate-100">
                  {useCustomMetrics && (
                    <input
                      type="number"
                      min={10}
                      max={2000}
                      value={item.custom_metric}
                      onChange={(e) => updateCustomMetric(idx, Number(e.target.value))}
                      className="w-20 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-mono text-center bg-white"
                      aria-label={`Metric for ${item.interface}`}
                    />
                  )}

                  <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      disabled={blocked}
                      checked={!blocked && item.enabled}
                      onChange={() => toggleItem(idx)}
                      className="rounded border-slate-300 text-emerald-600 disabled:opacity-40"
                    />
                    <span className={blocked ? "text-slate-400" : "font-medium"}>
                      {t("wanToggleLabel")}
                    </span>
                  </label>

                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={idx === 0}
                      onClick={() => moveItem(idx, idx - 1)}
                      className="p-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 disabled:opacity-30 cursor-pointer"
                      title="Move Up"
                    >
                      <ArrowUp className="w-3.5 h-3.5 text-slate-700" />
                    </button>
                    <button
                      type="button"
                      disabled={idx === items.length - 1}
                      onClick={() => moveItem(idx, idx + 1)}
                      className="p-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 disabled:opacity-30 cursor-pointer"
                      title="Move Down"
                    >
                      <ArrowDown className="w-3.5 h-3.5 text-slate-700" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {/* Collapsible Advanced Metric Override */}
        <div className="pt-2 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={useCustomMetrics}
                onChange={(e) => setUseCustomMetrics(e.target.checked)}
                className="rounded border-slate-300 text-emerald-600"
              />
              <SlidersHorizontal className="w-3.5 h-3.5 text-slate-500" />
              {t("wanAdvancedMetricToggle")}
            </label>
            <p className="text-[11px] text-slate-500 mt-0.5 ml-6">{t("wanAdvancedMetricHint")}</p>
          </div>

          <button
            type="button"
            disabled={savingWan}
            onClick={handleSaveWan}
            className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50 cursor-pointer shrink-0"
          >
            <Save className="w-4 h-4" />
            {savingWan ? t("saving") : t("wanSavePriorityBtn")}
          </button>
        </div>
      </div>

      {/* Custom Static Routes + Live Kernel Routing Table */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div>
            <h3 className="font-semibold text-slate-900 text-sm">{t("staticRoutesTitle")}</h3>
            <p className="text-xs text-slate-500 mt-0.5">{t("staticRoutesDesc")}</p>
          </div>

          <form onSubmit={handleAddStaticRoute} className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
            <div className="sm:col-span-4">
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                {t("staticRouteDest")} *
              </label>
              <input
                type="text"
                required
                value={srDest}
                onChange={(e) => setSrDest(e.target.value)}
                placeholder="192.168.50.0/24"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
              />
            </div>
            <div className="sm:col-span-4">
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                {t("staticRouteGw")}
              </label>
              <input
                type="text"
                value={srGw}
                onChange={(e) => setSrGw(e.target.value)}
                placeholder="192.168.20.254"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                {t("staticRouteIface")}
              </label>
              <select
                value={srIface}
                onChange={(e) => setSrIface(e.target.value)}
                className="w-full px-2.5 py-2 rounded-xl border border-slate-300 bg-white text-xs font-mono"
              >
                {staticRouteIfaces.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                {t("staticRouteMetric")}
              </label>
              <input
                type="number"
                min={1}
                max={9999}
                value={srMetric}
                onChange={(e) => setSrMetric(Number(e.target.value))}
                className="w-full px-2.5 py-2 rounded-xl border border-slate-300 text-xs font-mono"
              />
            </div>
            <div className="sm:col-span-8">
              <input
                type="text"
                value={srComment}
                onChange={(e) => setSrComment(e.target.value)}
                placeholder={t("staticRouteComment")}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div className="sm:col-span-4">
              <button
                type="submit"
                disabled={addingRoute}
                className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                {t("staticRouteAddBtn")}
              </button>
            </div>
          </form>

          {data.board_network.static_routes.length === 0 ? (
            <p className="text-xs text-slate-400 italic bg-slate-50 rounded-xl p-3 border border-slate-100">
              {t("staticRouteEmpty")}
            </p>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-xs">
                <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                  <tr className="text-left">
                    <th className="py-2 px-3">Destination</th>
                    <th className="py-2 px-3">Gateway</th>
                    <th className="py-2 px-3">Dev</th>
                    <th className="py-2 px-3">Metric</th>
                    <th className="py-2 px-3">Note</th>
                    <th className="py-2 px-3 text-right">{t("actions")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono">
                  {data.board_network.static_routes.map((sr) => (
                    <tr key={sr.id}>
                      <td className="py-2 px-3 font-semibold text-slate-900">{sr.destination}</td>
                      <td className="py-2 px-3">{sr.gateway || "direct"}</td>
                      <td className="py-2 px-3 text-emerald-700 font-semibold">{sr.interface}</td>
                      <td className="py-2 px-3">{sr.metric}</td>
                      <td className="py-2 px-3 font-sans text-slate-600">{sr.comment || "--"}</td>
                      <td className="py-2 px-3 text-right">
                        <button
                          type="button"
                          onClick={() => handleDeleteStaticRoute(sr.id)}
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

        {/* Live Kernel Routing Table */}
        <div className="lg:col-span-5 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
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
                {data.routes.map((r, i) => (
                  <tr key={i} className={i === 0 && r.dst === "default" ? "bg-emerald-50/60" : ""}>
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
