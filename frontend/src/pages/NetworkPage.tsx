import React, { useCallback, useEffect, useState } from "react";
import { Route, Router, Wifi, Usb, RefreshCw, Network, Radio, ShieldCheck } from "lucide-react";
import { api, type NetworkStateResponse } from "../api/client";
import { useI18n } from "../i18n";
import { WanRoutingTab } from "../components/network/WanRoutingTab";
import { EthernetRouterTab } from "../components/network/EthernetRouterTab";
import { WifiApTab } from "../components/network/WifiApTab";
import { CellularUsbTab } from "../components/network/CellularUsbTab";
import { LockoutConfirmModal } from "../components/network/LockoutConfirmModal";

type NetTabId = "wan" | "ethernet" | "wifi" | "cellular";

export const NetworkPage: React.FC<{
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ notify }) => {
  const { t } = useI18n();
  const [data, setData] = useState<NetworkStateResponse | null>(null);
  const [activeTab, setActiveTab] = useState<NetTabId>("wan");
  const [refreshing, setRefreshing] = useState(false);

  // Lockout confirmation modal state
  const [lockoutState, setLockoutState] = useState<{
    open: boolean;
    iface: string;
    pendingAction: (() => Promise<void>) | null;
  }>({ open: false, iface: "", pendingAction: null });

  const loadNetwork = useCallback(async () => {
    setRefreshing(true);
    try {
      const res = await api.getNetwork();
      setData(res);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load network state");
    } finally {
      setRefreshing(false);
    }
  }, [notify]);

  useEffect(() => {
    loadNetwork();
  }, [loadNetwork]);

  const guardLockout = useCallback(
    (targetIface: string, action: () => Promise<void>) => {
      if (data?.client_interface && data.client_interface === targetIface) {
        setLockoutState({ open: true, iface: targetIface, pendingAction: action });
        return;
      }
      void action();
    },
    [data?.client_interface]
  );

  if (!data) {
    return <div className="text-sm text-slate-500 py-12 text-center">{t("loading")}</div>;
  }

  const activeWanDev = data.routes.find((r) => r.dst === "default")?.dev || "";
  const wifiAvailable = data.wifi_available !== false;

  const tabs: {
    id: NetTabId;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    alertDot?: boolean;
  }[] = [
    { id: "wan", label: t("netTabWan"), icon: Route },
    { id: "ethernet", label: t("netTabEthernet"), icon: Router },
    {
      id: "wifi",
      label: t("netTabWifi"),
      icon: Wifi,
      alertDot: wifiAvailable && Boolean(data.nodered_hotspot?.active_conflict),
    },
    { id: "cellular", label: t("netTabCellular"), icon: Usb },
  ];

  const renderIfaceIcon = (role: string) => {
    if (role === "wifi") return <Wifi className="w-4 h-4 text-sky-600" />;
    if (role === "cellular") return <Radio className="w-4 h-4 text-emerald-600" />;
    return <Network className="w-4 h-4 text-indigo-600" />;
  };

  return (
    <div className="space-y-6">
      {/* Live Interface Summary Strip */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h1 className="font-bold text-sm sm:text-base text-slate-900">{t("navNetwork")}</h1>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
              {data.backend}
            </span>
          </div>
          <button
            type="button"
            disabled={refreshing}
            onClick={loadNetwork}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
            {t("refresh")}
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {data.interfaces.map((iface) => {
            const isPrimaryWan = activeWanDev === iface.name;
            const isSessionPort = data.client_interface === iface.name;
            const roleLabel =
              iface.ip_mode === "router"
                ? t("netRouterModeBadge")
                : iface.ip_mode === "ap"
                ? t("netApModeBadge")
                : iface.role === "wifi" && iface.state === "UP"
                ? t("netWifiClientBadge")
                : iface.role === "cellular"
                ? `4G (${data.usb_mode})`
                : iface.ip_mode.toUpperCase();

            return (
              <div
                key={iface.name}
                className={`rounded-xl border p-3 transition ${
                  isPrimaryWan
                    ? "border-emerald-300 bg-emerald-50/50"
                    : "border-slate-200 bg-slate-50/50"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    {renderIfaceIcon(iface.role)}
                    <span className="font-mono font-bold text-xs text-slate-900 truncate">
                      {iface.name}
                    </span>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold ${
                      iface.state === "UP"
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-slate-200 text-slate-600"
                    }`}
                  >
                    {iface.state}
                  </span>
                </div>

                <div className="mt-1.5 font-mono text-xs font-semibold text-slate-800 truncate">
                  {iface.ipv4 ? `${iface.ipv4}/${iface.prefix_length}` : "--"}
                </div>

                <div className="mt-1.5 flex flex-wrap items-center gap-1">
                  <span className="px-1.5 py-0.5 rounded bg-white border border-slate-200 text-[10px] font-semibold text-slate-600">
                    {roleLabel}
                  </span>
                  {isPrimaryWan && (
                    <span className="px-1.5 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-semibold">
                      WAN #1
                    </span>
                  )}
                  {isSessionPort && (
                    <span
                      className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-semibold"
                      title={t("netCurrentSessionBadge")}
                    >
                      <ShieldCheck className="w-2.5 h-2.5" />
                      UI
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* 4 Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`relative inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs sm:text-sm font-semibold transition cursor-pointer ${
                active
                  ? "bg-slate-900 text-white shadow-xs"
                  : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
              }`}
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span>{tab.label}</span>
              {tab.alertDot && (
                <span className="w-2 h-2 rounded-full bg-amber-500 animate-pulse" />
              )}
            </button>
          );
        })}
      </div>

      {/* Active Tab Content */}
      {activeTab === "wan" && (
        <WanRoutingTab
          data={data}
          wifiAvailable={wifiAvailable}
          onReload={loadNetwork}
          notify={notify}
        />
      )}
      {activeTab === "ethernet" && (
        <EthernetRouterTab
          data={data}
          wifiAvailable={wifiAvailable}
          onReload={loadNetwork}
          notify={notify}
          guardLockout={guardLockout}
        />
      )}
      {activeTab === "wifi" && (
        <WifiApTab
          data={data}
          wifiAvailable={wifiAvailable}
          onReload={loadNetwork}
          notify={notify}
          guardLockout={guardLockout}
        />
      )}
      {activeTab === "cellular" && (
        <CellularUsbTab data={data} onReload={loadNetwork} notify={notify} />
      )}

      {/* Lockout Safety Modal */}
      <LockoutConfirmModal
        open={lockoutState.open}
        iface={lockoutState.iface}
        clientIp={data.client_ip}
        onCancel={() => setLockoutState({ open: false, iface: "", pendingAction: null })}
        onConfirm={() => {
          const fn = lockoutState.pendingAction;
          setLockoutState({ open: false, iface: "", pendingAction: null });
          if (fn) void fn();
        }}
      />
    </div>
  );
};
