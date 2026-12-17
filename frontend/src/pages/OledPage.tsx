import React, { useCallback, useEffect, useState } from "react";
import {
  Monitor,
  Power,
  ChevronLeft,
  ChevronRight,
  Sun,
  Moon,
  Grid,
  Hand,
  ArrowUp,
  ArrowDown,
  Eye,
  Send,
  Trash2,
  Upload,
  RefreshCw,
  Search,
  Copy,
  KeyRound,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Image as ImageIcon,
  Sliders,
  Webhook,
  RotateCcw,
  BellRing,
  VolumeX,
} from "lucide-react";
import {
  api,
  type BuzzerPatternName,
  type OledConfig,
  type OledHardwareConfig,
  type OledI2cBusScan,
  type OledPageId,
  type OledStatus,
  type UserInfo,
} from "../api/client";
import { OledPreviewCanvas } from "../components/OledPreviewCanvas";
import { AlarmsBuzzerTab } from "../components/oled/AlarmsBuzzerTab";
import { useI18n } from "../i18n";

type OledTab = "display" | "alarms" | "logo" | "hardware" | "push_api";

export const OledPage: React.FC<{
  user: UserInfo;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ user, notify }) => {
  const { t } = useI18n();
  const isAdmin = user.role === "admin";

  const [status, setStatus] = useState<OledStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<OledTab>("display");
  const [busy, setBusy] = useState(false);

  // Local editable drafts synced once on load (or after save)
  const [draftConfig, setDraftConfig] = useState<OledConfig | null>(null);
  const [draftHw, setDraftHw] = useState<OledHardwareConfig | null>(null);
  const [draftInitialized, setDraftInitialized] = useState(false);

  // Quick Push Override form
  const [pushTitle, setPushTitle] = useState("PLANT ALERT");
  const [pushMessage, setPushMessage] = useState("Line A Ready\nTemp: 42.5 C");
  const [pushPriority, setPushPriority] = useState<"normal" | "alert">("normal");
  const [pushBuzzer, setPushBuzzer] = useState<BuzzerPatternName>("none");
  const [pushTtl, setPushTtl] = useState(15);

  // Logo upload draft
  const [logoFileB64, setLogoFileB64] = useState<string>("");
  const [logoThreshold, setLogoThreshold] = useState<number>(128);
  const [logoDither, setLogoDither] = useState<boolean>(false);
  const [logoInvert, setLogoInvert] = useState<boolean>(false);

  // I2C Scan results
  const [scanResult, setScanResult] = useState<OledI2cBusScan[] | null>(null);
  const [scanning, setScanning] = useState(false);

  const loadStatus = useCallback(
    async (syncDraft = false) => {
      try {
        const data = await api.getOledStatus();
        setStatus(data);
        if (!draftInitialized || syncDraft) {
          setDraftConfig(structuredClone(data.config));
          setDraftHw(structuredClone(data.config.hardware));
          setLogoThreshold(data.config.logo.threshold);
          setLogoDither(data.config.logo.dither);
          setLogoInvert(data.config.logo.invert);
          setDraftInitialized(true);
        }
      } catch (e) {
        notify("error", e instanceof Error ? e.message : "Failed to load OLED status");
      } finally {
        setLoading(false);
      }
    },
    [draftInitialized, notify]
  );

  useEffect(() => {
    loadStatus(false);
    const timer = setInterval(() => loadStatus(false), 2000);
    return () => clearInterval(timer);
  }, [loadStatus]);

  const pageLabel = (id: OledPageId): string => {
    switch (id) {
      case "system":
        return t("oledPageSystem");
      case "network":
        return t("oledPageNetwork");
      case "cellular":
        return t("oledPageCellular");
      case "remote":
        return t("oledPageRemote");
      case "custom_text":
        return t("oledPageCustomText");
      case "wifi_ap":
        return t("oledPageWifiAp");
      case "qr_code":
        return t("oledPageQrCode");
      case "logo":
        return t("oledPageLogo");
    }
  };

  const stateBadge = (st: OledStatus["state"]) => {
    switch (st) {
      case "ACTIVE":
        return { cls: "bg-emerald-50 text-emerald-700 border-emerald-200", dot: "bg-emerald-500", label: t("oledStateActive") };
      case "DIMMED":
        return { cls: "bg-amber-50 text-amber-800 border-amber-200", dot: "bg-amber-500", label: t("oledStateDimmed") };
      case "SLEEPING":
        return { cls: "bg-slate-100 text-slate-700 border-slate-200", dot: "bg-slate-400", label: t("oledStateSleeping") };
      case "RELEASED":
        return { cls: "bg-indigo-50 text-indigo-700 border-indigo-200", dot: "bg-indigo-500", label: t("oledStateReleased") };
      default:
        return { cls: "bg-rose-50 text-rose-700 border-rose-200", dot: "bg-rose-500", label: t("oledStateOff") };
    }
  };

  const runControl = async (
    action:
      | "power_on"
      | "power_off"
      | "wake"
      | "sleep"
      | "next_page"
      | "prev_page"
      | "goto_page"
      | "test_pattern"
      | "simulate_button",
    extra?: { page_id?: OledPageId; press_type?: "short" | "long" | "shutdown_hold" }
  ) => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.controlOled({ action, ...extra });
      if (!res.ok) {
        notify("warn", res.message);
      }
      await loadStatus(false);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "OLED control failed");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveConfig = async () => {
    if (!draftConfig || !isAdmin) return;
    setBusy(true);
    try {
      const { api_key: _ignored, ...pushApiPatch } = draftConfig.push_api;
      const res = await api.updateOledConfig({
        enabled: draftConfig.enabled,
        power_on: draftConfig.power_on,
        display: draftConfig.display,
        custom_text: draftConfig.custom_text,
        qr_code: draftConfig.qr_code,
        button: draftConfig.button,
        buzzer: draftConfig.buzzer,
        push_api: pushApiPatch,
        auto_takeover: draftConfig.nodered_takeover.auto_takeover,
      });
      notify("success", res.message);
      await loadStatus(true);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to save OLED configuration");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveHardware = async () => {
    if (!draftHw || !isAdmin) return;
    setBusy(true);
    try {
      const res = await api.updateOledHardware(draftHw);
      notify("success", res.message);
      await loadStatus(true);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to update OLED hardware");
    } finally {
      setBusy(false);
    }
  };

  const handleScanI2c = async () => {
    if (!isAdmin) return;
    setScanning(true);
    try {
      const res = await api.scanOledI2c();
      setScanResult(res.buses);
      notify("success", `Scanned ${res.buses.length} I2C bus(es)`);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "I2C scan failed");
    } finally {
      setScanning(false);
    }
  };

  const handleSendPush = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.pushOledMessage({
        title: pushTitle,
        message: pushMessage,
        priority: pushPriority,
        ttl_seconds: pushTtl,
        wake_screen: true,
        buzzer_pattern: pushBuzzer,
      });
      notify(res.ok ? "success" : "warn", res.message);
      await loadStatus(false);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to push message");
    } finally {
      setBusy(false);
    }
  };

  const handleClearPush = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      await api.clearOledPush();
      notify("success", "Cleared OLED override");
      await loadStatus(false);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to clear override");
    } finally {
      setBusy(false);
    }
  };

  const handleAckAllAlarms = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.ackOledAlarms(null);
      notify("success", res.message);
      await loadStatus(false);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to acknowledge alarms");
    } finally {
      setBusy(false);
    }
  };

  const handleLogoFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 3 * 1024 * 1024) {
      notify("error", "Image must be smaller than 3 MB");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setLogoFileB64(reader.result);
      }
    };
    reader.readAsDataURL(file);
  };

  const handleUploadLogo = async () => {
    if (!isAdmin) return;
    const sourceB64 = logoFileB64 || (status?.config.logo.image_b64 ? `data:image/png;base64,${status.config.logo.image_b64}` : "");
    if (!sourceB64) {
      notify("warn", "Please choose an image file first");
      return;
    }
    setBusy(true);
    try {
      await api.uploadOledLogo({
        image_b64: sourceB64,
        threshold: logoThreshold,
        dither: logoDither,
        invert: logoInvert,
      });
      setLogoFileB64("");
      notify("success", "Logo saved to OLED");
      await loadStatus(true);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to upload logo");
    } finally {
      setBusy(false);
    }
  };

  const handleResetLogo = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      await api.deleteOledLogo();
      setLogoFileB64("");
      notify("success", "Reset to default IRIV logo");
      await loadStatus(true);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to reset logo");
    } finally {
      setBusy(false);
    }
  };

  const handleTakeover = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.takeoverNodeRedOled();
      notify(res.ok ? "success" : "error", res.message);
      await loadStatus(true);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Takeover failed");
    } finally {
      setBusy(false);
    }
  };

  const handleRestore = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.restoreNodeRedOled();
      notify(res.ok ? "success" : "error", res.message);
      await loadStatus(true);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Restore failed");
    } finally {
      setBusy(false);
    }
  };

  const handleRegenKey = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      await api.regenerateOledApiKey();
      notify("success", "Regenerated Push API Key");
      await loadStatus(true);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to regenerate key");
    } finally {
      setBusy(false);
    }
  };

  const copyText = async (txt: string, label: string) => {
    try {
      await navigator.clipboard.writeText(txt);
      notify("success", `Copied ${label}`);
    } catch {
      notify("warn", "Clipboard not available");
    }
  };

  const movePage = (idx: number, dir: -1 | 1) => {
    if (!draftConfig) return;
    const pages = [...draftConfig.display.pages];
    const target = idx + dir;
    if (target < 0 || target >= pages.length) return;
    [pages[idx], pages[target]] = [pages[target], pages[idx]];
    setDraftConfig({
      ...draftConfig,
      display: { ...draftConfig.display, pages },
    });
  };

  const togglePage = (idx: number) => {
    if (!draftConfig) return;
    const pages = draftConfig.display.pages.map((p, i) =>
      i === idx ? { ...p, enabled: !p.enabled } : p
    );
    setDraftConfig({
      ...draftConfig,
      display: { ...draftConfig.display, pages },
    });
  };

  if (loading && !status) {
    return <div className="text-sm text-slate-500 py-12 text-center">{t("loading")}</div>;
  }
  if (!status || !draftConfig || !draftHw) return null;

  const badge = stateBadge(status.state);
  const wifiAvailable = status.wifi_available !== false;
  const apiKey = status.config.push_api.api_key || "<YOUR_API_KEY>";
  const originUrl = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8080";
  const curlExample = `curl -X POST ${originUrl}/api/oled/push \\\n  -H "Content-Type: application/json" \\\n  -H "X-API-Key: ${apiKey}" \\\n  -d '{"title":"PLC ALERT","message":"Tank Level High\\nValue: 92%","priority":"alert","buzzer_pattern":"alarm","ttl_seconds":20}'`;

  const alarmCurlExample = `# Trigger latched Alarm (OLED + repeating Buzzer until GPIO 4 Button or /alarms/ack)\ncurl -X POST ${originUrl}/api/oled/alarms/trigger \\\n  -H "Content-Type: application/json" \\\n  -H "X-API-Key: ${apiKey}" \\\n  -d '{"title":"PUMP FAULT","message":"Overload Trip\\nPress BTN to Ack","severity":"critical","buzzer_pattern":"alarm","buzzer_repeat_interval":10,"ttl_seconds":0}'\n\n# Beep buzzer only\ncurl -X POST ${originUrl}/api/oled/buzzer/beep \\\n  -H "Content-Type: application/json" \\\n  -H "X-API-Key: ${apiKey}" \\\n  -d '{"pattern":"double"}'`;

  const nodeRedFlowExample = JSON.stringify(
    [
      {
        id: "iriv-oled-inject",
        type: "inject",
        name: "Test OLED Alert",
        props: [{ p: "payload" }],
        payload: JSON.stringify({
          title: "PLC ALARM",
          message: "Pump 1 Overload\nCheck Panel A",
          severity: "critical",
          buzzer_pattern: "alarm",
          buzzer_repeat_interval: 10,
          ttl_seconds: 0,
        }),
        payloadType: "json",
        wires: [["iriv-oled-fn"]],
      },
      {
        id: "iriv-oled-fn",
        type: "function",
        name: "Add OLED API Key",
        func: `msg.headers = {\n    "Content-Type": "application/json",\n    "X-API-Key": "${apiKey}"\n};\nreturn msg;`,
        outputs: 1,
        wires: [["iriv-oled-http"]],
      },
      {
        id: "iriv-oled-http",
        type: "http request",
        name: "Trigger IRIV Alarm (OLED+Buzzer)",
        method: "POST",
        ret: "obj",
        url: "http://127.0.0.1:8080/api/oled/alarms/trigger",
        wires: [[]],
      },
    ],
    null,
    2
  );

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="w-11 h-11 rounded-2xl bg-slate-900 text-sky-400 flex items-center justify-center shrink-0">
            <Monitor className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-xl font-bold text-slate-900">{t("oledTitle")}</h2>
            <p className="text-xs text-slate-500 mt-0.5">{t("oledSubtitle")}</p>
          </div>
        </div>
        <span className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold border self-start ${badge.cls}`}>
          <span className={`w-2 h-2 rounded-full ${badge.dot}`} />
          {badge.label}
        </span>
      </div>

      {!isAdmin && (
        <div className="px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
          <span>{t("oledAdminOnlyHint")}</span>
        </div>
      )}

      {/* Active Alarms Banner */}
      {status.active_alarms && status.active_alarms.length > 0 && (
        <div className="bg-rose-50 border-2 border-rose-400 rounded-2xl p-4 flex flex-col md:flex-row md:items-center md:justify-between gap-4 shadow-xs">
          <div className="flex items-start gap-3">
            <BellRing className="w-5 h-5 text-rose-600 shrink-0 mt-0.5 animate-bounce" />
            <div className="space-y-1">
              <h3 className="font-bold text-sm text-rose-950">
                {t("oledAlarmBannerTitle")} ({status.active_alarms.length})
              </h3>
              <div className="space-y-0.5 text-xs text-rose-900 font-mono">
                {status.active_alarms.map((a) => (
                  <div key={a.id}>
                    <strong>[{a.severity.toUpperCase()}] {a.title}:</strong> {a.lines.join(" · ")}{" "}
                    <span className="text-rose-600">
                      ({a.remaining_seconds === null ? "LATCHED" : `${a.remaining_seconds}s`})
                    </span>
                  </div>
                ))}
              </div>
              <p className="text-[11px] text-rose-700">
                Press the physical <strong>User Button (GPIO {status.config.button.gpio_pin})</strong> on the IRIV board or click Acknowledge to silence &amp; clear.
              </p>
            </div>
          </div>
          {isAdmin && (
            <button
              onClick={handleAckAllAlarms}
              disabled={busy}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 disabled:opacity-50 text-white text-xs font-bold shrink-0 cursor-pointer"
            >
              <VolumeX className="w-4 h-4" />
              {t("oledAlarmAckAllBtn")}
            </button>
          )}
        </div>
      )}

      {/* Node-RED Conflict / Released Banner */}
      {(status.nodered.released_to_nodered || status.nodered.active_conflict) && (
        <div className="bg-amber-50 border border-amber-300 rounded-2xl p-4 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
            <div>
              <h3 className="font-bold text-sm text-amber-950">
                {status.nodered.released_to_nodered
                  ? t("oledNodeRedBannerReleasedTitle")
                  : t("oledNodeRedBannerConflictTitle")}
              </h3>
              <p className="text-xs text-amber-800 mt-0.5">
                {status.nodered.released_to_nodered
                  ? t("oledNodeRedBannerReleasedDesc")
                  : t("oledNodeRedBannerConflictDesc")}
              </p>
            </div>
          </div>
          {isAdmin && (
            <button
              onClick={handleTakeover}
              disabled={busy}
              className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white text-xs font-semibold shrink-0 cursor-pointer"
            >
              {t("oledTakeoverBtn")}
            </button>
          )}
        </div>
      )}

      {/* Live Preview & Quick Controls Hero */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-center">
          {/* Canvas Column */}
          <div className="lg:col-span-6 flex flex-col items-center">
            <div className="w-full flex items-center justify-between mb-3">
              <span className="text-xs font-bold text-slate-700 uppercase tracking-wider">
                {t("oledLivePreview")}
              </span>
              <div className="flex items-center gap-1 text-[11px]">
                {(["yellow_blue", "cyan", "white"] as const).map((th) => (
                  <button
                    key={th}
                    onClick={() =>
                      setDraftConfig({
                        ...draftConfig,
                        display: { ...draftConfig.display, preview_theme: th },
                      })
                    }
                    className={`px-2 py-0.5 rounded-md border font-medium cursor-pointer ${
                      draftConfig.display.preview_theme === th
                        ? "bg-slate-900 text-white border-slate-900"
                        : "bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100"
                    }`}
                  >
                    {th === "yellow_blue" ? "Y/B" : th === "cyan" ? "Cyan" : "White"}
                  </button>
                ))}
              </div>
            </div>

            <OledPreviewCanvas
              previewDataUrl={status.preview_data_url}
              width={status.config.hardware.width}
              height={status.config.hardware.height}
              theme={draftConfig.display.preview_theme}
              state={status.state}
              invert={status.config.display.invert}
              contrast={status.config.display.contrast}
              scale={3}
            />
          </div>

          {/* Telemetry & Controls Column */}
          <div className="lg:col-span-6 space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
              <div className="bg-slate-50 rounded-xl p-2.5 border border-slate-100">
                <span className="text-slate-500">Current Page</span>
                <p className="font-mono font-bold text-slate-900 mt-0.5 uppercase">{status.current_page}</p>
              </div>
              <div className="bg-slate-50 rounded-xl p-2.5 border border-slate-100">
                <span className="text-slate-500">I2C Target</span>
                <p className="font-mono font-bold text-slate-900 mt-0.5">
                  i2c-{status.config.hardware.i2c_bus} {status.config.hardware.i2c_address}
                </p>
              </div>
              <div className="bg-slate-50 rounded-xl p-2.5 border border-slate-100">
                <span className="text-slate-500">Driver</span>
                <p className="font-mono font-bold text-slate-900 mt-0.5">
                  {status.driver_name.toUpperCase()} {status.driver_ready ? "OK" : "ERR"}
                </p>
              </div>
              <div className="bg-slate-50 rounded-xl p-2.5 border border-slate-100">
                <span className="text-slate-500">Frames</span>
                <p className="font-mono font-bold text-emerald-700 mt-0.5">{status.frames_pushed}</p>
              </div>
            </div>

            {status.last_error && (
              <div className="px-3 py-2 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-mono">
                {status.last_error}
              </div>
            )}

            {status.active_override && (
              <div className="px-3.5 py-2.5 rounded-xl bg-sky-50 border border-sky-200 flex items-center justify-between gap-2 text-xs">
                <div>
                  <span className="font-bold text-sky-900">
                    Override Active ({status.active_override.priority.toUpperCase()}): {status.active_override.title}
                  </span>
                  <span className="ml-2 font-mono text-sky-700">
                    ({status.active_override.remaining_seconds}s left)
                  </span>
                </div>
                {isAdmin && (
                  <button
                    onClick={handleClearPush}
                    className="px-2.5 py-1 rounded-lg bg-sky-600 text-white font-semibold hover:bg-sky-700 cursor-pointer"
                  >
                    {t("oledPushClearBtn")}
                  </button>
                )}
              </div>
            )}

            {/* Quick Action Buttons */}
            <div className="flex flex-wrap gap-2">
              <button
                onClick={() => runControl("prev_page")}
                disabled={!isAdmin || busy}
                className="inline-flex items-center gap-1 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 disabled:opacity-50 text-slate-800 text-xs font-semibold cursor-pointer"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                {t("oledPrevPage")}
              </button>
              <button
                onClick={() => runControl("next_page")}
                disabled={!isAdmin || busy}
                className="inline-flex items-center gap-1 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 disabled:opacity-50 text-slate-800 text-xs font-semibold cursor-pointer"
              >
                {t("oledNextPage")}
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={() => runControl(status.state === "OFF" ? "power_on" : "power_off")}
                disabled={!isAdmin || busy}
                className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold disabled:opacity-50 cursor-pointer ${
                  status.state === "OFF"
                    ? "bg-emerald-600 hover:bg-emerald-700 text-white"
                    : "bg-rose-600 hover:bg-rose-700 text-white"
                }`}
              >
                <Power className="w-3.5 h-3.5" />
                {status.state === "OFF" ? t("oledPowerOn") : t("oledPowerOff")}
              </button>
              <button
                onClick={() => runControl(status.state === "SLEEPING" || status.state === "DIMMED" ? "wake" : "sleep")}
                disabled={!isAdmin || busy}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 disabled:opacity-50 text-slate-800 text-xs font-semibold cursor-pointer"
              >
                {status.state === "SLEEPING" || status.state === "DIMMED" ? (
                  <>
                    <Sun className="w-3.5 h-3.5 text-amber-600" />
                    {t("oledWake")}
                  </>
                ) : (
                  <>
                    <Moon className="w-3.5 h-3.5 text-indigo-600" />
                    {t("oledSleep")}
                  </>
                )}
              </button>
              <button
                onClick={() => runControl("test_pattern")}
                disabled={!isAdmin || busy}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 disabled:opacity-50 text-slate-800 text-xs font-semibold cursor-pointer"
              >
                <Grid className="w-3.5 h-3.5" />
                {t("oledTestPattern")}
              </button>
            </div>

            {/* Virtual Physical Button Simulators */}
            <div className="pt-2 border-t border-slate-100 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-semibold text-slate-500 flex items-center gap-1">
                  <Hand className="w-3.5 h-3.5" />
                  GPIO {status.config.button.gpio_pin}
                  {status.button_chip ? ` (${status.button_chip})` : ""}:
                </span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                    status.button_running
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                      : status.mode === "mock"
                      ? "bg-slate-100 text-slate-600"
                      : "bg-rose-50 text-rose-700 border border-rose-200"
                  }`}
                >
                  {status.button_running
                    ? "Listening"
                    : status.mode === "mock"
                    ? "Simulated"
                    : status.config.button.enabled
                    ? "Stopped"
                    : "Disabled"}
                </span>
                <button
                  onClick={() => runControl("simulate_button", { press_type: "short" })}
                  disabled={!isAdmin || busy}
                  className="px-2.5 py-1 rounded-lg bg-sky-50 hover:bg-sky-100 border border-sky-200 text-sky-800 text-xs font-semibold cursor-pointer disabled:opacity-50"
                >
                  {t("oledSimShortPress")}
                </button>
                <button
                  onClick={() => runControl("simulate_button", { press_type: "long" })}
                  disabled={!isAdmin || busy}
                  className="px-2.5 py-1 rounded-lg bg-indigo-50 hover:bg-indigo-100 border border-indigo-200 text-indigo-800 text-xs font-semibold cursor-pointer disabled:opacity-50"
                >
                  {t("oledSimLongPress")}
                </button>
                <span className="text-[11px] text-slate-400 font-mono ml-auto">
                  presses: {status.button_press_count}
                </span>
              </div>
              {status.button_last_error && (
                <div className="px-2.5 py-1.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-[11px] font-mono break-all">
                  Button error: {status.button_last_error}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {(
          [
            { id: "display", label: t("oledTabDisplay"), icon: Sliders },
            { id: "alarms", label: t("oledTabAlarms"), icon: BellRing },
            { id: "logo", label: t("oledTabLogo"), icon: ImageIcon },
            { id: "hardware", label: t("oledTabHardware"), icon: Cpu },
            { id: "push_api", label: t("oledTabPushApi"), icon: Webhook },
          ] as const
        ).map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold transition cursor-pointer ${
                active
                  ? "bg-slate-900 text-white shadow-xs"
                  : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-50"
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {tab.label}
              {tab.id === "alarms" && status.active_alarms && status.active_alarms.length > 0 && (
                <span className="px-1.5 py-0.2 rounded-full bg-rose-500 text-white text-[10px] font-bold">
                  {status.active_alarms.length}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* TAB 1: Display & Carousel */}
      {activeTab === "display" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Carousel Pages */}
          <div className="lg:col-span-7 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-bold text-slate-900 text-sm">{t("oledCarouselTitle")}</h3>
                <p className="text-xs text-slate-500 mt-0.5">{t("oledCarouselDesc")}</p>
              </div>
              <div className="flex items-center gap-2 text-xs">
                <label className="text-slate-600 font-medium">{t("oledCycleSeconds")}</label>
                <input
                  type="number"
                  min={2}
                  max={120}
                  disabled={!isAdmin}
                  value={draftConfig.display.cycle_seconds}
                  onChange={(e) =>
                    setDraftConfig({
                      ...draftConfig,
                      display: { ...draftConfig.display, cycle_seconds: Number(e.target.value) || 5 },
                    })
                  }
                  className="w-16 px-2 py-1 rounded-lg border border-slate-300 text-center font-mono"
                />
              </div>
            </div>

            <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden">
              {draftConfig.display.pages.map((p, idx) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between gap-3 px-3.5 py-2.5 bg-white hover:bg-slate-50/70"
                >
                  <label className="flex items-center gap-3 cursor-pointer flex-1 min-w-0">
                    <input
                      type="checkbox"
                      checked={p.enabled}
                      disabled={!isAdmin}
                      onChange={() => togglePage(idx)}
                      className="w-4 h-4 rounded accent-emerald-600"
                    />
                    <span className={`text-xs font-medium truncate ${p.enabled ? "text-slate-900" : "text-slate-400"}`}>
                      {pageLabel(p.id)}
                    </span>
                    {status.current_page === p.id && (
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700">
                        LIVE
                      </span>
                    )}
                  </label>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      onClick={() => runControl("goto_page", { page_id: p.id })}
                      disabled={!isAdmin || busy}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-[11px] font-semibold cursor-pointer disabled:opacity-40"
                    >
                      <Eye className="w-3 h-3" />
                      {t("oledShowNow")}
                    </button>
                    <button
                      onClick={() => movePage(idx, -1)}
                      disabled={!isAdmin || idx === 0}
                      className="p-1 rounded-lg hover:bg-slate-200 text-slate-600 disabled:opacity-30 cursor-pointer"
                    >
                      <ArrowUp className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => movePage(idx, 1)}
                      disabled={!isAdmin || idx === draftConfig.display.pages.length - 1}
                      className="p-1 rounded-lg hover:bg-slate-200 text-slate-600 disabled:opacity-30 cursor-pointer"
                    >
                      <ArrowDown className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Custom Text & QR Code Settings */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
              <div className="bg-slate-50 rounded-xl p-4 border border-slate-200 space-y-2.5">
                <h4 className="font-bold text-xs text-slate-800">{t("oledCustomTextTitle")}</h4>
                <div>
                  <label className="block text-[11px] text-slate-600 mb-1">{t("oledCustomHeaderLabel")}</label>
                  <input
                    type="text"
                    maxLength={32}
                    disabled={!isAdmin}
                    value={draftConfig.custom_text.title}
                    onChange={(e) =>
                      setDraftConfig({
                        ...draftConfig,
                        custom_text: { ...draftConfig.custom_text, title: e.target.value },
                      })
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-mono"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-600 mb-1">{t("oledCustomLinesLabel")}</label>
                  <textarea
                    rows={3}
                    disabled={!isAdmin}
                    value={draftConfig.custom_text.lines.join("\n")}
                    onChange={(e) =>
                      setDraftConfig({
                        ...draftConfig,
                        custom_text: { ...draftConfig.custom_text, lines: e.target.value.split("\n").slice(0, 6) },
                      })
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-mono"
                  />
                </div>
              </div>

              <div className="bg-slate-50 rounded-xl p-4 border border-slate-200 space-y-2.5">
                <h4 className="font-bold text-xs text-slate-800">{t("oledQrTitle")}</h4>
                <div>
                  <label className="block text-[11px] text-slate-600 mb-1">{t("oledQrSource")}</label>
                  <select
                    disabled={!isAdmin}
                    value={draftConfig.qr_code.source}
                    onChange={(e) =>
                      setDraftConfig({
                        ...draftConfig,
                        qr_code: {
                          ...draftConfig.qr_code,
                          source: e.target.value as OledConfig["qr_code"]["source"],
                        },
                      })
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  >
                    <option value="webui">{t("oledQrSourceWebUi")}</option>
                    <option value="wifi_ap" disabled={!wifiAvailable}>
                      {t("oledQrSourceWifiAp")}
                      {!wifiAvailable ? ` ${t("oledNoWifiTag")}` : ""}
                    </option>
                    <option value="remote">{t("oledQrSourceRemote")}</option>
                    <option value="custom">{t("oledQrSourceCustom")}</option>
                  </select>
                </div>
                {draftConfig.qr_code.source === "webui" && (
                  <div className="space-y-1.5">
                    <label className="block text-[11px] text-slate-600">{t("oledQrWebUiInterface")}</label>
                    <select
                      disabled={!isAdmin}
                      value={draftConfig.qr_code.webui_interface || "auto"}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          qr_code: {
                            ...draftConfig.qr_code,
                            webui_interface: e.target.value as OledConfig["qr_code"]["webui_interface"],
                          },
                        })
                      }
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                    >
                      <option value="wlan0" disabled={!wifiAvailable}>
                        {t("oledQrIfWlan0")} ({!wifiAvailable ? "No Wi-Fi" : status.webui_qr_targets?.ips.wlan0 || "No IP"})
                      </option>
                      <option value="eth0">
                        {t("oledQrIfEth0")} ({status.webui_qr_targets?.ips.eth0 || "No IP"})
                      </option>
                      <option value="eth1">
                        {t("oledQrIfEth1")} ({status.webui_qr_targets?.ips.eth1 || "No IP"})
                      </option>
                      <option value="cellular">
                        {t("oledQrIfCellular")} ({status.webui_qr_targets?.ips.cellular || "No IP"})
                      </option>
                      <option value="auto">{t("oledQrIfAuto")}</option>
                    </select>
                    <div className="text-[11px] font-mono text-slate-600 bg-white px-2.5 py-1 rounded-lg border border-slate-200 truncate">
                      <span className="text-slate-400 font-sans mr-1">{t("oledQrResolvedUrl")}:</span>
                      {(() => {
                        const sel = draftConfig.qr_code.webui_interface || "auto";
                        const ips = status.webui_qr_targets?.ips;
                        const port = status.webui_qr_targets?.port ?? 8080;
                        let ip = "";
                        if (ips) {
                          if (sel === "auto") {
                            ip = (wifiAvailable ? ips.wlan0 : "") || ips.eth0 || ips.eth1 || ips.cellular || "";
                          } else if (sel === "wlan0" && !wifiAvailable) {
                            ip = "";
                          } else {
                            ip = ips[sel] || "";
                          }
                        }
                        return ip ? (
                          <strong className="text-emerald-700">http://{ip}:{port}</strong>
                        ) : (
                          <span className="text-amber-700">
                            {sel === "wlan0" && !wifiAvailable ? "No Wi-Fi hardware" : `No IP on ${sel}`}
                          </span>
                        );
                      })()}
                    </div>
                  </div>
                )}
                <div>
                  <label className="block text-[11px] text-slate-600 mb-1">{t("oledQrLabel")}</label>
                  <input
                    type="text"
                    maxLength={32}
                    disabled={!isAdmin}
                    value={draftConfig.qr_code.label}
                    onChange={(e) =>
                      setDraftConfig({
                        ...draftConfig,
                        qr_code: { ...draftConfig.qr_code, label: e.target.value },
                      })
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                {wifiAvailable && (
                  <div className="pt-1 space-y-1.5">
                    <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        disabled={!isAdmin}
                        checked={draftConfig.qr_code.show_wifi_password ?? true}
                        onChange={(e) =>
                          setDraftConfig({
                            ...draftConfig,
                            qr_code: {
                              ...draftConfig.qr_code,
                              show_wifi_password: e.target.checked,
                            },
                          })
                        }
                        className="rounded border-slate-300"
                      />
                      <span>{t("oledQrShowWifiPassword")}</span>
                    </label>
                    {status.live_wifi_ap?.active && (
                      <div className="text-[11px] font-mono bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-1.5 text-slate-700 flex flex-wrap gap-x-3 gap-y-0.5">
                        <span className="font-sans text-slate-500">{t("oledLiveWifiApLabel")}:</span>
                        <span>SSID: <strong>{status.live_wifi_ap.ssid}</strong></span>
                        <span>
                          PW:{" "}
                          <strong>
                            {!status.live_wifi_ap.password_set
                              ? "OPEN"
                              : (draftConfig.qr_code.show_wifi_password ?? true)
                              ? status.live_wifi_ap.password || "••••••••"
                              : "••••••••"}
                          </strong>
                        </span>
                      </div>
                    )}
                  </div>
                )}
                {draftConfig.qr_code.source === "custom" && (
                  <div>
                    <label className="block text-[11px] text-slate-600 mb-1">{t("oledQrCustomContent")}</label>
                    <input
                      type="text"
                      maxLength={256}
                      disabled={!isAdmin}
                      value={draftConfig.qr_code.custom_content}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          qr_code: { ...draftConfig.qr_code, custom_content: e.target.value },
                        })
                      }
                      placeholder="https://example.com"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-mono"
                    />
                  </div>
                )}
              </div>
            </div>

            {isAdmin && (
              <div className="flex justify-end pt-2">
                <button
                  onClick={handleSaveConfig}
                  disabled={busy}
                  className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  {t("oledSaveDisplayBtn")}
                </button>
              </div>
            )}
          </div>

          {/* Quick Override Message */}
          <div className="lg:col-span-5 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4 self-start">
            <div>
              <h3 className="font-bold text-slate-900 text-sm">{t("oledQuickPushTitle")}</h3>
              <p className="text-xs text-slate-500 mt-0.5">{t("oledQuickPushDesc")}</p>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <label className="block font-medium text-slate-700 mb-1">{t("oledPushTitleLabel")}</label>
                <input
                  type="text"
                  maxLength={32}
                  disabled={!isAdmin}
                  value={pushTitle}
                  onChange={(e) => setPushTitle(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">{t("oledPushMsgLabel")}</label>
                <textarea
                  rows={3}
                  maxLength={300}
                  disabled={!isAdmin}
                  value={pushMessage}
                  onChange={(e) => setPushMessage(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono"
                />
              </div>
              <div className="grid grid-cols-3 gap-2.5">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">{t("oledPushPriority")}</label>
                  <select
                    disabled={!isAdmin}
                    value={pushPriority}
                    onChange={(e) => setPushPriority(e.target.value as "normal" | "alert")}
                    className="w-full px-2 py-2 rounded-xl border border-slate-300 bg-white"
                  >
                    <option value="normal">{t("oledPushPriorityNormal")}</option>
                    <option value="alert">{t("oledPushPriorityAlert")}</option>
                  </select>
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">{t("oledBuzzerPatternLabel")}</label>
                  <select
                    disabled={!isAdmin}
                    value={pushBuzzer}
                    onChange={(e) => setPushBuzzer(e.target.value as BuzzerPatternName)}
                    className="w-full px-2 py-2 rounded-xl border border-slate-300 bg-white"
                  >
                    <option value="none">Silent</option>
                    <option value="single">Single</option>
                    <option value="double">Double</option>
                    <option value="warning">Warning</option>
                    <option value="alarm">Alarm</option>
                    <option value="sos">SOS</option>
                  </select>
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">{t("oledPushTtl")}</label>
                  <input
                    type="number"
                    min={1}
                    max={3600}
                    disabled={!isAdmin}
                    value={pushTtl}
                    onChange={(e) => setPushTtl(Number(e.target.value) || 15)}
                    className="w-full px-2.5 py-2 rounded-xl border border-slate-300 font-mono"
                  />
                </div>
              </div>

              <div className="flex flex-wrap gap-2 pt-2">
                <button
                  onClick={handleSendPush}
                  disabled={!isAdmin || busy}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-sky-600 hover:bg-sky-700 disabled:opacity-50 text-white font-semibold cursor-pointer"
                >
                  <Send className="w-3.5 h-3.5" />
                  {t("oledPushSendBtn")}
                </button>
                {status.active_override && (
                  <button
                    onClick={handleClearPush}
                    disabled={!isAdmin || busy}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    {t("oledPushClearBtn")}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB: Alarms & Buzzer */}
      {activeTab === "alarms" && (
        <AlarmsBuzzerTab
          isAdmin={isAdmin}
          buzzerConfig={draftConfig.buzzer}
          onChangeBuzzerConfig={(nextBuzzer) => setDraftConfig({ ...draftConfig, buzzer: nextBuzzer })}
          onSaveBuzzerConfig={handleSaveConfig}
          onStatusRefresh={() => loadStatus(false)}
          notify={notify}
        />
      )}

      {/* TAB 2: Logo & Splash Screen */}
      {activeTab === "logo" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <div className="lg:col-span-7 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
            <div>
              <h3 className="font-bold text-slate-900 text-sm">{t("oledLogoTitle")}</h3>
              <p className="text-xs text-slate-500 mt-0.5">{t("oledLogoDesc")}</p>
            </div>

            <div className="flex flex-wrap items-center gap-4">
              <label className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer">
                <Upload className="w-4 h-4" />
                {t("oledLogoUploadBtn")}
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/bmp"
                  disabled={!isAdmin}
                  onChange={handleLogoFileChange}
                  className="hidden"
                />
              </label>
              {status.config.logo.has_custom_logo && (
                <button
                  onClick={handleResetLogo}
                  disabled={!isAdmin || busy}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-xs font-semibold cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  {t("oledLogoResetBtn")}
                </button>
              )}
              <button
                onClick={() => runControl("goto_page", { page_id: "logo" })}
                disabled={!isAdmin || busy}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold cursor-pointer"
              >
                <Eye className="w-3.5 h-3.5" />
                {t("oledShowNow")}
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2 text-xs">
              <div className="space-y-3">
                <div>
                  <div className="flex justify-between mb-1">
                    <label className="font-medium text-slate-700">{t("oledLogoThreshold")}</label>
                    <span className="font-mono text-slate-500">{logoThreshold}</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={255}
                    disabled={!isAdmin || logoDither}
                    value={logoThreshold}
                    onChange={(e) => setLogoThreshold(Number(e.target.value))}
                    className="w-full accent-emerald-600"
                  />
                </div>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={logoDither}
                    disabled={!isAdmin}
                    onChange={(e) => setLogoDither(e.target.checked)}
                    className="w-4 h-4 accent-emerald-600"
                  />
                  <span className="text-slate-700">{t("oledLogoDither")}</span>
                </label>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={logoInvert}
                    disabled={!isAdmin}
                    onChange={(e) => setLogoInvert(e.target.checked)}
                    className="w-4 h-4 accent-emerald-600"
                  />
                  <span className="text-slate-700">{t("oledLogoInvert")}</span>
                </label>

                {isAdmin && (
                  <button
                    onClick={handleUploadLogo}
                    disabled={busy || (!logoFileB64 && !status.config.logo.has_custom_logo)}
                    className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold cursor-pointer"
                  >
                    {t("oledLogoSaveBtn")}
                  </button>
                )}
              </div>

              <div className="flex flex-col items-center justify-center bg-slate-50 rounded-xl p-4 border border-slate-200">
                <span className="text-[11px] font-semibold text-slate-500 mb-2">
                  {logoFileB64 ? "Selected Source Image" : "Saved 1-Bit Logo"}
                </span>
                {logoFileB64 ? (
                  <img
                    src={logoFileB64}
                    alt="Selected logo"
                    className="max-h-28 max-w-full rounded border border-slate-300 bg-white object-contain"
                  />
                ) : status.config.logo.image_b64 ? (
                  <OledPreviewCanvas
                    previewDataUrl={`data:image/png;base64,${status.config.logo.image_b64}`}
                    width={status.config.hardware.width}
                    height={status.config.hardware.height}
                    theme={draftConfig.display.preview_theme}
                    scale={2}
                    compact
                  />
                ) : (
                  <p className="text-xs text-slate-400">Built-in IRIV Manager Splash</p>
                )}
              </div>
            </div>
          </div>

          <div className="lg:col-span-5 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4 self-start">
            <h3 className="font-bold text-slate-900 text-sm">{t("oledSplashTitle")}</h3>
            <div className="space-y-3 text-xs">
              <label className="flex items-center gap-2.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={draftConfig.display.splash_enabled}
                  disabled={!isAdmin}
                  onChange={(e) =>
                    setDraftConfig({
                      ...draftConfig,
                      display: { ...draftConfig.display, splash_enabled: e.target.checked },
                    })
                  }
                  className="w-4 h-4 accent-emerald-600"
                />
                <span className="font-medium text-slate-800">{t("oledSplashEnabled")}</span>
              </label>
              <div>
                <label className="block font-medium text-slate-700 mb-1">{t("oledSplashSeconds")}</label>
                <input
                  type="number"
                  min={1}
                  max={15}
                  disabled={!isAdmin}
                  value={draftConfig.display.splash_seconds}
                  onChange={(e) =>
                    setDraftConfig({
                      ...draftConfig,
                      display: { ...draftConfig.display, splash_seconds: Number(e.target.value) || 4 },
                    })
                  }
                  className="w-28 px-3 py-1.5 rounded-xl border border-slate-300 font-mono"
                />
              </div>
              {isAdmin && (
                <button
                  onClick={handleSaveConfig}
                  disabled={busy}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold cursor-pointer"
                >
                  {t("oledSaveDisplayBtn")}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: Hardware, Burn-in, GPIO Button & Node-RED */}
      {activeTab === "hardware" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* I2C Hardware Card */}
            <div className="lg:col-span-6 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-bold text-slate-900 text-sm">{t("oledHardwareTitle")}</h3>
                <button
                  onClick={handleScanI2c}
                  disabled={!isAdmin || scanning}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  <Search className="w-3.5 h-3.5" />
                  {scanning ? "Scanning..." : t("oledScanI2cBtn")}
                </button>
              </div>

              <div className="grid grid-cols-2 gap-3 text-xs">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">{t("oledI2cBus")}</label>
                  <input
                    type="number"
                    min={0}
                    max={15}
                    disabled={!isAdmin}
                    value={draftHw.i2c_bus}
                    onChange={(e) => setDraftHw({ ...draftHw, i2c_bus: Number(e.target.value) || 0 })}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">{t("oledI2cAddr")}</label>
                  <input
                    type="text"
                    disabled={!isAdmin}
                    value={draftHw.i2c_address}
                    onChange={(e) => setDraftHw({ ...draftHw, i2c_address: e.target.value })}
                    placeholder="0x3c"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">{t("oledDriverIc")}</label>
                  <select
                    disabled={!isAdmin}
                    value={draftHw.driver}
                    onChange={(e) => setDraftHw({ ...draftHw, driver: e.target.value as "ssd1306" | "sh1106" })}
                    className="w-full px-2.5 py-2 rounded-xl border border-slate-300 bg-white"
                  >
                    <option value="ssd1306">SSD1306 (Cytron IRIV Default)</option>
                    <option value="sh1106">SH1106 (1.3" OLED)</option>
                  </select>
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">{t("oledResolution")}</label>
                  <select
                    disabled={!isAdmin}
                    value={draftHw.height}
                    onChange={(e) => setDraftHw({ ...draftHw, height: Number(e.target.value) as 32 | 64 })}
                    className="w-full px-2.5 py-2 rounded-xl border border-slate-300 bg-white"
                  >
                    <option value={64}>128 × 64</option>
                    <option value={32}>128 × 32</option>
                  </select>
                </div>
                <div className="col-span-2">
                  <label className="block font-medium text-slate-700 mb-1">{t("oledRotation")}</label>
                  <select
                    disabled={!isAdmin}
                    value={draftHw.rotation}
                    onChange={(e) => setDraftHw({ ...draftHw, rotation: Number(e.target.value) as 0 | 180 })}
                    className="w-full px-2.5 py-2 rounded-xl border border-slate-300 bg-white"
                  >
                    <option value={0}>0° (Normal)</option>
                    <option value={180}>180° (Flipped)</option>
                  </select>
                </div>
              </div>

              {scanResult && (
                <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 space-y-2 text-xs">
                  <p className="font-semibold text-slate-700">{t("oledI2cScanHint")}</p>
                  {scanResult.length === 0 ? (
                    <p className="text-slate-500">No /dev/i2c-* buses found.</p>
                  ) : (
                    scanResult.map((b) => (
                      <div key={b.bus} className="space-y-1">
                        <span className="font-mono font-bold text-slate-600">{b.device_path}</span>
                        <div className="flex flex-wrap gap-1.5">
                          {b.devices.length === 0 ? (
                            <span className="text-slate-400">No devices</span>
                          ) : (
                            b.devices.map((d) =>
                              d.is_oled ? (
                                <button
                                  key={`${b.bus}-${d.address}`}
                                  type="button"
                                  onClick={() => setDraftHw({ ...draftHw, i2c_bus: b.bus, i2c_address: d.address })}
                                  className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border font-mono text-[11px] cursor-pointer bg-emerald-50 hover:bg-emerald-100 border-emerald-300 text-emerald-800 font-bold"
                                >
                                  <span>
                                    {d.address} · {d.label}
                                  </span>
                                  {d.in_use_by_kernel && (
                                    <span className="px-1.5 py-0.5 rounded bg-sky-100 text-sky-700 text-[10px] font-sans font-semibold">
                                      Kernel
                                    </span>
                                  )}
                                </button>
                              ) : (
                                <span
                                  key={`${b.bus}-${d.address}`}
                                  className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border font-mono text-[11px] bg-slate-100 border-slate-200 text-slate-600 select-none"
                                >
                                  <span>
                                    {d.address} · {d.label}
                                  </span>
                                  {d.in_use_by_kernel && (
                                    <span className="px-1.5 py-0.5 rounded bg-sky-100 text-sky-700 text-[10px] font-sans font-semibold">
                                      Kernel
                                    </span>
                                  )}
                                </span>
                              )
                            )
                          )}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}

              {isAdmin && (
                <button
                  onClick={handleSaveHardware}
                  disabled={busy}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  {t("oledSaveHwBtn")}
                </button>
              )}
            </div>

            {/* Burn-in & Power Card */}
            <div className="lg:col-span-6 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
              <h3 className="font-bold text-slate-900 text-sm">{t("oledBurnInTitle")}</h3>
              <div className="space-y-3 text-xs">
                <div>
                  <div className="flex justify-between mb-1">
                    <label className="font-medium text-slate-700">{t("oledContrast")}</label>
                    <span className="font-mono text-slate-600">{draftConfig.display.contrast} / 255</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={255}
                    disabled={!isAdmin}
                    value={draftConfig.display.contrast}
                    onChange={(e) =>
                      setDraftConfig({
                        ...draftConfig,
                        display: { ...draftConfig.display, contrast: Number(e.target.value) },
                      })
                    }
                    className="w-full accent-emerald-600"
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">{t("oledDimAfter")}</label>
                    <input
                      type="number"
                      min={0}
                      max={86400}
                      disabled={!isAdmin}
                      value={draftConfig.display.dim_after_seconds}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          display: { ...draftConfig.display, dim_after_seconds: Number(e.target.value) || 0 },
                        })
                      }
                      className="w-full px-3 py-1.5 rounded-xl border border-slate-300 font-mono"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">{t("oledDimContrast")}</label>
                    <input
                      type="number"
                      min={0}
                      max={255}
                      disabled={!isAdmin}
                      value={draftConfig.display.dim_contrast}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          display: { ...draftConfig.display, dim_contrast: Number(e.target.value) || 0 },
                        })
                      }
                      className="w-full px-3 py-1.5 rounded-xl border border-slate-300 font-mono"
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="block font-medium text-slate-700 mb-1">{t("oledSleepAfter")}</label>
                    <input
                      type="number"
                      min={0}
                      max={86400}
                      disabled={!isAdmin}
                      value={draftConfig.display.sleep_after_seconds}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          display: { ...draftConfig.display, sleep_after_seconds: Number(e.target.value) || 0 },
                        })
                      }
                      className="w-full px-3 py-1.5 rounded-xl border border-slate-300 font-mono"
                    />
                  </div>
                </div>

                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={draftConfig.display.pixel_shift}
                    disabled={!isAdmin}
                    onChange={(e) =>
                      setDraftConfig({
                        ...draftConfig,
                        display: { ...draftConfig.display, pixel_shift: e.target.checked },
                      })
                    }
                    className="w-4 h-4 accent-emerald-600"
                  />
                  <span className="text-slate-700">{t("oledPixelShift")}</span>
                </label>

                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={draftConfig.display.invert}
                    disabled={!isAdmin}
                    onChange={(e) =>
                      setDraftConfig({
                        ...draftConfig,
                        display: { ...draftConfig.display, invert: e.target.checked },
                      })
                    }
                    className="w-4 h-4 accent-emerald-600"
                  />
                  <span className="text-slate-700">{t("oledInvertDisplay")}</span>
                </label>
              </div>

              {/* GPIO Button */}
              <div className="pt-4 border-t border-slate-100 space-y-3 text-xs">
                <h4 className="font-bold text-slate-900">{t("oledButtonTitle")}</h4>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={draftConfig.button.enabled}
                    disabled={!isAdmin}
                    onChange={(e) =>
                      setDraftConfig({
                        ...draftConfig,
                        button: { ...draftConfig.button, enabled: e.target.checked },
                      })
                    }
                    className="w-4 h-4 accent-emerald-600"
                  />
                  <span className="text-slate-700 font-medium">{t("oledButtonEnabled")}</span>
                </label>
                <div className="grid grid-cols-3 gap-2.5">
                  <div>
                    <label className="block text-[11px] text-slate-600 mb-1">{t("oledButtonChip")}</label>
                    <input
                      type="text"
                      disabled={!isAdmin}
                      value={draftConfig.button.gpio_chip}
                      placeholder="auto"
                      onChange={(e) =>
                        setDraftConfig({ ...draftConfig, button: { ...draftConfig.button, gpio_chip: e.target.value } })
                      }
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono"
                    />
                    <p className="text-[10px] text-slate-400 mt-0.5">{t("gpioChipHint")}</p>
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-600 mb-1">{t("oledButtonPin")}</label>
                    <input
                      type="number"
                      min={0}
                      max={53}
                      disabled={!isAdmin}
                      value={draftConfig.button.gpio_pin}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          button: { ...draftConfig.button, gpio_pin: Number(e.target.value) || 0 },
                        })
                      }
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-600 mb-1">{t("oledButtonLongMs")}</label>
                    <input
                      type="number"
                      min={400}
                      max={5000}
                      disabled={!isAdmin}
                      value={draftConfig.button.long_press_ms}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          button: { ...draftConfig.button, long_press_ms: Number(e.target.value) || 1500 },
                        })
                      }
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[11px] text-slate-600 mb-1">{t("oledButtonShortAction")}</label>
                    <select
                      disabled={!isAdmin}
                      value={draftConfig.button.short_press_action}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          button: {
                            ...draftConfig.button,
                            short_press_action: e.target.value as "next_page" | "wake_only",
                          },
                        })
                      }
                      className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white"
                    >
                      <option value="next_page">Wake / Next Page</option>
                      <option value="wake_only">Wake Screen Only</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-600 mb-1">{t("oledButtonLongAction")}</label>
                    <select
                      disabled={!isAdmin}
                      value={draftConfig.button.long_press_action}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          button: {
                            ...draftConfig.button,
                            long_press_action: e.target.value as "toggle_power" | "show_qr" | "show_network",
                          },
                        })
                      }
                      className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white"
                    >
                      <option value="toggle_power">Toggle Power ON/OFF</option>
                      <option value="show_qr">Jump to QR Code Page</option>
                      <option value="show_network">Jump to Network IP Page</option>
                    </select>
                  </div>
                </div>

                {/* 3-Tier Hold-to-Shutdown (5s + OLED countdown) */}
                <div className="pt-3 border-t border-slate-100 space-y-2.5">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      disabled={!isAdmin}
                      checked={draftConfig.button.shutdown_hold_enabled ?? true}
                      onChange={(e) =>
                        setDraftConfig({
                          ...draftConfig,
                          button: {
                            ...draftConfig.button,
                            shutdown_hold_enabled: e.target.checked,
                          },
                        })
                      }
                      className="rounded border-slate-300"
                    />
                    <span className="font-semibold text-slate-800">
                      {t("oledButtonShutdownHoldEnabled")}
                    </span>
                  </label>
                  {(draftConfig.button.shutdown_hold_enabled ?? true) && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
                      <div>
                        <label className="block text-[11px] text-slate-600 mb-1">
                          {t("oledButtonShutdownHoldMs")}
                        </label>
                        <input
                          type="number"
                          min={3000}
                          max={10000}
                          step={500}
                          disabled={!isAdmin}
                          value={draftConfig.button.shutdown_hold_ms ?? 5000}
                          onChange={(e) =>
                            setDraftConfig({
                              ...draftConfig,
                              button: {
                                ...draftConfig.button,
                                shutdown_hold_ms: Number(e.target.value) || 5000,
                              },
                            })
                          }
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono"
                        />
                      </div>
                      <p className="text-[11px] text-slate-500 leading-relaxed">
                        {t("oledButtonShutdownHint")}
                      </p>
                    </div>
                  )}
                </div>

                {isAdmin && (
                  <button
                    onClick={handleSaveConfig}
                    disabled={busy}
                    className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold cursor-pointer"
                  >
                    {t("oledSaveDisplayBtn")}
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* Node-RED OLED Ownership Card */}
          <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="font-bold text-slate-900 text-sm">{t("oledNodeRedTitle")}</h3>
                <p className="text-xs text-slate-500 font-mono mt-0.5">
                  {status.nodered.flows_path || "No Node-RED flows.json detected"}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {isAdmin && (
                  <>
                    <button
                      onClick={handleTakeover}
                      disabled={busy}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      {t("oledTakeoverBtn")}
                    </button>
                    <button
                      onClick={handleRestore}
                      disabled={busy}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 disabled:opacity-50 text-slate-800 text-xs font-semibold cursor-pointer"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      {t("oledRestoreBtn")}
                    </button>
                  </>
                )}
              </div>
            </div>

            <label className="flex items-center gap-2 text-xs cursor-pointer">
              <input
                type="checkbox"
                checked={draftConfig.nodered_takeover.auto_takeover}
                disabled={!isAdmin}
                onChange={(e) =>
                  setDraftConfig({
                    ...draftConfig,
                    nodered_takeover: { ...draftConfig.nodered_takeover, auto_takeover: e.target.checked },
                  })
                }
                className="w-4 h-4 accent-emerald-600"
              />
              <span className="text-slate-700">{t("oledNodeRedAutoTakeover")}</span>
            </label>

            {status.nodered.matched_nodes.length > 0 && (
              <div className="overflow-x-auto border border-slate-200 rounded-xl">
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 text-slate-500 text-left">
                    <tr>
                      <th className="py-2 px-3">Node ID</th>
                      <th className="py-2 px-3">Type</th>
                      <th className="py-2 px-3">Name</th>
                      <th className="py-2 px-3">Tab</th>
                      <th className="py-2 px-3">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {status.nodered.matched_nodes.map((n) => (
                      <tr key={n.id}>
                        <td className="py-2 px-3 font-mono text-slate-600">{n.id}</td>
                        <td className="py-2 px-3 font-mono font-semibold">{n.type}</td>
                        <td className="py-2 px-3">{n.name}</td>
                        <td className="py-2 px-3 text-slate-500">{n.tab_name || "--"}</td>
                        <td className="py-2 px-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                              n.disabled
                                ? "bg-emerald-50 text-emerald-700"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {n.disabled ? "Disabled (Taken Over)" : "Active in Node-RED"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: Push API (Node-RED Integration) */}
      {activeTab === "push_api" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <div className="lg:col-span-5 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4 self-start">
            <div>
              <h3 className="font-bold text-slate-900 text-sm">{t("oledPushApiTitle")}</h3>
              <p className="text-xs text-slate-500 mt-0.5">{t("oledPushApiDesc")}</p>
            </div>

            <div className="space-y-3 text-xs">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={draftConfig.push_api.enabled}
                  disabled={!isAdmin}
                  onChange={(e) =>
                    setDraftConfig({
                      ...draftConfig,
                      push_api: { ...draftConfig.push_api, enabled: e.target.checked },
                    })
                  }
                  className="w-4 h-4 accent-emerald-600"
                />
                <span className="font-semibold text-slate-800">{t("oledPushApiEnabled")}</span>
              </label>

              <div>
                <label className="block font-medium text-slate-700 mb-1">{t("oledPushApiKey")}</label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    readOnly
                    value={status.config.push_api.api_key || "(Admin only)"}
                    className="flex-1 px-3 py-2 rounded-xl border border-slate-300 bg-slate-50 font-mono text-[11px]"
                  />
                  {isAdmin && (
                    <>
                      <button
                        onClick={() => copyText(status.config.push_api.api_key, "API Key")}
                        className="px-2.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 cursor-pointer"
                        title="Copy"
                      >
                        <Copy className="w-4 h-4" />
                      </button>
                      <button
                        onClick={handleRegenKey}
                        disabled={busy}
                        className="inline-flex items-center gap-1 px-3 py-2 rounded-xl bg-amber-50 hover:bg-amber-100 border border-amber-200 text-amber-800 font-semibold cursor-pointer"
                      >
                        <KeyRound className="w-3.5 h-3.5" />
                        {t("oledPushApiRegen")}
                      </button>
                    </>
                  )}
                </div>
              </div>

              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={draftConfig.push_api.allow_localhost_no_key}
                  disabled={!isAdmin}
                  onChange={(e) =>
                    setDraftConfig({
                      ...draftConfig,
                      push_api: { ...draftConfig.push_api, allow_localhost_no_key: e.target.checked },
                    })
                  }
                  className="w-4 h-4 accent-emerald-600"
                />
                <span className="text-slate-700">{t("oledPushApiLocalhost")}</span>
              </label>

              <div>
                <label className="block font-medium text-slate-700 mb-1">{t("oledPushApiDefaultTtl")}</label>
                <input
                  type="number"
                  min={1}
                  max={3600}
                  disabled={!isAdmin}
                  value={draftConfig.push_api.default_ttl_seconds}
                  onChange={(e) =>
                    setDraftConfig({
                      ...draftConfig,
                      push_api: { ...draftConfig.push_api, default_ttl_seconds: Number(e.target.value) || 15 },
                    })
                  }
                  className="w-28 px-3 py-1.5 rounded-xl border border-slate-300 font-mono"
                />
              </div>

              {isAdmin && (
                <button
                  onClick={handleSaveConfig}
                  disabled={busy}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  {t("oledSaveDisplayBtn")}
                </button>
              )}
            </div>
          </div>

          <div className="lg:col-span-7 space-y-4">
            <div className="bg-slate-900 text-slate-100 rounded-2xl p-4 space-y-2 border border-slate-800">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-emerald-400">curl / Shell / Python Example</span>
                <button
                  onClick={() => copyText(curlExample, "curl command")}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" />
                  {t("oledCopyCurl")}
                </button>
              </div>
              <pre className="text-[11px] font-mono text-slate-300 overflow-x-auto whitespace-pre-wrap break-all">
                {curlExample}
              </pre>
            </div>

            <div className="bg-slate-900 text-slate-100 rounded-2xl p-4 space-y-2 border border-slate-800">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-rose-400">Alarm Trigger & Buzzer curl Examples</span>
                <button
                  onClick={() => copyText(alarmCurlExample, "Alarm API curl")}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" />
                  {t("oledAlarmCopyApiCurl")}
                </button>
              </div>
              <pre className="text-[11px] font-mono text-slate-300 overflow-x-auto whitespace-pre-wrap break-all">
                {alarmCurlExample}
              </pre>
            </div>

            <div className="bg-slate-900 text-slate-100 rounded-2xl p-4 space-y-2 border border-slate-800">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-sky-400">Node-RED Import Flow JSON (OLED + Buzzer Alarm)</span>
                <button
                  onClick={() => copyText(nodeRedFlowExample, "Node-RED Flow JSON")}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" />
                  {t("oledAlarmCopyNodeRed")}
                </button>
              </div>
              <pre className="text-[11px] font-mono text-slate-300 max-h-64 overflow-auto">
                {nodeRedFlowExample}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
