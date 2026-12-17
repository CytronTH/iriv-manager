import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUpCircle,
  CheckCircle2,
  Clock,
  DownloadCloud,
  ExternalLink,
  History,
  Loader2,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-react";
import {
  api,
  type RemoteStatus,
  type UpdaterBackupItem,
  type UpdaterConfig,
  type UpdaterStatus,
  type UserInfo,
} from "../api/client";
import { useI18n } from "../i18n";

interface SystemUpdateCardProps {
  user: UserInfo;
  remoteStatus: RemoteStatus | null;
  onUpdaterStatusChange?: (status: UpdaterStatus) => void;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "--";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

export const SystemUpdateCard: React.FC<SystemUpdateCardProps> = ({
  user,
  remoteStatus,
  onUpdaterStatusChange,
  notify,
}) => {
  const { t } = useI18n();
  const isAdmin = user.role === "admin";
  const isQuickTunnelActive =
    remoteStatus?.state === "running" && remoteStatus.mode === "quick";

  const [status, setStatus] = useState<UpdaterStatus | null>(null);
  const [cfg, setCfg] = useState<UpdaterConfig | null>(null);
  const [checking, setChecking] = useState(false);
  const [savingCfg, setSavingCfg] = useState(false);
  const [startingJob, setStartingJob] = useState(false);

  // Modals
  const [confirmUpdateOpen, setConfirmUpdateOpen] = useState(false);
  const [rollbackTarget, setRollbackTarget] = useState<UpdaterBackupItem | null>(null);
  const [rollbackRestoreDb, setRollbackRestoreDb] = useState(false);

  // Live progress & logs
  const [pollingJob, setPollingJob] = useState(false);
  const [waitingReconnect, setWaitingReconnect] = useState(false);
  const [reloadingPage, setReloadingPage] = useState(false);
  const [showLogs, setShowLogs] = useState(false);
  const [logs, setLogs] = useState<string[]>([]);

  const pollTimerRef = useRef<number | null>(null);

  const phaseLabel = useCallback(
    (phase: string): string => {
      switch (phase) {
        case "preflight":
          return t("updaterPhasePreflight");
        case "downloading":
          return t("updaterPhaseDownloading");
        case "verifying":
          return t("updaterPhaseVerifying");
        case "backing_up":
          return t("updaterPhaseBackingUp");
        case "installing":
          return t("updaterPhaseInstalling");
        case "restoring":
          return t("updaterPhaseRestoring");
        case "restarting":
          return t("updaterPhaseRestarting");
        case "verifying_health":
          return t("updaterPhaseVerifyingHealth");
        case "rolling_back":
          return t("updaterPhaseRollingBack");
        case "completed":
          return t("updaterPhaseCompleted");
        default:
          return phase || "...";
      }
    },
    [t]
  );

  const syncStatus = useCallback(
    (st: UpdaterStatus, overwriteCfg = false) => {
      setStatus(st);
      setCfg((prev) => (overwriteCfg || !prev ? st.config : prev));
      onUpdaterStatusChange?.(st);
      if (st.job.state === "running") {
        setPollingJob(true);
      }
    },
    [onUpdaterStatusChange]
  );

  const loadLogs = useCallback(async () => {
    try {
      const res = await api.getUpdaterLogs(200);
      setLogs(res.lines);
    } catch {
      // ignore transient errors while restarting
    }
  }, []);

  const loadStatus = useCallback(async () => {
    try {
      const st = await api.getUpdaterStatus();
      syncStatus(st, true);
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to load updater status");
    }
  }, [notify, syncStatus]);

  useEffect(() => {
    loadStatus();
  }, [loadStatus]);

  useEffect(() => {
    if (showLogs) {
      loadLogs();
    }
  }, [showLogs, loadLogs]);

  // Poll job progress & handle service restart reconnection automatically
  useEffect(() => {
    if (!pollingJob) {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
      return;
    }

    const tick = async () => {
      try {
        if (waitingReconnect) {
          const health = await api.getHealth();
          if (health.status !== "ok") return;
          setWaitingReconnect(false);
        }

        const st = await api.getUpdaterStatus();
        syncStatus(st, false);
        const logRes = await api.getUpdaterLogs(120).catch(() => null);
        if (logRes) setLogs(logRes.lines);

        if (st.job.state === "running") {
          return;
        }

        // Job finished
        setPollingJob(false);
        setWaitingReconnect(false);

        if (st.job.state === "succeeded") {
          notify("success", st.job.message || "Update completed successfully");
          if (st.mode === "hardware") {
            setReloadingPage(true);
            window.setTimeout(() => {
              window.location.reload();
            }, 1800);
          }
        } else if (st.job.state === "rolled_back") {
          setShowLogs(true);
          notify("warn", st.job.error || st.job.message || "Automatically rolled back");
        } else if (st.job.state === "failed") {
          setShowLogs(true);
          notify("error", st.job.error || st.job.message || "Update failed");
        }
      } catch {
        // Network error / 502 while iriv-manager.service restarts on Raspberry Pi
        setWaitingReconnect(true);
      }
    };

    tick();
    pollTimerRef.current = window.setInterval(tick, 1400);
    return () => {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [pollingJob, waitingReconnect, notify, syncStatus]);

  const handleCheckNow = async () => {
    setChecking(true);
    try {
      const st = await api.checkUpdatesNow();
      syncStatus(st, false);
      if (st.last_check_error) {
        notify("error", st.last_check_error);
      } else if (st.update_available && st.latest) {
        notify("success", `${t("updaterAvailableBadge")}: v${st.latest.version.replace(/^v/, "")}`);
      } else {
        notify("success", t("updaterUpToDate"));
      }
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to check updates");
    } finally {
      setChecking(false);
    }
  };

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cfg || !isAdmin) return;
    setSavingCfg(true);
    try {
      const res = await api.updateUpdaterConfig(cfg);
      notify("success", res.message);
      const st = await api.getUpdaterStatus();
      syncStatus(st, true);
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to save update settings");
    } finally {
      setSavingCfg(false);
    }
  };

  const handleStartUpdate = async () => {
    setStartingJob(true);
    setConfirmUpdateOpen(false);
    try {
      const st = await api.applyUpdateNow(false);
      syncStatus(st, false);
      setShowLogs(true);
      setPollingJob(true);
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to start update");
    } finally {
      setStartingJob(false);
    }
  };

  const handleStartRollback = async () => {
    if (!rollbackTarget) return;
    setStartingJob(true);
    const bid = rollbackTarget.id;
    const restoreDb = rollbackRestoreDb;
    setRollbackTarget(null);
    setRollbackRestoreDb(false);
    try {
      const st = await api.rollbackVersion(bid, restoreDb);
      syncStatus(st, false);
      setShowLogs(true);
      setPollingJob(true);
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to start rollback");
    } finally {
      setStartingJob(false);
    }
  };

  if (!status || !cfg) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs text-sm text-slate-500">
        {t("loading")}
      </div>
    );
  }

  const isRunning = pollingJob || status.job.state === "running";

  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="w-10 h-10 rounded-xl bg-sky-50 border border-sky-200 flex items-center justify-center shrink-0">
            <DownloadCloud className="w-5 h-5 text-sky-600" />
          </div>
          <div>
            <h2 className="font-bold text-slate-900">{t("updaterTitle")}</h2>
            <p className="text-xs text-slate-500 mt-0.5">{t("updaterSubtitle")}</p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleCheckNow}
          disabled={checking || isRunning}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs sm:text-sm font-semibold disabled:opacity-50 cursor-pointer"
        >
          <RefreshCw className={`w-4 h-4 ${checking ? "animate-spin" : ""}`} />
          {checking ? t("updaterChecking") : t("updaterCheckNow")}
        </button>
      </div>

      {!isAdmin && (
        <div className="px-4 py-2.5 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600">
          {t("updaterAdminOnlyHint")}
        </div>
      )}

      {!status.updater_ready && status.mode === "hardware" && (
        <div className="flex items-start gap-2.5 px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs">
          <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
          <span>{t("updaterNotReadyWarn")}</span>
        </div>
      )}

      {/* Version Summary Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
          <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">
            {t("updaterCurrentVersion")}
          </div>
          <div className="mt-1 flex items-center gap-2">
            <span className="text-lg font-bold font-mono text-slate-900">
              v{status.current.version.replace(/^v/, "")}
            </span>
            {status.current.commit_short && (
              <span className="text-[11px] font-mono px-1.5 py-0.5 rounded bg-slate-200 text-slate-700">
                {status.current.commit_short}
              </span>
            )}
          </div>
          <div className="text-[11px] text-slate-500 mt-1">
            {status.current.installed_at ? formatDateTime(status.current.installed_at) : status.current.updated_via}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
          <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">
            {t("updaterLatestVersion")}
          </div>
          <div className="mt-1 flex items-center gap-2">
            {status.latest ? (
              <>
                <span className="text-lg font-bold font-mono text-slate-900">
                  {status.latest.channel === "release"
                    ? `v${status.latest.version.replace(/^v/, "")}`
                    : status.latest.version}
                </span>
                {status.update_available ? (
                  <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-sky-100 text-sky-800 border border-sky-200">
                    {t("updaterAvailableBadge")}
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
                    <CheckCircle2 className="w-3 h-3" />
                    {t("updaterUpToDate")}
                  </span>
                )}
              </>
            ) : (
              <span className="text-sm text-slate-500">--</span>
            )}
          </div>
          <div className="text-[11px] text-slate-500 mt-1">
            Channel: <span className="font-mono">{status.config.channel}</span> ({status.config.github_repo})
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
          <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">
            {t("updaterLastChecked")}
          </div>
          <div className="mt-1.5 flex items-center gap-1.5 text-sm font-medium text-slate-800">
            <Clock className="w-4 h-4 text-slate-400 shrink-0" />
            <span className="truncate">
              {status.last_check_at ? formatDateTime(status.last_check_at) : t("updaterNeverChecked")}
            </span>
          </div>
          <div className="text-[11px] text-slate-500 mt-1">
            {status.config.auto_install
              ? `Auto-Install @ ${status.config.maintenance_window}`
              : status.config.enabled
              ? `Auto-Check / ${status.config.check_interval_hours}h`
              : "Manual only"}
          </div>
        </div>
      </div>

      {/* Live Progress Panel */}
      {(isRunning || reloadingPage) && (
        <div className="rounded-xl border border-sky-300 bg-sky-50/80 p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sky-950 font-semibold text-sm">
              <Loader2 className="w-4 h-4 text-sky-600 animate-spin" />
              <span>{t("updaterProgressTitle")}</span>
            </div>
            <span className="text-xs font-mono font-bold text-sky-800">
              {reloadingPage ? "100%" : `${status.job.progress}%`}
            </span>
          </div>

          <div className="w-full h-2.5 rounded-full bg-sky-200/80 overflow-hidden">
            <div
              className="h-full bg-sky-600 transition-all duration-500 rounded-full"
              style={{ width: `${reloadingPage ? 100 : Math.max(8, status.job.progress)}%` }}
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-sky-900">
            <span>
              {reloadingPage
                ? t("updaterReloadingSoon")
                : waitingReconnect
                ? t("updaterRestartingWait")
                : `${phaseLabel(status.job.phase)} — ${status.job.message}`}
            </span>
            {reloadingPage && (
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="px-3 py-1 rounded-lg bg-sky-600 text-white font-semibold hover:bg-sky-700 cursor-pointer"
              >
                {t("updaterReloadNow")}
              </button>
            )}
          </div>
        </div>
      )}

      {/* Previous Job Error / Auto-Rollback Notice */}
      {!isRunning && status.job.state === "rolled_back" && (
        <div className="flex items-start gap-2.5 px-4 py-3 rounded-xl bg-amber-50 border border-amber-300 text-amber-950 text-xs sm:text-sm">
          <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <p className="font-semibold">{t("updaterRolledBackTitle")}</p>
            <p className="mt-0.5 text-amber-900">{status.job.error || status.job.message}</p>
          </div>
        </div>
      )}

      {!isRunning && status.job.state === "failed" && (
        <div className="flex items-start gap-2.5 px-4 py-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-900 text-xs sm:text-sm">
          <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <p className="font-semibold">{t("updaterFailedTitle")}</p>
            <p className="mt-0.5">{status.job.error || status.job.message}</p>
          </div>
        </div>
      )}

      {status.last_check_error && (
        <div className="px-4 py-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs">
          {status.last_check_error}
        </div>
      )}

      {status.check_note && (
        <div className="px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs">
          {status.check_note}
        </div>
      )}

      {/* Available Update Callout */}
      {status.update_available && status.latest && !isRunning && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <ArrowUpCircle className="w-5 h-5 text-emerald-600 shrink-0" />
              <div>
                <div className="font-bold text-emerald-950 text-sm">
                  v{status.current.version.replace(/^v/, "")} →{" "}
                  {status.latest.channel === "release"
                    ? `v${status.latest.version.replace(/^v/, "")}`
                    : status.latest.version}
                </div>
                {status.latest.published_at && (
                  <div className="text-[11px] text-emerald-800">
                    {formatDateTime(status.latest.published_at)}
                  </div>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2">
              {status.latest.html_url && (
                <a
                  href={status.latest.html_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 px-3 py-2 rounded-xl border border-emerald-300 bg-white text-emerald-800 hover:bg-emerald-50 text-xs font-semibold"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  {t("updaterViewOnGithub")}
                </a>
              )}
              <button
                type="button"
                disabled={!isAdmin || startingJob || !status.updater_ready}
                onClick={() => setConfirmUpdateOpen(true)}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs sm:text-sm font-semibold disabled:opacity-50 cursor-pointer"
              >
                <DownloadCloud className="w-4 h-4" />
                {startingJob ? t("updaterUpdating") : t("updaterApplyNow")}
              </button>
            </div>
          </div>

          {status.latest.release_notes && (
            <div className="pt-2 border-t border-emerald-200/80">
              <div className="text-[11px] font-semibold text-emerald-900 mb-1">
                {t("updaterReleaseNotes")}
              </div>
              <pre className="text-xs text-slate-700 whitespace-pre-wrap font-sans bg-white/80 rounded-lg p-3 border border-emerald-100 max-h-44 overflow-y-auto">
                {status.latest.release_notes}
              </pre>
            </div>
          )}
        </div>
      )}

      {/* Auto-Update Schedule & Channel Configuration */}
      <form onSubmit={handleSaveConfig} className="pt-5 border-t border-slate-100 space-y-4">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-slate-600" />
          <h3 className="text-sm font-bold text-slate-900">{t("updaterScheduleTitle")}</h3>
        </div>

        <div className="space-y-3">
          <label className="flex items-start gap-2.5 cursor-pointer">
            <input
              type="checkbox"
              checked={cfg.enabled}
              disabled={!isAdmin}
              onChange={(e) => setCfg({ ...cfg, enabled: e.target.checked })}
              className="mt-0.5 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
            />
            <span className="text-xs sm:text-sm font-medium text-slate-800">
              {t("updaterAutoCheckLabel")}
            </span>
          </label>

          <label className="flex items-start gap-2.5 cursor-pointer">
            <input
              type="checkbox"
              checked={cfg.auto_install}
              disabled={!isAdmin || !cfg.enabled}
              onChange={(e) => setCfg({ ...cfg, auto_install: e.target.checked })}
              className="mt-0.5 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
            />
            <div>
              <div className="text-xs sm:text-sm font-medium text-slate-800">
                {t("updaterAutoInstallLabel")}
              </div>
              <div className="text-[11px] text-slate-500">{t("updaterAutoInstallDesc")}</div>
            </div>
          </label>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("updaterCheckIntervalLabel")}
            </label>
            <select
              value={cfg.check_interval_hours}
              disabled={!isAdmin || !cfg.enabled}
              onChange={(e) => setCfg({ ...cfg, check_interval_hours: Number(e.target.value) })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs sm:text-sm bg-white disabled:bg-slate-50"
            >
              <option value={1}>{t("updaterInterval1h")}</option>
              <option value={6}>{t("updaterInterval6h")}</option>
              <option value={12}>{t("updaterInterval12h")}</option>
              <option value={24}>{t("updaterInterval24h")}</option>
              <option value={168}>{t("updaterInterval168h")}</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("updaterMaintenanceWindowLabel")}
            </label>
            <input
              type="time"
              value={cfg.maintenance_window}
              disabled={!isAdmin || !cfg.auto_install}
              onChange={(e) => setCfg({ ...cfg, maintenance_window: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs sm:text-sm font-mono bg-white disabled:bg-slate-50"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("updaterChannelLabel")}
            </label>
            <select
              value={cfg.channel}
              disabled={!isAdmin}
              onChange={(e) =>
                setCfg({ ...cfg, channel: e.target.value as UpdaterConfig["channel"] })
              }
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs sm:text-sm bg-white disabled:bg-slate-50"
            >
              <option value="release">{t("updaterChannelRelease")}</option>
              <option value="branch">{t("updaterChannelBranch")}</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {cfg.channel === "branch" ? t("updaterBranchLabel") : t("updaterRepoLabel")}
            </label>
            {cfg.channel === "branch" ? (
              <input
                type="text"
                value={cfg.branch}
                disabled={!isAdmin}
                onChange={(e) => setCfg({ ...cfg, branch: e.target.value })}
                placeholder="main"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs sm:text-sm font-mono disabled:bg-slate-50"
              />
            ) : (
              <input
                type="text"
                value={cfg.github_repo}
                disabled={!isAdmin}
                onChange={(e) => setCfg({ ...cfg, github_repo: e.target.value })}
                placeholder="CytronTH/iriv-manager"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs sm:text-sm font-mono disabled:bg-slate-50"
              />
            )}
          </div>
        </div>

        {cfg.channel === "branch" && (
          <div className="max-w-sm">
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              {t("updaterRepoLabel")}
            </label>
            <input
              type="text"
              value={cfg.github_repo}
              disabled={!isAdmin}
              onChange={(e) => setCfg({ ...cfg, github_repo: e.target.value })}
              placeholder="CytronTH/iriv-manager"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs sm:text-sm font-mono disabled:bg-slate-50"
            />
          </div>
        )}

        {isAdmin && (
          <button
            type="submit"
            disabled={savingCfg || isRunning}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs sm:text-sm font-semibold disabled:opacity-50 cursor-pointer"
          >
            <Save className="w-4 h-4" />
            {savingCfg ? t("saving") : t("updaterSaveConfig")}
          </button>
        )}
      </form>

      {/* Backups & Rollback */}
      <div className="pt-5 border-t border-slate-100 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <History className="w-4 h-4 text-slate-600" />
            <h3 className="text-sm font-bold text-slate-900">{t("updaterBackupsTitle")}</h3>
          </div>
          <button
            type="button"
            onClick={() => setShowLogs((v) => !v)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <Terminal className="w-3.5 h-3.5" />
            {showLogs ? t("updaterHideLogs") : t("updaterShowLogs")}
          </button>
        </div>

        {status.backups.length === 0 ? (
          <p className="text-xs text-slate-500">{t("updaterNoBackups")}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500 border-b border-slate-100">
                  <th className="py-2 pr-3">Version</th>
                  <th className="py-2 pr-3">Backup ID</th>
                  <th className="py-2 pr-3">Created</th>
                  <th className="py-2 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {status.backups.map((b) => (
                  <tr key={b.id}>
                    <td className="py-2 pr-3 font-mono font-semibold text-slate-900">
                      v{b.version.replace(/^v/, "")}
                      {b.commit_short && (
                        <span className="ml-1.5 text-[11px] font-normal text-slate-500">
                          ({b.commit_short})
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-3 font-mono text-slate-600">{b.id}</td>
                    <td className="py-2 pr-3 text-slate-600">{formatDateTime(b.created_at)}</td>
                    <td className="py-2 text-right">
                      <button
                        type="button"
                        disabled={!isAdmin || isRunning || startingJob || !status.updater_ready}
                        onClick={() => {
                          setRollbackTarget(b);
                          setRollbackRestoreDb(false);
                        }}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 font-semibold disabled:opacity-40 cursor-pointer"
                      >
                        <RotateCcw className="w-3 h-3" />
                        {t("updaterRollbackBtn")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {showLogs && (
          <div className="mt-3 rounded-xl bg-slate-950 text-slate-200 p-3.5 space-y-2">
            <div className="flex items-center justify-between text-[11px] text-slate-400">
              <span className="font-semibold">{t("updaterLogsTitle")}</span>
              <button
                type="button"
                onClick={loadLogs}
                className="inline-flex items-center gap-1 text-slate-300 hover:text-white cursor-pointer"
              >
                <RefreshCw className="w-3 h-3" />
                Refresh
              </button>
            </div>
            <pre className="text-[11px] font-mono leading-relaxed whitespace-pre-wrap max-h-56 overflow-y-auto text-emerald-200/90">
              {logs.length > 0 ? logs.join("\n") : "(No updater logs yet)"}
            </pre>
          </div>
        )}
      </div>

      {/* Confirm Update Modal */}
      {confirmUpdateOpen && status.latest && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60">
          <div className="bg-white rounded-2xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-slate-900">{t("updaterConfirmTitle")}</h3>
              <button
                type="button"
                onClick={() => setConfirmUpdateOpen(false)}
                className="p-1 text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="px-3.5 py-2.5 rounded-xl bg-slate-50 border border-slate-200 font-mono text-sm font-semibold text-slate-900 text-center">
              v{status.current.version.replace(/^v/, "")} →{" "}
              {status.latest.channel === "release"
                ? `v${status.latest.version.replace(/^v/, "")}`
                : status.latest.version}
            </div>

            <p className="text-xs text-slate-600 leading-relaxed">{t("updaterConfirmBody")}</p>

            {isQuickTunnelActive && (
              <div className="flex items-start gap-2.5 p-3 rounded-xl bg-amber-50 border border-amber-300 text-amber-950 text-xs">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-bold">{t("updaterQuickTunnelWarnTitle")}</p>
                  <p className="mt-0.5 text-amber-900">{t("updaterQuickTunnelWarnBody")}</p>
                </div>
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setConfirmUpdateOpen(false)}
                className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                {t("cancel")}
              </button>
              <button
                type="button"
                onClick={handleStartUpdate}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
              >
                <DownloadCloud className="w-4 h-4" />
                {t("updaterConfirmBtn")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirm Rollback Modal */}
      {rollbackTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60">
          <div className="bg-white rounded-2xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-slate-900">{t("updaterRollbackConfirmTitle")}</h3>
              <button
                type="button"
                onClick={() => setRollbackTarget(null)}
                className="p-1 text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="px-3.5 py-2.5 rounded-xl bg-amber-50 border border-amber-200 font-mono text-sm font-semibold text-amber-950 text-center">
              v{status.current.version.replace(/^v/, "")} → v{rollbackTarget.version.replace(/^v/, "")}
            </div>

            <p className="text-xs text-slate-600 leading-relaxed">{t("updaterRollbackConfirmBody")}</p>

            {rollbackTarget.has_db_backup !== false && (
              <label className="flex items-start gap-2.5 cursor-pointer text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={rollbackRestoreDb}
                  onChange={(e) => setRollbackRestoreDb(e.target.checked)}
                  className="mt-0.5 rounded border-slate-300 text-amber-600 focus:ring-amber-500"
                />
                <span>{t("updaterRollbackRestoreDb")}</span>
              </label>
            )}

            {isQuickTunnelActive && (
              <div className="flex items-start gap-2.5 p-3 rounded-xl bg-amber-50 border border-amber-300 text-amber-950 text-xs">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-bold">{t("updaterQuickTunnelWarnTitle")}</p>
                  <p className="mt-0.5 text-amber-900">{t("updaterQuickTunnelWarnBody")}</p>
                </div>
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setRollbackTarget(null)}
                className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                {t("cancel")}
              </button>
              <button
                type="button"
                onClick={handleStartRollback}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold cursor-pointer"
              >
                <RotateCcw className="w-4 h-4" />
                {t("updaterRollbackBtn")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
