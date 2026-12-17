import React, { useCallback, useEffect, useState } from "react";
import {
  Cloud,
  Copy,
  Check,
  ExternalLink,
  Power,
  ShieldCheck,
  Clock,
  TerminalSquare,
  Info,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  KeyRound,
  PlusCircle,
  Trash2,
  Save,
  Share2,
} from "lucide-react";
import { api, type RemoteStatus, type UserInfo } from "../api/client";
import type { PageId } from "../components/Layout";
import { useI18n } from "../i18n";

function formatCountdown(totalSec: number): string {
  const sec = Math.max(0, totalSec);
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  if (h > 0) return `${h}:${pad(m)}:${pad(s)}`;
  return `${pad(m)}:${pad(s)}`;
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fallback below
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export const RemoteSupportPage: React.FC<{
  user: UserInfo;
  onNavigate: (page: PageId) => void;
  onRemoteStatusChange?: (status: RemoteStatus) => void;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ user, onNavigate, onRemoteStatusChange, notify }) => {
  const { lang, t } = useI18n();
  const [status, setStatus] = useState<RemoteStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [extending, setExtending] = useState(false);

  const [durationMinutes, setDurationMinutes] = useState<number>(60);
  const [enableSupportPin, setEnableSupportPin] = useState<boolean>(true);
  const [configInitialized, setConfigInitialized] = useState(false);

  const [showNamed, setShowNamed] = useState(false);
  const [showLogs, setShowLogs] = useState(false);
  const [namedTokenInput, setNamedTokenInput] = useState("");
  const [namedHostnameInput, setNamedHostnameInput] = useState("");
  const [savingNamed, setSavingNamed] = useState(false);

  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [localRemaining, setLocalRemaining] = useState<number>(0);

  const isAdmin = user.role === "admin";

  const loadStatus = useCallback(async () => {
    try {
      const data = await api.getRemoteStatus();
      setStatus(data);
      setLocalRemaining(data.remaining_seconds);
      onRemoteStatusChange?.(data);
      if (!configInitialized) {
        setDurationMinutes(data.default_duration_minutes || 60);
        setEnableSupportPin(data.default_enable_support_passcode);
        setNamedHostnameInput(data.named_hostname_hint || "");
        setConfigInitialized(true);
      }
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to load remote support status");
    } finally {
      setLoading(false);
    }
  }, [configInitialized, notify, onRemoteStatusChange]);

  useEffect(() => {
    loadStatus();
    const poll = setInterval(loadStatus, 4000);
    return () => clearInterval(poll);
  }, [loadStatus]);

  useEffect(() => {
    if (status?.state !== "running" || !status.expires_at) return;
    const tick = setInterval(() => {
      setLocalRemaining((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(tick);
  }, [status?.state, status?.expires_at]);

  const handleCopy = async (key: string, value: string) => {
    const ok = await copyText(value);
    if (ok) {
      setCopiedKey(key);
      notify("success", t("remoteCopied"));
      setTimeout(() => setCopiedKey((curr) => (curr === key ? null : curr)), 2000);
    } else {
      notify("error", "Clipboard copy failed");
    }
  };

  const handleStartQuick = async () => {
    setStarting(true);
    try {
      const res = await api.startTunnel({
        mode: "quick",
        duration_minutes: durationMinutes,
        enable_support_passcode: enableSupportPin,
      });
      setStatus(res);
      setLocalRemaining(res.remaining_seconds);
      onRemoteStatusChange?.(res);
      notify("success", lang === "th" ? "เปิดลิงก์ Cloudflare Tunnel สำเร็จ" : "Cloudflare Tunnel started");
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to start tunnel");
      await loadStatus();
    } finally {
      setStarting(false);
    }
  };

  const handleStartNamed = async () => {
    setStarting(true);
    try {
      const res = await api.startTunnel({
        mode: "named",
        duration_minutes: 0,
        enable_support_passcode: enableSupportPin,
      });
      setStatus(res);
      setLocalRemaining(res.remaining_seconds);
      onRemoteStatusChange?.(res);
      notify("success", lang === "th" ? "เปิด Named Tunnel สำเร็จ" : "Named Tunnel started");
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to start Named Tunnel");
      await loadStatus();
    } finally {
      setStarting(false);
    }
  };

  const handleStop = async () => {
    setStopping(true);
    try {
      const res = await api.stopTunnel();
      setStatus(res);
      setLocalRemaining(0);
      onRemoteStatusChange?.(res);
      notify("warn", lang === "th" ? "ปิด Remote Support และยกเลิกรหัสชั่วคราวแล้ว" : "Remote Support stopped");
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to stop tunnel");
    } finally {
      setStopping(false);
    }
  };

  const handleExtend = async () => {
    setExtending(true);
    try {
      const res = await api.extendTunnel(30);
      setStatus(res);
      setLocalRemaining(res.remaining_seconds);
      onRemoteStatusChange?.(res);
      notify("success", lang === "th" ? "ต่อเวลา Remote Support เพิ่มอีก 30 นาทีแล้ว" : "Extended session by +30 minutes");
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to extend session");
    } finally {
      setExtending(false);
    }
  };

  const handleSaveNamedConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingNamed(true);
    try {
      const res = await api.updateRemoteConfig({
        named_tunnel_token: namedTokenInput.trim() || undefined,
        named_hostname_hint: namedHostnameInput.trim(),
      });
      setNamedTokenInput("");
      notify("success", res.message);
      await loadStatus();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to save config");
    } finally {
      setSavingNamed(false);
    }
  };

  const handleClearToken = async () => {
    try {
      const res = await api.clearNamedToken();
      notify("warn", res.message);
      await loadStatus();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to remove token");
    }
  };

  const buildSupportMessage = (): string => {
    if (!status) return "";
    const lines =
      lang === "th"
        ? [
            `[IRIV Manager Remote Support]`,
            `บอร์ด: ${status.hostname}`,
            `ลิงก์เข้าใช้งาน: ${status.public_url || status.named_hostname_hint || "(Named Tunnel)"}`,
            ...(status.support_access_enabled && status.support_passcode
              ? [
                  `Username: ${status.support_username}`,
                  `Passcode ชั่วคราว: ${status.support_passcode}`,
                ]
              : [`(เข้าสู่ระบบด้วยบัญชี admin)`]),
            ...(status.expires_at ? [`เวลาที่เหลือ: ${formatCountdown(localRemaining)}`] : []),
          ]
        : [
            `[IRIV Manager Remote Support]`,
            `Board: ${status.hostname}`,
            `URL: ${status.public_url || status.named_hostname_hint || "(Named Tunnel)"}`,
            ...(status.support_access_enabled && status.support_passcode
              ? [
                  `Username: ${status.support_username}`,
                  `Temporary Passcode: ${status.support_passcode}`,
                ]
              : [`(Sign in with admin account)`]),
            ...(status.expires_at ? [`Time remaining: ${formatCountdown(localRemaining)}`] : []),
          ];
    return lines.join("\n");
  };

  if (loading && !status) {
    return <div className="text-sm text-slate-500 py-12 text-center">{t("loading")}</div>;
  }
  if (!status) return null;

  const isRunning = status.state === "running";

  return (
    <div className="space-y-6">
      {/* Header Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-start gap-3.5">
            <div
              className={`w-11 h-11 rounded-2xl flex items-center justify-center shrink-0 ${
                isRunning
                  ? "bg-emerald-600 text-white shadow-sm shadow-emerald-600/30"
                  : "bg-slate-900 text-sky-400"
              }`}
            >
              <Cloud className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900">{t("remoteTitle")}</h2>
              <p className="text-xs text-slate-500 mt-0.5">{t("remoteSubtitle")}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold border ${
                isRunning
                  ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                  : status.state === "error"
                  ? "bg-rose-50 text-rose-700 border-rose-200"
                  : "bg-slate-100 text-slate-600 border-slate-200"
              }`}
            >
              <span
                className={`w-2 h-2 rounded-full ${
                  isRunning
                    ? "bg-emerald-500 animate-pulse"
                    : status.state === "error"
                    ? "bg-rose-500"
                    : "bg-slate-400"
                }`}
              />
              {status.state.toUpperCase()}
            </span>

            <button
              onClick={() => onNavigate("terminal")}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              <TerminalSquare className="w-3.5 h-3.5 text-emerald-400" />
              {t("remoteOpenTerminalBtn")}
            </button>
          </div>
        </div>

        {/* Binary installation status */}
        <div className="mt-4 pt-4 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs">
          {status.cloudflared_installed ? (
            <div className="inline-flex items-center gap-2 text-emerald-700">
              <ShieldCheck className="w-4 h-4 shrink-0" />
              <span>
                {t("remoteBinaryOk")}{" "}
                {status.cloudflared_version && (
                  <span className="font-mono text-slate-500">({status.cloudflared_version})</span>
                )}
              </span>
            </div>
          ) : (
            <div className="inline-flex items-center gap-2 text-rose-700 font-medium">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{t("remoteBinaryMissing")}</span>
            </div>
          )}
          <span className="text-slate-500 font-mono">
            Active Web Terminals: <strong className="text-slate-800">{status.active_terminals}</strong>
          </span>
        </div>
      </div>

      {/* Temporary support user hint */}
      {!isAdmin && (
        <div className="flex items-center gap-3 px-4 py-3 rounded-xl bg-sky-50 border border-sky-200 text-sky-900 text-xs">
          <Info className="w-4 h-4 text-sky-600 shrink-0" />
          <span>{t("remoteSupportReadonlyHint")}</span>
        </div>
      )}

      {/* Error alert if any */}
      {status.error && (
        <div className="flex items-start gap-3 px-4 py-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs">
          <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <p className="font-semibold">Cloudflare Tunnel Error</p>
            <p className="mt-0.5 font-mono">{status.error}</p>
          </div>
        </div>
      )}

      {/* Active Tunnel Session Panel */}
      {isRunning ? (
        <div className="bg-white rounded-2xl border-2 border-emerald-500/70 p-5 sm:p-6 shadow-sm space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-100">
            <div className="flex items-center gap-2.5">
              <span className="w-3 h-3 rounded-full bg-emerald-500 animate-pulse" />
              <h3 className="font-bold text-slate-900 text-base">
                {t("remoteBannerActive")}{" "}
                <span className="text-xs font-mono font-normal text-slate-500">
                  ({status.mode === "named" ? "Named Tunnel" : "Quick Tunnel"})
                </span>
              </h3>
            </div>
            <div className="flex items-center gap-2 text-xs font-mono bg-emerald-50 text-emerald-800 px-3 py-1.5 rounded-xl border border-emerald-200">
              <Clock className="w-3.5 h-3.5" />
              <span>{t("remoteTimeRemaining")}:</span>
              <strong className="text-sm">
                {status.expires_at ? formatCountdown(localRemaining) : t("remoteNoExpiry")}
              </strong>
            </div>
          </div>

          {/* Public HTTPS URL */}
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1.5">
              {t("remoteActiveUrlLabel")}
            </label>
            <div className="flex flex-col sm:flex-row gap-2">
              <input
                type="text"
                readOnly
                value={status.public_url || status.named_hostname_hint || "(Named Tunnel Active)"}
                className="flex-1 px-3.5 py-2.5 rounded-xl bg-slate-50 border border-slate-300 font-mono text-sm text-emerald-800 font-semibold"
              />
              {status.public_url && (
                <>
                  <button
                    onClick={() => handleCopy("url", status.public_url)}
                    className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                  >
                    {copiedKey === "url" ? <Check className="w-4 h-4 text-emerald-400" /> : <Copy className="w-4 h-4" />}
                    {copiedKey === "url" ? t("remoteCopied") : t("remoteCopyUrl")}
                  </button>
                  <a
                    href={status.public_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold"
                  >
                    <ExternalLink className="w-4 h-4" />
                    {t("remoteOpenUrl")}
                  </a>
                </>
              )}
            </div>
          </div>

          {/* Temporary Support Credentials */}
          {status.support_access_enabled && status.support_passcode && (
            <div className="bg-slate-900 text-slate-100 rounded-2xl p-4 sm:p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-emerald-400">
                  <KeyRound className="w-4 h-4" />
                  <span>{t("remoteSupportCredsTitle")}</span>
                </div>
                <button
                  onClick={() => handleCopy("bundle", buildSupportMessage())}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold cursor-pointer"
                >
                  {copiedKey === "bundle" ? <Check className="w-3.5 h-3.5" /> : <Share2 className="w-3.5 h-3.5" />}
                  {copiedKey === "bundle" ? t("remoteCopied") : t("remoteCopyBundleBtn")}
                </button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                <div className="bg-slate-800/80 rounded-xl p-3 border border-slate-700 flex items-center justify-between">
                  <div>
                    <span className="text-slate-400 block">Username</span>
                    <span className="font-mono font-bold text-sm text-white">{status.support_username}</span>
                  </div>
                  <button
                    onClick={() => handleCopy("user", status.support_username)}
                    className="p-1.5 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-200 cursor-pointer"
                    title="Copy"
                  >
                    {copiedKey === "user" ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                  </button>
                </div>
                <div className="bg-slate-800/80 rounded-xl p-3 border border-slate-700 flex items-center justify-between">
                  <div>
                    <span className="text-slate-400 block">Temporary Passcode</span>
                    <span className="font-mono font-bold text-sm text-amber-300 tracking-wider">
                      {status.support_passcode}
                    </span>
                  </div>
                  <button
                    onClick={() => handleCopy("pin", status.support_passcode)}
                    className="p-1.5 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-200 cursor-pointer"
                    title="Copy"
                  >
                    {copiedKey === "pin" ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Action Buttons */}
          <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
            <div className="flex flex-wrap gap-2">
              {isAdmin && status.expires_at && (
                <button
                  onClick={handleExtend}
                  disabled={extending}
                  className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold cursor-pointer disabled:opacity-60"
                >
                  <PlusCircle className="w-4 h-4" />
                  {t("remoteExtendBtn")}
                </button>
              )}
              <button
                onClick={() => onNavigate("terminal")}
                className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-sky-50 hover:bg-sky-100 text-sky-800 border border-sky-200 text-xs font-semibold cursor-pointer"
              >
                <TerminalSquare className="w-4 h-4" />
                {t("remoteOpenTerminalBtn")}
              </button>
            </div>

            <button
              onClick={handleStop}
              disabled={stopping}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold shadow-xs cursor-pointer disabled:opacity-60"
            >
              <Power className="w-4 h-4" />
              {t("remoteStopBtn")}
            </button>
          </div>
        </div>
      ) : (
        /* Start Quick Tunnel Form */
        <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5">
          <div>
            <h3 className="font-bold text-slate-900">{t("remoteQuickTitle")}</h3>
            <p className="text-xs text-slate-500 mt-0.5">{t("remoteQuickDesc")}</p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                {t("remoteDurationLabel")}
              </label>
              <select
                value={durationMinutes}
                onChange={(e) => setDurationMinutes(Number(e.target.value))}
                disabled={!isAdmin || starting}
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                <option value={15}>{t("remoteDuration15")}</option>
                <option value={30}>{t("remoteDuration30")}</option>
                <option value={60}>{t("remoteDuration60")}</option>
                <option value={120}>{t("remoteDuration120")}</option>
                <option value={240}>{t("remoteDuration240")}</option>
              </select>
            </div>

            <div className="flex items-start gap-3 p-3.5 rounded-xl bg-slate-50 border border-slate-200">
              <input
                id="support-pin-toggle"
                type="checkbox"
                checked={enableSupportPin}
                onChange={(e) => setEnableSupportPin(e.target.checked)}
                disabled={!isAdmin || starting}
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500 cursor-pointer"
              />
              <label htmlFor="support-pin-toggle" className="text-xs cursor-pointer">
                <span className="font-semibold text-slate-800 block">{t("remoteSupportPinToggle")}</span>
                <span className="text-slate-500 block mt-0.5">{t("remoteSupportPinDesc")}</span>
              </label>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              onClick={handleStartQuick}
              disabled={!isAdmin || starting || !status.cloudflared_installed}
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold shadow-sm transition cursor-pointer disabled:opacity-50"
            >
              <Cloud className="w-4 h-4" />
              {starting ? t("remoteStartingBtn") : t("remoteStartBtn")}
            </button>
          </div>
        </div>
      )}

      {/* Helpful 4G Field Tip */}
      <div className="flex items-start gap-3 px-4 py-3.5 rounded-2xl bg-amber-50/90 border border-amber-200 text-amber-950 text-xs">
        <Info className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
        <div>
          <p className="font-semibold">{t("remoteInternetTipTitle")}</p>
          <p className="mt-0.5 text-amber-900/90 leading-relaxed">{t("remoteInternetTipBody")}</p>
        </div>
      </div>

      {/* Advanced: Optional Cloudflare Named Tunnel */}
      {isAdmin && (
        <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
          <button
            type="button"
            onClick={() => setShowNamed((v) => !v)}
            className="w-full px-5 py-4 flex items-center justify-between text-left hover:bg-slate-50 cursor-pointer"
          >
            <div>
              <h3 className="font-semibold text-sm text-slate-900">{t("remoteNamedTitle")}</h3>
              <p className="text-xs text-slate-500 mt-0.5">{t("remoteNamedDesc")}</p>
            </div>
            {showNamed ? (
              <ChevronUp className="w-4 h-4 text-slate-500 shrink-0" />
            ) : (
              <ChevronDown className="w-4 h-4 text-slate-500 shrink-0" />
            )}
          </button>

          {showNamed && (
            <form onSubmit={handleSaveNamedConfig} className="px-5 pb-5 pt-2 border-t border-slate-100 space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                    {t("remoteNamedTokenLabel")}
                  </label>
                  <input
                    type="password"
                    value={namedTokenInput}
                    onChange={(e) => setNamedTokenInput(e.target.value)}
                    placeholder={
                      status.has_named_token ? t("remoteNamedTokenSaved") : "eyJhIjoi..."
                    }
                    className="w-full px-3.5 py-2 rounded-xl border border-slate-300 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                    {t("remoteNamedHostnameLabel")}
                  </label>
                  <input
                    type="text"
                    value={namedHostnameInput}
                    onChange={(e) => setNamedHostnameInput(e.target.value)}
                    placeholder="https://iriv-site01.yourdomain.com"
                    className="w-full px-3.5 py-2 rounded-xl border border-slate-300 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="submit"
                  disabled={savingNamed}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" />
                  {t("remoteSaveConfigBtn")}
                </button>
                {status.has_named_token && (
                  <>
                    <button
                      type="button"
                      onClick={handleStartNamed}
                      disabled={starting || isRunning || !status.cloudflared_installed}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                    >
                      <Cloud className="w-3.5 h-3.5" />
                      {t("remoteStartNamedBtn")}
                    </button>
                    <button
                      type="button"
                      onClick={handleClearToken}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-xs font-semibold cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      {t("remoteClearTokenBtn")}
                    </button>
                  </>
                )}
              </div>
            </form>
          )}
        </div>
      )}

      {/* Live cloudflared Logs */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
        <button
          type="button"
          onClick={() => setShowLogs((v) => !v)}
          className="w-full px-5 py-3.5 flex items-center justify-between text-left hover:bg-slate-50 cursor-pointer"
        >
          <span className="font-semibold text-xs text-slate-800">
            {t("remoteLogsTitle")} ({status.logs.length})
          </span>
          {showLogs ? (
            <ChevronUp className="w-4 h-4 text-slate-500" />
          ) : (
            <ChevronDown className="w-4 h-4 text-slate-500" />
          )}
        </button>
        {showLogs && (
          <div className="bg-slate-950 text-slate-200 p-4 font-mono text-[11px] max-h-60 overflow-y-auto space-y-1">
            {status.logs.length === 0 ? (
              <p className="text-slate-500">-- no logs yet --</p>
            ) : (
              status.logs.map((line, idx) => (
                <div key={idx} className="whitespace-pre-wrap break-all">
                  {line}
                </div>
              ))
            )}
          </div>
        )}
      </div>
    </div>
  );
};
