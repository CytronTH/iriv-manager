import React, { useCallback, useEffect, useState } from "react";
import {
  Clock,
  Download,
  Upload,
  ShieldCheck,
  RefreshCw,
  Save,
  Copy,
  Lock,
  AlertTriangle,
  CheckCircle2,
  Cpu,
} from "lucide-react";
import {
  api,
  type BackupPreviewResult,
  type TimeIdentityInfo,
  type UserInfo,
} from "../../api/client";
import { useI18n } from "../../i18n";

export const SystemTimeBackupCards: React.FC<{
  user: UserInfo;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ user, notify }) => {
  const { t } = useI18n();
  const isAdmin = user.role === "admin";

  // Time / Hostname / RTC state
  const [info, setInfo] = useState<TimeIdentityInfo | null>(null);
  const [timezones, setTimezones] = useState<string[]>(["Asia/Bangkok", "UTC"]);
  const [hostnameInput, setHostnameInput] = useState("");
  const [tzInput, setTzInput] = useState("Asia/Bangkok");
  const [ntpInput, setNtpInput] = useState(true);
  const [busyTime, setBusyTime] = useState(false);

  // Backup / Clone state
  const [exportMode, setExportMode] = useState<"clone" | "full_encrypted">("clone");
  const [exportPass, setExportPass] = useState("");
  const [busyBackup, setBusyBackup] = useState(false);
  const [uploadedBundle, setUploadedBundle] = useState<Record<string, unknown> | null>(null);
  const [uploadedFileName, setUploadedFileName] = useState("");
  const [restorePass, setRestorePass] = useState("");
  const [preview, setPreview] = useState<BackupPreviewResult | null>(null);
  const [selectedSections, setSelectedSections] = useState<string[]>([]);

  const loadTimeInfo = useCallback(async () => {
    try {
      const [ti, tzRes] = await Promise.all([
        api.getTimeIdentity(),
        api.getTimezones().catch(() => ({ timezones: ["Asia/Bangkok", "UTC"] })),
      ]);
      setInfo(ti);
      setHostnameInput(ti.hostname);
      setTzInput(ti.timezone);
      setNtpInput(ti.ntp_enabled);
      setTimezones(tzRes.timezones);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    loadTimeInfo();
  }, [loadTimeInfo]);

  const handleSaveHostname = async () => {
    if (!isAdmin || !hostnameInput.trim()) return;
    setBusyTime(true);
    try {
      const res = await api.updateHostname(hostnameInput.trim());
      notify(res.ok ? "success" : "error", res.message);
      setInfo(res.data);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to update hostname");
    } finally {
      setBusyTime(false);
    }
  };

  const handleSaveTime = async () => {
    if (!isAdmin) return;
    setBusyTime(true);
    try {
      const res = await api.updateTimeConfig({ timezone: tzInput, ntp_enabled: ntpInput });
      notify(res.ok ? "success" : "error", res.message);
      setInfo(res.data);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to update timezone/NTP");
    } finally {
      setBusyTime(false);
    }
  };

  const handleSyncRtc = async (direction: "system_to_rtc" | "rtc_to_system") => {
    if (!isAdmin) return;
    setBusyTime(true);
    try {
      const res = await api.syncHardwareRtc(direction);
      notify(res.ok ? "success" : "error", res.message);
      setInfo(res.data);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "RTC sync failed");
    } finally {
      setBusyTime(false);
    }
  };

  const handleExportBackup = async () => {
    if (!isAdmin) return;
    if (exportMode === "full_encrypted" && exportPass.length < 8) {
      notify("error", t("backupPassTooShort"));
      return;
    }
    setBusyBackup(true);
    try {
      const res = await api.exportBackup({
        mode: exportMode,
        passphrase: exportMode === "full_encrypted" ? exportPass : "",
      });
      const blob = new Blob([JSON.stringify(res.bundle, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const stamp = new Date().toISOString().slice(0, 10);
      a.href = url;
      a.download =
        exportMode === "clone"
          ? `iriv-clone-profile-${stamp}.json`
          : `iriv-encrypted-backup-${stamp}.json`;
      a.click();
      URL.revokeObjectURL(url);
      notify("success", t("backupExportSuccess"));
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Export failed");
    } finally {
      setBusyBackup(false);
    }
  };

  const handleFileSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as Record<string, unknown>;
      setUploadedBundle(parsed);
      setUploadedFileName(file.name);
      setPreview(null);
      if (!parsed.encrypted) {
        const prev = await api.previewBackupRestore(parsed, "");
        setPreview(prev);
        setSelectedSections(prev.available_sections);
      }
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Invalid JSON backup file");
    }
  };

  const handleDecryptPreview = async () => {
    if (!uploadedBundle) return;
    setBusyBackup(true);
    try {
      const prev = await api.previewBackupRestore(uploadedBundle, restorePass);
      setPreview(prev);
      setSelectedSections(prev.available_sections);
      notify("success", t("backupPreviewReady"));
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to decrypt/preview backup");
    } finally {
      setBusyBackup(false);
    }
  };

  const handleApplyRestore = async () => {
    if (!isAdmin || !uploadedBundle || selectedSections.length === 0) return;
    if (!window.confirm(t("backupConfirmRestore"))) return;
    setBusyBackup(true);
    try {
      const res = await api.applyBackupRestore(uploadedBundle, restorePass, selectedSections);
      notify("success", res.message);
      setPreview(null);
      setUploadedBundle(null);
      setUploadedFileName("");
      setRestorePass("");
      await loadTimeInfo();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Restore failed");
    } finally {
      setBusyBackup(false);
    }
  };

  const toggleSection = (sec: string) => {
    setSelectedSections((prev) =>
      prev.includes(sec) ? prev.filter((s) => s !== sec) : [...prev, sec]
    );
  };

  return (
    <div className="space-y-6">
      {/* System Identity, Timezone / NTP & Hardware RTC */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-sky-50 border border-sky-200 text-sky-600 flex items-center justify-center">
              <Clock className="w-4 h-4" />
            </div>
            <div>
              <h2 className="font-bold text-slate-900">{t("timeIdentityTitle")}</h2>
              <p className="text-xs text-slate-500">{t("timeIdentityDesc")}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={loadTimeInfo}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-600 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            {t("refresh")}
          </button>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {/* Hostname */}
          <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-4 space-y-3">
            <label className="block text-xs font-semibold text-slate-700">{t("hostnameLabel")}</label>
            <div className="flex gap-2">
              <input
                type="text"
                value={hostnameInput}
                disabled={!isAdmin}
                onChange={(e) => setHostnameInput(e.target.value)}
                className="flex-1 px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono disabled:bg-slate-100"
              />
              {isAdmin && (
                <button
                  type="button"
                  disabled={busyTime}
                  onClick={handleSaveHostname}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  <Save className="w-3.5 h-3.5" />
                  {t("save")}
                </button>
              )}
            </div>
            <p className="text-[11px] text-slate-500">{t("hostnameHint")}</p>
          </div>

          {/* Timezone & NTP */}
          <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <label className="text-xs font-semibold text-slate-700">{t("timezoneLabel")}</label>
              {info && (
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                    info.ntp_synchronized
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-amber-100 text-amber-800"
                  }`}
                >
                  {info.ntp_synchronized ? "NTP Synced" : "NTP Unsynced"}
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={tzInput}
                disabled={!isAdmin}
                onChange={(e) => setTzInput(e.target.value)}
                className="flex-1 min-w-[180px] px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono disabled:bg-slate-100"
              >
                {timezones.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
              <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 px-2">
                <input
                  type="checkbox"
                  disabled={!isAdmin}
                  checked={ntpInput}
                  onChange={(e) => setNtpInput(e.target.checked)}
                />
                NTP Auto-Sync
              </label>
              {isAdmin && (
                <button
                  type="button"
                  disabled={busyTime}
                  onClick={handleSaveTime}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  <Save className="w-3.5 h-3.5" />
                  {t("save")}
                </button>
              )}
            </div>
            {info && (
              <p className="text-[11px] font-mono text-slate-500">
                UTC: {new Date(info.system_time_utc).toLocaleString()}
              </p>
            )}
          </div>
        </div>

        {/* Hardware RTC (PCF85063) */}
        {info?.rtc.present && (
          <div className="rounded-xl bg-indigo-50/60 border border-indigo-200/80 p-4 flex flex-col md:flex-row md:items-center md:justify-between gap-3">
            <div className="space-y-1 text-xs">
              <div className="flex items-center gap-2">
                <Cpu className="w-4 h-4 text-indigo-600" />
                <span className="font-bold text-slate-900">
                  {t("rtcHardwareTitle")} ({info.rtc.chip_name || "PCF85063"})
                </span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                    info.rtc.battery_ok !== false
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-rose-100 text-rose-800"
                  }`}
                >
                  {info.rtc.battery_ok !== false ? t("rtcBatteryOk") : t("rtcBatteryLow")}
                </span>
              </div>
              <p className="font-mono text-slate-600">
                {info.rtc.device} • RTC: {info.rtc.rtc_time ? new Date(info.rtc.rtc_time).toLocaleString() : "--"} • Drift:{" "}
                <strong>{info.rtc.drift_seconds !== null ? `${info.rtc.drift_seconds}s` : "--"}</strong>
              </p>
            </div>
            {isAdmin && (
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={busyTime}
                  onClick={() => handleSyncRtc("system_to_rtc")}
                  className="px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                >
                  {t("rtcSyncSysToRtc")}
                </button>
                <button
                  type="button"
                  disabled={busyTime}
                  onClick={() => handleSyncRtc("rtc_to_system")}
                  className="px-3 py-1.5 rounded-xl bg-white border border-indigo-300 hover:bg-indigo-50 text-indigo-800 text-xs font-semibold cursor-pointer disabled:opacity-50"
                >
                  {t("rtcSyncRtcToSys")}
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Config Backup, Restore & Clone Profile */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-5">
        <div className="flex items-start gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 flex items-center justify-center shrink-0">
            <ShieldCheck className="w-4 h-4" />
          </div>
          <div>
            <h2 className="font-bold text-slate-900">{t("backupTitle")}</h2>
            <p className="text-xs text-slate-500 mt-0.5">{t("backupDesc")}</p>
          </div>
        </div>

        {!isAdmin ? (
          <div className="rounded-xl bg-amber-50 border border-amber-200 p-3.5 text-xs text-amber-900 flex items-center gap-2">
            <Lock className="w-4 h-4 text-amber-600 shrink-0" />
            <span>{t("backupAdminOnly")}</span>
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            {/* Export */}
            <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-4 space-y-3">
              <h3 className="text-xs font-bold text-slate-800 uppercase tracking-wide flex items-center gap-1.5">
                <Download className="w-3.5 h-3.5 text-emerald-600" />
                {t("backupExportTitle")}
              </h3>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setExportMode("clone")}
                  className={`p-2.5 rounded-xl border text-left text-xs transition cursor-pointer ${
                    exportMode === "clone"
                      ? "bg-emerald-50 border-emerald-400 text-emerald-950 font-semibold"
                      : "bg-white border-slate-200 text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center gap-1.5">
                    <Copy className="w-3.5 h-3.5" />
                    {t("backupModeClone")}
                  </div>
                  <p className="text-[10px] font-normal text-slate-500 mt-1">{t("backupModeCloneHint")}</p>
                </button>
                <button
                  type="button"
                  onClick={() => setExportMode("full_encrypted")}
                  className={`p-2.5 rounded-xl border text-left text-xs transition cursor-pointer ${
                    exportMode === "full_encrypted"
                      ? "bg-slate-900 border-slate-900 text-white font-semibold"
                      : "bg-white border-slate-200 text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center gap-1.5">
                    <Lock className="w-3.5 h-3.5" />
                    {t("backupModeEncrypted")}
                  </div>
                  <p
                    className={`text-[10px] font-normal mt-1 ${
                      exportMode === "full_encrypted" ? "text-slate-300" : "text-slate-500"
                    }`}
                  >
                    {t("backupModeEncryptedHint")}
                  </p>
                </button>
              </div>

              {exportMode === "full_encrypted" && (
                <div>
                  <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                    {t("backupPassphraseLabel")}
                  </label>
                  <input
                    type="password"
                    value={exportPass}
                    onChange={(e) => setExportPass(e.target.value)}
                    placeholder="Min 8 characters (AES-256-GCM)"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm"
                  />
                </div>
              )}

              <button
                type="button"
                disabled={busyBackup}
                onClick={handleExportBackup}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                {t("backupExportBtn")}
              </button>
            </div>

            {/* Import & Dry-Run Preview */}
            <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-4 space-y-3">
              <h3 className="text-xs font-bold text-slate-800 uppercase tracking-wide flex items-center gap-1.5">
                <Upload className="w-3.5 h-3.5 text-sky-600" />
                {t("backupImportTitle")}
              </h3>
              <input
                type="file"
                accept=".json,application/json"
                onChange={handleFileSelected}
                className="block w-full text-xs text-slate-600 file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-slate-200 file:text-slate-800 hover:file:bg-slate-300"
              />
              {uploadedFileName && (
                <p className="text-[11px] font-mono text-slate-600">
                  File: <strong>{uploadedFileName}</strong>
                </p>
              )}

              {uploadedBundle && Boolean(uploadedBundle.encrypted) && !preview && (
                <div className="flex gap-2">
                  <input
                    type="password"
                    value={restorePass}
                    onChange={(e) => setRestorePass(e.target.value)}
                    placeholder={t("backupEnterPassphrase")}
                    className="flex-1 px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs"
                  />
                  <button
                    type="button"
                    disabled={busyBackup}
                    onClick={handleDecryptPreview}
                    className="px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                  >
                    {t("backupDecryptPreviewBtn")}
                  </button>
                </div>
              )}

              {preview && (
                <div className="rounded-xl bg-white border border-slate-200 p-3 space-y-2.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-slate-900 flex items-center gap-1.5">
                      <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                      {preview.mode === "clone" ? "Clone Profile" : "Full Encrypted Backup"} (v{preview.app_version})
                    </span>
                    <span className="font-mono text-[10px] text-slate-400">
                      {preview.source_board?.board_sku || "IRIV"}
                    </span>
                  </div>

                  {preview.warnings.length > 0 && (
                    <div className="rounded-lg bg-amber-50 border border-amber-200 p-2 text-[11px] text-amber-900 space-y-1">
                      {preview.warnings.map((w, idx) => (
                        <div key={idx} className="flex items-start gap-1.5">
                          <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0 mt-0.5" />
                          <span>{w}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="flex flex-wrap gap-1.5">
                    {preview.available_sections.map((sec) => (
                      <label
                        key={sec}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-slate-100 text-[11px] font-mono cursor-pointer"
                      >
                        <input
                          type="checkbox"
                          checked={selectedSections.includes(sec)}
                          onChange={() => toggleSection(sec)}
                        />
                        {sec}
                      </label>
                    ))}
                  </div>

                  <button
                    type="button"
                    disabled={busyBackup || selectedSections.length === 0}
                    onClick={handleApplyRestore}
                    className="w-full py-2 rounded-xl bg-sky-600 hover:bg-sky-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                  >
                    {t("backupApplyRestoreBtn")} ({selectedSections.length})
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
