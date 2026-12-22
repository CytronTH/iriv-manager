import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ScrollText,
  Play,
  Square,
  RotateCw,
  RefreshCw,
  Download,
  Pin,
  Trash2,
  Container,
  Radio,
  Search,
  X,
  FileText,
} from "lucide-react";
import {
  api,
  type DockerOverview,
  type JournalLogEntry,
  type SystemdUnitInfo,
  type UserInfo,
} from "../api/client";
import { useI18n } from "../i18n";

export const ServicesLogsPage: React.FC<{
  user: UserInfo;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ user, notify }) => {
  const { t } = useI18n();
  const isAdmin = user.role === "admin";
  const [tab, setTab] = useState<"systemd" | "logs" | "docker">("systemd");

  // Systemd
  const [units, setUnits] = useState<SystemdUnitInfo[]>([]);
  const [pinInput, setPinInput] = useState("");
  const [busy, setBusy] = useState(false);

  // Logs
  const [logUnit, setLogUnit] = useState("all");
  const [logPriority, setLogPriority] = useState("all");
  const [logSearch, setLogSearch] = useState("");
  const [logEntries, setLogEntries] = useState<JournalLogEntry[]>([]);
  const [streaming, setStreaming] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);

  // Docker
  const [docker, setDocker] = useState<DockerOverview>({ available: false, version: "", containers: [] });
  const [dockerLogModal, setDockerLogModal] = useState<{ name: string; logs: string } | null>(null);

  const loadUnitsAndDocker = useCallback(async () => {
    try {
      const [uRes, dRes] = await Promise.all([api.listSystemdUnits(), api.getDockerOverview()]);
      setUnits(uRes.units);
      setDocker(dRes);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load services");
    }
  }, [notify]);

  const loadLogs = useCallback(async () => {
    try {
      const res = await api.getSystemLogs({
        unit: logUnit,
        priority: logPriority,
        lines: 200,
        search: logSearch,
      });
      setLogEntries(res.entries);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load system logs");
    }
  }, [logUnit, logPriority, logSearch, notify]);

  useEffect(() => {
    loadUnitsAndDocker();
  }, [loadUnitsAndDocker]);

  useEffect(() => {
    if (tab === "logs") {
      loadLogs();
    }
  }, [tab, loadLogs]);

  // Cleanup WebSocket on unmount or stream stop
  useEffect(() => {
    if (!streaming) {
      wsRef.current?.close();
      wsRef.current = null;
      return;
    }
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${window.location.host}/api/services/logs/ws?unit=${encodeURIComponent(logUnit)}`);
    wsRef.current = ws;
    ws.onmessage = (evt) => {
      try {
        const entry = JSON.parse(evt.data) as JournalLogEntry;
        setLogEntries((prev) => [...prev.slice(-299), entry]);
      } catch {
        // ignore
      }
    };
    ws.onclose = () => setStreaming(false);
    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [streaming, logUnit]);

  const handleControlUnit = async (unit: string, action: "start" | "stop" | "restart") => {
    if (!isAdmin) return;
    if (unit === "iriv-manager.service" && action === "restart") {
      if (!window.confirm(t("svcConfirmRestartSelf"))) return;
    } else if (action === "stop" || action === "restart") {
      if (!window.confirm(`Confirm ${action.toUpperCase()} ${unit}?`)) return;
    }
    setBusy(true);
    try {
      const res = await api.controlSystemdUnit(unit, action);
      notify(res.ok ? "success" : "error", res.message);
      await loadUnitsAndDocker();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Service action failed");
    } finally {
      setBusy(false);
    }
  };

  const handlePinUnit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin || !pinInput.trim()) return;
    setBusy(true);
    try {
      const res = await api.pinSystemdUnit(pinInput.trim());
      notify("success", res.message);
      setPinInput("");
      await loadUnitsAndDocker();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to pin unit");
    } finally {
      setBusy(false);
    }
  };

  const handleUnpinUnit = async (unit: string) => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.unpinSystemdUnit(unit);
      notify("success", res.message);
      await loadUnitsAndDocker();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Unpin failed");
    } finally {
      setBusy(false);
    }
  };

  const handleDockerAction = async (cid: string, action: "start" | "stop" | "restart") => {
    if (!isAdmin) return;
    if ((action === "stop" || action === "restart") && !window.confirm(`Confirm docker ${action} ${cid}?`)) return;
    setBusy(true);
    try {
      const res = await api.controlDockerContainer(cid, action);
      notify(res.ok ? "success" : "error", res.message);
      await loadUnitsAndDocker();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Docker action failed");
    } finally {
      setBusy(false);
    }
  };

  const handleViewDockerLogs = async (cid: string, name: string) => {
    try {
      const res = await api.getDockerContainerLogs(cid, 250);
      setDockerLogModal({ name: res.name || name, logs: res.logs || "(empty)" });
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to read container logs");
    }
  };

  return (
    <div className="space-y-6">
      {/* Header & Tabs */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-xl bg-slate-900 text-sky-400 flex items-center justify-center shrink-0">
              <ScrollText className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900">{t("svcTitle")}</h2>
              <p className="text-xs text-slate-500 mt-0.5">{t("svcSubtitle")}</p>
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setTab("systemd")}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer ${
                tab === "systemd" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              <ScrollText className="w-3.5 h-3.5" />
              {t("svcTabUnits")} ({units.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("logs")}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer ${
                tab === "logs" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              <FileText className="w-3.5 h-3.5" />
              {t("svcTabLogs")}
            </button>
            {docker.available && (
              <button
                type="button"
                onClick={() => setTab("docker")}
                className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer ${
                  tab === "docker" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                <Container className="w-3.5 h-3.5" />
                Docker ({docker.containers.length})
              </button>
            )}
          </div>
        </div>
      </div>

      {/* TAB 1: SYSTEMD SERVICES */}
      {tab === "systemd" && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {isAdmin ? (
              <form onSubmit={handlePinUnit} className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={pinInput}
                  onChange={(e) => setPinInput(e.target.value)}
                  placeholder="my-python-app.service"
                  className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-mono w-56"
                />
                <button
                  type="submit"
                  disabled={busy || !pinInput.trim()}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  <Pin className="w-3.5 h-3.5" />
                  {t("svcPinBtn")}
                </button>
              </form>
            ) : (
              <span className="text-xs text-slate-500">{t("svcReadOnlySupport")}</span>
            )}
            <button
              type="button"
              onClick={loadUnitsAndDocker}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              {t("refresh")}
            </button>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500 border-b border-slate-100">
                  <th className="py-2 pr-3">Service Unit</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">PID / RAM</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {units.map((u) => {
                  const active = u.active_state === "active";
                  return (
                    <tr key={u.unit}>
                      <td className="py-2.5 pr-3">
                        <div className="font-mono font-bold text-slate-900">{u.unit}</div>
                        <div className="text-[11px] text-slate-500">{u.description}</div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-semibold uppercase ${
                            active ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          <span className={`w-1.5 h-1.5 rounded-full ${active ? "bg-emerald-500" : "bg-slate-400"}`} />
                          {u.active_state} ({u.sub_state})
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-slate-600">
                        {u.pid ? `PID ${u.pid}` : "--"}
                        {u.memory_mb != null ? ` • ${u.memory_mb} MB` : ""}
                      </td>
                      <td className="py-2.5 text-right whitespace-nowrap space-x-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            setLogUnit(u.unit);
                            setTab("logs");
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                        >
                          Logs
                        </button>
                        {isAdmin && (
                          <>
                            {!active && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleControlUnit(u.unit, "start")}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold cursor-pointer"
                              >
                                <Play className="w-3 h-3" />
                                Start
                              </button>
                            )}
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleControlUnit(u.unit, "restart")}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-sky-600 hover:bg-sky-700 text-white font-semibold cursor-pointer"
                            >
                              <RotateCw className="w-3 h-3" />
                              Restart
                            </button>
                            {active && !u.protected && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleControlUnit(u.unit, "stop")}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-semibold cursor-pointer"
                              >
                                <Square className="w-3 h-3" />
                                Stop
                              </button>
                            )}
                            {u.pinned && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleUnpinUnit(u.unit)}
                                title="Unpin service"
                                className="inline-flex items-center p-1.5 rounded-lg bg-slate-100 hover:bg-rose-100 text-slate-500 hover:text-rose-700 cursor-pointer"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 2: LIVE SYSTEM LOGS (journalctl) */}
      {tab === "logs" && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={logUnit}
              onChange={(e) => setLogUnit(e.target.value)}
              className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-mono bg-white"
            >
              <option value="all">All System Units</option>
              {units.map((u) => (
                <option key={u.unit} value={u.unit}>
                  {u.unit}
                </option>
              ))}
            </select>

            <select
              value={logPriority}
              onChange={(e) => setLogPriority(e.target.value)}
              className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
            >
              <option value="all">All Priorities</option>
              <option value="error">ERROR & Above</option>
              <option value="warn">WARN & Above</option>
              <option value="notice">NOTICE & Above</option>
              <option value="info">INFO & Above</option>
            </select>

            <div className="relative flex-1 min-w-[160px]">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-2" />
              <input
                type="text"
                value={logSearch}
                onChange={(e) => setLogSearch(e.target.value)}
                placeholder="Filter messages..."
                className="w-full pl-8 pr-3 py-1.5 rounded-xl border border-slate-300 text-xs"
              />
            </div>

            <button
              type="button"
              onClick={() => setStreaming((s) => !s)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer ${
                streaming ? "bg-emerald-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              <Radio className={`w-3.5 h-3.5 ${streaming ? "animate-pulse" : ""}`} />
              {streaming ? t("svcLiveOn") : t("svcLiveOff")}
            </button>

            <button
              type="button"
              onClick={loadLogs}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              {t("refresh")}
            </button>

            <a
              href={`/api/services/logs/download?unit=${encodeURIComponent(logUnit)}&priority=${encodeURIComponent(logPriority)}&search=${encodeURIComponent(logSearch)}`}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold"
            >
              <Download className="w-3.5 h-3.5" />
              .log
            </a>
          </div>

          <div className="bg-slate-950 text-slate-100 rounded-xl p-4 font-mono text-[11px] leading-relaxed h-[420px] overflow-y-auto space-y-1">
            {logEntries.map((entry, idx) => (
              <div key={`${entry.timestamp}-${idx}`} className="flex gap-2">
                <span className="text-slate-500 shrink-0">
                  {new Date(entry.timestamp).toLocaleTimeString()}
                </span>
                <span
                  className={`shrink-0 font-bold ${
                    entry.priority === "ERROR" || entry.priority === "CRIT"
                      ? "text-rose-400"
                      : entry.priority === "WARN"
                      ? "text-amber-400"
                      : "text-emerald-400"
                  }`}
                >
                  [{entry.priority}]
                </span>
                <span className="text-sky-400 shrink-0">{entry.unit}</span>
                <span className="text-slate-200 break-all">{entry.message}</span>
              </div>
            ))}
            {logEntries.length === 0 && <div className="text-slate-500 text-center py-12">No log lines match filter.</div>}
          </div>
        </div>
      )}

      {/* TAB 3: DOCKER CONTAINERS (Auto-detected) */}
      {tab === "docker" && docker.available && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-mono text-slate-600">
              Docker Engine: <strong className="text-slate-900">{docker.version}</strong>
            </span>
            <button
              type="button"
              onClick={loadUnitsAndDocker}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              {t("refresh")}
            </button>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500 border-b border-slate-100">
                  <th className="py-2 pr-3">Container</th>
                  <th className="py-2 pr-3">State</th>
                  <th className="py-2 pr-3">CPU / RAM</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {docker.containers.map((c) => {
                  const running = c.state === "running";
                  return (
                    <tr key={c.id}>
                      <td className="py-2.5 pr-3">
                        <div className="font-mono font-bold text-slate-900">{c.name}</div>
                        <div className="text-[11px] font-mono text-slate-500">{c.image}</div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-semibold uppercase ${
                            running ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {c.state}
                        </span>
                        <div className="text-[10px] text-slate-400 mt-0.5">{c.status}</div>
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-slate-600">
                        {c.cpu_percent} • {c.mem_usage}
                      </td>
                      <td className="py-2.5 text-right whitespace-nowrap space-x-1.5">
                        <button
                          type="button"
                          onClick={() => handleViewDockerLogs(c.id, c.name)}
                          className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                        >
                          Logs
                        </button>
                        {isAdmin && (
                          <>
                            {!running && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleDockerAction(c.id, "start")}
                                className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold cursor-pointer"
                              >
                                Start
                              </button>
                            )}
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleDockerAction(c.id, "restart")}
                              className="px-2.5 py-1 rounded-lg bg-sky-600 hover:bg-sky-700 text-white font-semibold cursor-pointer"
                            >
                              Restart
                            </button>
                            {running && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleDockerAction(c.id, "stop")}
                                className="px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-semibold cursor-pointer"
                              >
                                Stop
                              </button>
                            )}
                          </>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Docker Logs Modal */}
      {dockerLogModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl border border-slate-200 max-w-3xl w-full p-5 space-y-3 shadow-xl">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-slate-900 text-sm font-mono">Docker Logs: {dockerLogModal.name}</h3>
              <button
                type="button"
                onClick={() => setDockerLogModal(null)}
                className="p-1 text-slate-500 hover:text-slate-900 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <pre className="bg-slate-950 text-slate-100 rounded-xl p-4 text-[11px] font-mono overflow-auto max-h-[65vh] whitespace-pre-wrap">
              {dockerLogModal.logs}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
};
