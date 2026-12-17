import React, { useEffect, useState } from "react";
import {
  Network,
  Usb,
  Save,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  Table2,
  ChevronDown,
  ChevronUp,
} from "lucide-react";
import { api, type NetworkConfig, type NetworkStateResponse } from "../../api/client";
import { useI18n } from "../../i18n";

type UsbModeId = "ECM" | "QMI" | "MBIM" | "RNDIS";

interface CellularUsbTabProps {
  data: NetworkStateResponse;
  onReload: () => Promise<void>;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}

const USB_AT_CODE: Record<UsbModeId, number> = {
  QMI: 0,
  ECM: 1,
  MBIM: 2,
  RNDIS: 3,
};

export const CellularUsbTab: React.FC<CellularUsbTabProps> = ({ data, onReload, notify }) => {
  const { t } = useI18n();
  const [config, setConfig] = useState<NetworkConfig>(data.config);
  const [usbMode, setUsbMode] = useState<UsbModeId>(
    (["ECM", "QMI", "MBIM", "RNDIS"].includes(data.usb_mode)
      ? (data.usb_mode as UsbModeId)
      : "ECM")
  );
  const [rebootAfterUsb, setRebootAfterUsb] = useState(true);
  const [showCompare, setShowCompare] = useState(false);
  const [savingNet, setSavingNet] = useState(false);
  const [savingUsb, setSavingUsb] = useState(false);

  useEffect(() => {
    setConfig(data.config);
    if (["ECM", "QMI", "MBIM", "RNDIS"].includes(data.usb_mode)) {
      setUsbMode(data.usb_mode as UsbModeId);
    }
  }, [data.config, data.usb_mode]);

  const handleSaveCellularIp = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingNet(true);
    try {
      const res = await api.updateNetworkConfig(config);
      notify(res.ok ? "success" : "error", res.message);
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to update cellular config");
    } finally {
      setSavingNet(false);
    }
  };

  const handleUsbMode = async () => {
    setSavingUsb(true);
    try {
      const res = await api.setUsbMode(usbMode, rebootAfterUsb);
      notify(res.ok ? "success" : "error", res.message);
      await onReload();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to switch USB mode");
    } finally {
      setSavingUsb(false);
    }
  };

  const usbDetails: Record<
    UsbModeId,
    {
      badge: string;
      badgeCls: string;
      summary: string;
      iface: string;
      ipArch: string;
      pros: string;
      cons: string;
      useCases: string;
      natShort: string;
      ifaceShort: string;
    }
  > = {
    ECM: {
      badge: t("usbEcmBadge"),
      badgeCls: "bg-emerald-100 text-emerald-800",
      summary: t("usbEcmSummary"),
      iface: t("usbEcmIface"),
      ipArch: t("usbEcmIpArch"),
      pros: t("usbEcmPros"),
      cons: t("usbEcmCons"),
      useCases: t("usbEcmUseCases"),
      natShort: "Double NAT (Modem DHCP)",
      ifaceShort: "usb0 (cdc_ether)",
    },
    QMI: {
      badge: t("usbQmiBadge"),
      badgeCls: "bg-sky-100 text-sky-800",
      summary: t("usbQmiSummary"),
      iface: t("usbQmiIface"),
      ipArch: t("usbQmiIpArch"),
      pros: t("usbQmiPros"),
      cons: t("usbQmiCons"),
      useCases: t("usbQmiUseCases"),
      natShort: "Direct Carrier IP (No NAT)",
      ifaceShort: "wwan0 (qmi_wwan)",
    },
    MBIM: {
      badge: t("usbMbimBadge"),
      badgeCls: "bg-indigo-100 text-indigo-800",
      summary: t("usbMbimSummary"),
      iface: t("usbMbimIface"),
      ipArch: t("usbMbimIpArch"),
      pros: t("usbMbimPros"),
      cons: t("usbMbimCons"),
      useCases: t("usbMbimUseCases"),
      natShort: "Direct Carrier IP (No NAT)",
      ifaceShort: "wwan0 (cdc_mbim)",
    },
    RNDIS: {
      badge: t("usbRndisBadge"),
      badgeCls: "bg-slate-200 text-slate-700",
      summary: t("usbRndisSummary"),
      iface: t("usbRndisIface"),
      ipArch: t("usbRndisIpArch"),
      pros: t("usbRndisPros"),
      cons: t("usbRndisCons"),
      useCases: t("usbRndisUseCases"),
      natShort: "Double NAT (Legacy)",
      ifaceShort: "usb0 (rndis_host)",
    },
  };

  const activeInfo = usbDetails[usbMode];

  return (
    <div className="space-y-6">
      {/* Detailed Quectel USB Network Mode Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Usb className="w-5 h-5 text-emerald-600" />
              <h2 className="font-semibold text-slate-900">{t("usbModeTitle")}</h2>
            </div>
            <p className="text-xs text-slate-500 mt-1">{t("usbGuideSelectHint")}</p>
          </div>
          <div className="inline-flex items-center gap-2 text-xs bg-slate-50 px-3 py-1.5 rounded-xl border border-slate-200 self-start">
            <span className="text-slate-500">Active Modem Mode:</span>
            <span className="font-mono font-bold text-emerald-700">{data.usb_mode}</span>
          </div>
        </div>

        {/* 4 Interactive Mode Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {(["ECM", "QMI", "MBIM", "RNDIS"] as const).map((m) => {
            const meta = usbDetails[m];
            const selected = usbMode === m;
            const isLive = data.usb_mode === m;
            return (
              <button
                key={m}
                type="button"
                onClick={() => setUsbMode(m)}
                className={`text-left p-3.5 rounded-xl border transition cursor-pointer flex flex-col justify-between gap-2 ${
                  selected
                    ? "border-emerald-600 bg-emerald-50/70 ring-1 ring-emerald-600"
                    : "border-slate-200 bg-white hover:bg-slate-50"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-mono font-bold text-sm text-slate-900">
                      {m} {m === "ECM" ? "★" : ""}
                    </span>
                    {isLive && (
                      <span className="px-1.5 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-semibold">
                        {t("active")}
                      </span>
                    )}
                  </div>
                  <span
                    className={`inline-block mt-1 px-2 py-0.5 rounded-md text-[10px] font-semibold ${meta.badgeCls}`}
                  >
                    {meta.badge}
                  </span>
                  <p className="text-[11px] text-slate-600 mt-2 leading-relaxed">{meta.summary}</p>
                </div>
                <div className="text-[10px] font-mono text-slate-400 pt-1 border-t border-slate-100">
                  {meta.ifaceShort}
                </div>
              </button>
            );
          })}
        </div>

        {/* Expanded Technical Inspector & Real-World Use Cases for Selected Mode */}
        <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-4 sm:p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-200/80">
            <div className="flex items-center gap-2">
              <span className="px-2.5 py-1 rounded-lg bg-slate-900 text-white font-mono text-xs font-bold">
                {usbMode}
              </span>
              <span className={`px-2.5 py-0.5 rounded-full text-xs font-semibold ${activeInfo.badgeCls}`}>
                {activeInfo.badge}
              </span>
            </div>
            <span className="text-xs font-mono text-slate-600 bg-white px-2.5 py-1 rounded-lg border border-slate-200">
              {t("usbFieldCmd")}: <strong>AT+QCFG=&quot;usbnet&quot;,{USB_AT_CODE[usbMode]}</strong>
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            <div className="bg-white rounded-xl border border-slate-200 p-3.5 space-y-2.5">
              <div>
                <p className="font-semibold text-slate-500 text-[11px] uppercase">
                  {t("usbFieldIface")}
                </p>
                <p className="font-mono font-semibold text-slate-900 mt-0.5">{activeInfo.iface}</p>
              </div>
              <div>
                <p className="font-semibold text-slate-500 text-[11px] uppercase">
                  {t("usbFieldIpArch")}
                </p>
                <p className="text-slate-700 mt-0.5 leading-relaxed">{activeInfo.ipArch}</p>
              </div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-3.5 space-y-2.5">
              <div className="flex items-start gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-semibold text-emerald-800">{t("usbFieldPros")}</p>
                  <p className="text-slate-700 mt-0.5 leading-relaxed">{activeInfo.pros}</p>
                </div>
              </div>
              <div className="flex items-start gap-2">
                <AlertCircle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-semibold text-amber-800">{t("usbFieldCons")}</p>
                  <p className="text-slate-700 mt-0.5 leading-relaxed">{activeInfo.cons}</p>
                </div>
              </div>
            </div>
          </div>

          {/* Industrial Use-Case Examples */}
          <div className="bg-emerald-50/70 border border-emerald-200 rounded-xl p-4">
            <div className="flex items-center gap-1.5 text-xs font-bold text-emerald-900 mb-1.5">
              <Sparkles className="w-4 h-4 text-emerald-600" />
              {t("usbFieldUseCases")} ({usbMode})
            </div>
            <p className="text-xs text-emerald-950 whitespace-pre-line leading-relaxed">
              {activeInfo.useCases}
            </p>
          </div>

          {/* Apply USB Mode Action Row */}
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pt-1">
            <div className="flex flex-wrap items-center gap-4">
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
                onClick={() => setShowCompare((v) => !v)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-sky-700 hover:underline cursor-pointer"
              >
                <Table2 className="w-3.5 h-3.5" />
                {t("usbCompareToggle")}
                {showCompare ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
              </button>
            </div>

            <button
              type="button"
              disabled={savingUsb}
              onClick={handleUsbMode}
              className="px-5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer shrink-0"
            >
              {savingUsb ? t("applying") : `${t("applyUsbMode")} → ${usbMode}`}
            </button>
          </div>

          {/* Expandable 4-Mode Comparison Matrix */}
          {showCompare && (
            <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
              <table className="w-full text-xs">
                <thead className="bg-slate-100 text-slate-600 border-b border-slate-200">
                  <tr className="text-left">
                    <th className="py-2.5 px-3">Mode</th>
                    <th className="py-2.5 px-3">AT Code</th>
                    <th className="py-2.5 px-3">Linux Interface</th>
                    <th className="py-2.5 px-3">IP / NAT</th>
                    <th className="py-2.5 px-3">Best For</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(["ECM", "QMI", "MBIM", "RNDIS"] as const).map((m) => (
                    <tr key={m} className={m === usbMode ? "bg-emerald-50/50" : ""}>
                      <td className="py-2.5 px-3 font-mono font-bold text-slate-900">{m}</td>
                      <td className="py-2.5 px-3 font-mono text-slate-600">{USB_AT_CODE[m]}</td>
                      <td className="py-2.5 px-3 font-mono text-slate-700">{usbDetails[m].ifaceShort}</td>
                      <td className="py-2.5 px-3 text-slate-700">{usbDetails[m].natShort}</td>
                      <td className="py-2.5 px-3 text-slate-700">{usbDetails[m].badge}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* Linux Cellular Interface IPv4 & DNS Form */}
      <form
        onSubmit={handleSaveCellularIp}
        className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5"
      >
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Network className="w-5 h-5 text-emerald-600" />
            <h2 className="font-semibold text-slate-900">{t("linuxIpTitle")}</h2>
          </div>
          <span className="text-xs font-mono px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-600">
            Backend: {data.backend}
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
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("ipModeLabel")}
            </label>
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
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("dnsPrimary")}
            </label>
            <input
              type="text"
              value={config.dns_primary}
              onChange={(e) => setConfig({ ...config, dns_primary: e.target.value })}
              placeholder="8.8.8.8"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("dnsSecondary")}
            </label>
            <input
              type="text"
              value={config.dns_secondary}
              onChange={(e) => setConfig({ ...config, dns_secondary: e.target.value })}
              placeholder="1.1.1.1"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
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
    </div>
  );
};
