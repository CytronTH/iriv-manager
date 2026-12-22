import React, { useCallback, useEffect, useState } from "react";
import {
  BellRing,
  Plus,
  Send,
  Trash2,
  Pencil,
  RefreshCw,
  MessageSquare,
  ListChecks,
  CheckCircle2,
  XCircle,
  Clock,
  Save,
  Shield,
  FlaskConical,
} from "lucide-react";
import {
  api,
  type NotificationChannel,
  type NotificationChannelType,
  type NotificationQueueItem,
  type SmsMessageItem,
  type SmsRemoteConfig,
  type UserInfo,
} from "../api/client";
import { useI18n } from "../i18n";

const CHANNEL_TYPES: { id: NotificationChannelType; label: string; badge: string }[] = [
  { id: "telegram", label: "Telegram Bot", badge: "bg-sky-100 text-sky-800" },
  { id: "line", label: "LINE Messaging API", badge: "bg-emerald-100 text-emerald-800" },
  { id: "webhook", label: "Generic Webhook", badge: "bg-indigo-100 text-indigo-800" },
  { id: "mqtt", label: "MQTT Broker", badge: "bg-violet-100 text-violet-800" },
  { id: "smtp", label: "Email (SMTP)", badge: "bg-amber-100 text-amber-800" },
  { id: "sms", label: "4G SMS Alert", badge: "bg-rose-100 text-rose-800" },
];

function defaultConfigFor(type: NotificationChannelType): Record<string, unknown> {
  switch (type) {
    case "telegram":
      return { bot_token: "", chat_id: "" };
    case "line":
      return { channel_access_token: "", to: "" };
    case "webhook":
      return { url: "", method: "POST", auth_header: "", body_template: "" };
    case "mqtt":
      return { broker: "", port: 1883, topic: "iriv/alerts", username: "", password: "", use_tls: false, qos: 1, retain: false };
    case "smtp":
      return { host: "", port: 587, use_tls: true, use_ssl: false, username: "", password: "", from_email: "", to_emails: "" };
    case "sms":
      return { recipients: "" };
  }
}

export const NotificationsPage: React.FC<{
  user: UserInfo;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ user, notify }) => {
  const { t } = useI18n();
  const isAdmin = user.role === "admin";
  const [tab, setTab] = useState<"channels" | "sms" | "queue">("channels");

  // Channels
  const [channels, setChannels] = useState<NotificationChannel[]>([]);
  const [editingId, setEditingId] = useState<number | "new" | null>(null);
  const [draftName, setDraftName] = useState("");
  const [draftType, setDraftType] = useState<NotificationChannelType>("telegram");
  const [draftEnabled, setDraftEnabled] = useState(true);
  const [draftMinSev, setDraftMinSev] = useState<"info" | "warning" | "critical">("warning");
  const [draftEvents, setDraftEvents] = useState<string[]>(["alarm", "watchdog"]);
  const [draftConfig, setDraftConfig] = useState<Record<string, unknown>>(defaultConfigFor("telegram"));
  const [busy, setBusy] = useState(false);

  // SMS
  const [smsCfg, setSmsCfg] = useState<SmsRemoteConfig | null>(null);
  const [smsMode, setSmsMode] = useState<"hardware" | "mock">("mock");
  const [whitelistText, setWhitelistText] = useState("");
  const [smsMessages, setSmsMessages] = useState<SmsMessageItem[]>([]);
  const [sendPhone, setSendPhone] = useState("");
  const [sendMsg, setSendMsg] = useState("");
  const [simPhone, setSimPhone] = useState("+66812345678");
  const [simMsg, setSimMsg] = useState("STATUS");

  // Queue
  const [queueItems, setQueueItems] = useState<NotificationQueueItem[]>([]);
  const [queueFilter, setQueueFilter] = useState("all");

  const loadAll = useCallback(async () => {
    try {
      const [chRes, qRes, smsCfgRes, smsMsgRes] = await Promise.all([
        api.listNotificationChannels(),
        api.listNotificationQueue(queueFilter, 100),
        api.getSmsConfig(),
        api.listSmsMessages(100),
      ]);
      setChannels(chRes.channels);
      setQueueItems(qRes.items);
      setSmsCfg(smsCfgRes.config);
      setSmsMode(smsCfgRes.mode);
      setWhitelistText((smsCfgRes.config.whitelist || []).join("\n"));
      setSmsMessages(smsMsgRes.messages);
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load notifications");
    }
  }, [queueFilter, notify]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const openNewChannel = () => {
    setEditingId("new");
    setDraftName("Operations Alert");
    setDraftType("telegram");
    setDraftEnabled(true);
    setDraftMinSev("warning");
    setDraftEvents(["alarm", "watchdog"]);
    setDraftConfig(defaultConfigFor("telegram"));
  };

  const openEditChannel = (ch: NotificationChannel) => {
    setEditingId(ch.id);
    setDraftName(ch.name);
    setDraftType(ch.channel_type);
    setDraftEnabled(ch.enabled);
    setDraftMinSev(ch.min_severity);
    setDraftEvents(ch.events || ["alarm", "watchdog"]);
    const cfg = { ...defaultConfigFor(ch.channel_type), ...(ch.config || {}) };
    if (ch.channel_type === "sms" && Array.isArray(cfg.recipients)) {
      cfg.recipients = (cfg.recipients as string[]).join(", ");
    }
    setDraftConfig(cfg);
  };

  const handleSaveChannel = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin || editingId === null) return;
    setBusy(true);
    try {
      const cfgToSave = { ...draftConfig };
      if (draftType === "sms" && typeof cfgToSave.recipients === "string") {
        cfgToSave.recipients = cfgToSave.recipients
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
      }
      const payload = {
        name: draftName.trim(),
        channel_type: draftType,
        enabled: draftEnabled,
        min_severity: draftMinSev,
        events: draftEvents,
        config: cfgToSave,
      };
      if (editingId === "new") {
        await api.createNotificationChannel(payload);
        notify("success", t("notifChannelCreated"));
      } else {
        await api.updateNotificationChannel(editingId, payload);
        notify("success", t("notifChannelUpdated"));
      }
      setEditingId(null);
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Save channel failed");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteChannel = async (id: number) => {
    if (!isAdmin || !window.confirm(t("notifConfirmDelete"))) return;
    setBusy(true);
    try {
      await api.deleteNotificationChannel(id);
      notify("success", t("notifChannelDeleted"));
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Delete failed");
    } finally {
      setBusy(false);
    }
  };

  const handleTestChannel = async (id: number) => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.testNotificationChannel(id);
      notify(res.ok ? "success" : "error", res.message);
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Test failed");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveSmsCfg = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin || !smsCfg) return;
    setBusy(true);
    try {
      const wl = whitelistText
        .split(/[\n,]/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await api.updateSmsConfig({ ...smsCfg, whitelist: wl });
      notify("success", res.message);
      setSmsCfg(res.data.config);
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to save SMS config");
    } finally {
      setBusy(false);
    }
  };

  const handleSendSms = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin || !sendPhone.trim() || !sendMsg.trim()) return;
    setBusy(true);
    try {
      const res = await api.sendSms(sendPhone.trim(), sendMsg.trim());
      notify(res.ok ? "success" : "error", res.message);
      if (res.ok) setSendMsg("");
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "SMS send failed");
    } finally {
      setBusy(false);
    }
  };

  const handleSimulateInbound = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.simulateInboundSms(simPhone.trim(), simMsg.trim());
      const first = res.data.results[0];
      notify("success", first ? `CMD: ${first.command} → ${first.reply || "(no reply)"}` : res.message);
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Simulation failed");
    } finally {
      setBusy(false);
    }
  };

  const handleRetryQueue = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.retryNotificationQueue();
      notify("success", res.message);
      await loadAll();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Retry failed");
    } finally {
      setBusy(false);
    }
  };

  const toggleEvent = (ev: string) => {
    setDraftEvents((prev) => (prev.includes(ev) ? prev.filter((x) => x !== ev) : [...prev, ev]));
  };

  return (
    <div className="space-y-6">
      {/* Header & Tabs */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-600 flex items-center justify-center shrink-0">
              <BellRing className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900">{t("notifTitle")}</h2>
              <p className="text-xs text-slate-500 mt-0.5">{t("notifSubtitle")}</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setTab("channels")}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer ${
                tab === "channels" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              <BellRing className="w-3.5 h-3.5" />
              {t("notifTabChannels")} ({channels.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("sms")}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer ${
                tab === "sms" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              <MessageSquare className="w-3.5 h-3.5" />
              {t("notifTabSms")}
            </button>
            <button
              type="button"
              onClick={() => setTab("queue")}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer ${
                tab === "queue" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              <ListChecks className="w-3.5 h-3.5" />
              {t("notifTabQueue")} ({queueItems.length})
            </button>
          </div>
        </div>
      </div>

      {/* TAB 1: CHANNELS */}
      {tab === "channels" && (
        <div className="space-y-5">
          <div className="flex items-center justify-between">
            <p className="text-xs text-slate-600">{t("notifChannelsHint")}</p>
            {isAdmin && (
              <button
                type="button"
                onClick={openNewChannel}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
              >
                <Plus className="w-4 h-4" />
                {t("notifAddChannelBtn")}
              </button>
            )}
          </div>

          {/* Editor Panel */}
          {editingId !== null && isAdmin && (
            <form
              onSubmit={handleSaveChannel}
              className="bg-white rounded-2xl border-2 border-emerald-300 p-5 shadow-xs space-y-4"
            >
              <h3 className="font-bold text-slate-900 text-sm">
                {editingId === "new" ? t("notifAddChannelBtn") : t("notifEditChannelTitle")}
              </h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">{t("notifNameLabel")}</label>
                  <input
                    type="text"
                    required
                    value={draftName}
                    onChange={(e) => setDraftName(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">{t("notifChannelType")}</label>
                  <select
                    value={draftType}
                    onChange={(e) => {
                      const next = e.target.value as NotificationChannelType;
                      setDraftType(next);
                      setDraftConfig(defaultConfigFor(next));
                    }}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    {CHANNEL_TYPES.map((ct) => (
                      <option key={ct.id} value={ct.id}>
                        {ct.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">{t("notifMinSeverity")}</label>
                  <select
                    value={draftMinSev}
                    onChange={(e) => setDraftMinSev(e.target.value as "info" | "warning" | "critical")}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="info">Info & All</option>
                    <option value="warning">Warning & Critical</option>
                    <option value="critical">Critical Only</option>
                  </select>
                </div>
                <div className="flex items-end gap-4 pb-2">
                  <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                    <input
                      type="checkbox"
                      checked={draftEnabled}
                      onChange={(e) => setDraftEnabled(e.target.checked)}
                    />
                    {t("enabled")}
                  </label>
                  <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={draftEvents.includes("alarm")}
                      onChange={() => toggleEvent("alarm")}
                    />
                    Alarms
                  </label>
                  <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={draftEvents.includes("watchdog")}
                      onChange={() => toggleEvent("watchdog")}
                    />
                    Watchdog
                  </label>
                </div>
              </div>

              {/* Channel-specific fields */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 pt-2 border-t border-slate-100">
                {draftType === "telegram" && (
                  <>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Bot Token</label>
                      <input
                        type="text"
                        required
                        value={String(draftConfig.bot_token || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, bot_token: e.target.value })}
                        placeholder="123456:ABC-DEF..."
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Chat ID / Group ID</label>
                      <input
                        type="text"
                        required
                        value={String(draftConfig.chat_id || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, chat_id: e.target.value })}
                        placeholder="-1001234567890"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                  </>
                )}

                {draftType === "line" && (
                  <>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Channel Access Token</label>
                      <input
                        type="text"
                        required
                        value={String(draftConfig.channel_access_token || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, channel_access_token: e.target.value })}
                        placeholder="LINE Messaging API long-lived token"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Target User / Group ID (to)</label>
                      <input
                        type="text"
                        required
                        value={String(draftConfig.to || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, to: e.target.value })}
                        placeholder="Uxxxx or Cxxxx"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                  </>
                )}

                {draftType === "webhook" && (
                  <>
                    <div className="sm:col-span-2">
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Webhook URL</label>
                      <input
                        type="url"
                        required
                        value={String(draftConfig.url || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, url: e.target.value })}
                        placeholder="https://discord.com/api/webhooks/..."
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Authorization Header (Optional)</label>
                      <input
                        type="text"
                        value={String(draftConfig.auth_header || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, auth_header: e.target.value })}
                        placeholder="Bearer token..."
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                  </>
                )}

                {draftType === "mqtt" && (
                  <>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Broker Host</label>
                      <input
                        type="text"
                        required
                        value={String(draftConfig.broker || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, broker: e.target.value })}
                        placeholder="192.168.1.50 or broker.emqx.io"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Port</label>
                      <input
                        type="number"
                        value={Number(draftConfig.port || 1883)}
                        onChange={(e) => setDraftConfig({ ...draftConfig, port: Number(e.target.value) })}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Topic</label>
                      <input
                        type="text"
                        required
                        value={String(draftConfig.topic || "iriv/alerts")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, topic: e.target.value })}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Username</label>
                      <input
                        type="text"
                        value={String(draftConfig.username || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, username: e.target.value })}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Password</label>
                      <input
                        type="password"
                        value={String(draftConfig.password || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, password: e.target.value })}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div className="flex items-end gap-4 pb-2">
                      <label className="inline-flex items-center gap-1.5 text-xs">
                        <input
                          type="checkbox"
                          checked={Boolean(draftConfig.use_tls)}
                          onChange={(e) => setDraftConfig({ ...draftConfig, use_tls: e.target.checked })}
                        />
                        TLS
                      </label>
                      <label className="inline-flex items-center gap-1.5 text-xs">
                        <input
                          type="checkbox"
                          checked={Boolean(draftConfig.retain)}
                          onChange={(e) => setDraftConfig({ ...draftConfig, retain: e.target.checked })}
                        />
                        Retain
                      </label>
                    </div>
                  </>
                )}

                {draftType === "smtp" && (
                  <>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">SMTP Host</label>
                      <input
                        type="text"
                        required
                        value={String(draftConfig.host || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, host: e.target.value })}
                        placeholder="smtp.gmail.com"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Port</label>
                      <input
                        type="number"
                        value={Number(draftConfig.port || 587)}
                        onChange={(e) => setDraftConfig({ ...draftConfig, port: Number(e.target.value) })}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">From Email</label>
                      <input
                        type="email"
                        required
                        value={String(draftConfig.from_email || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, from_email: e.target.value })}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">To Emails (comma-separated)</label>
                      <input
                        type="text"
                        required
                        value={String(draftConfig.to_emails || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, to_emails: e.target.value })}
                        placeholder="ops@company.com, lead@company.com"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">SMTP Username</label>
                      <input
                        type="text"
                        value={String(draftConfig.username || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, username: e.target.value })}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">SMTP Password / App Pass</label>
                      <input
                        type="password"
                        value={String(draftConfig.password || "")}
                        onChange={(e) => setDraftConfig({ ...draftConfig, password: e.target.value })}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                      />
                    </div>
                  </>
                )}

                {draftType === "sms" && (
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Recipient Phone Numbers (comma-separated)
                    </label>
                    <input
                      type="text"
                      required
                      value={String(draftConfig.recipients || "")}
                      onChange={(e) => setDraftConfig({ ...draftConfig, recipients: e.target.value })}
                      placeholder="+66812345678, +66891112222"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                    />
                  </div>
                )}
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditingId(null)}
                  className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
                >
                  {t("cancel")}
                </button>
                <button
                  type="submit"
                  disabled={busy}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  <Save className="w-3.5 h-3.5" />
                  {t("save")}
                </button>
              </div>
            </form>
          )}

          {/* Channels Grid */}
          {channels.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-xs text-slate-500">
              {t("notifNoChannels")}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {channels.map((ch) => {
                const meta = CHANNEL_TYPES.find((c) => c.id === ch.channel_type);
                return (
                  <div
                    key={ch.id}
                    className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs flex flex-col justify-between gap-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-slate-900 text-sm">{ch.name}</span>
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${meta?.badge || "bg-slate-100 text-slate-700"}`}>
                            {meta?.label || ch.channel_type}
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-500 mt-1">
                          Events: <strong className="font-mono">{(ch.events || []).join(", ")}</strong> • Min:{" "}
                          <strong className="uppercase">{ch.min_severity}</strong>
                        </p>
                      </div>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                          ch.enabled ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-500"
                        }`}
                      >
                        {ch.enabled ? t("enabled") : t("disabled")}
                      </span>
                    </div>

                    {isAdmin && (
                      <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleTestChannel(ch.id)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-sky-50 hover:bg-sky-100 text-sky-700 text-xs font-semibold cursor-pointer"
                        >
                          <Send className="w-3 h-3" />
                          {t("notifTestBtn")}
                        </button>
                        <button
                          type="button"
                          onClick={() => openEditChannel(ch)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold cursor-pointer"
                        >
                          <Pencil className="w-3 h-3" />
                          {t("notifEditBtn")}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleDeleteChannel(ch.id)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 text-xs font-semibold ml-auto cursor-pointer"
                        >
                          <Trash2 className="w-3 h-3" />
                          {t("delete")}
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: 4G SMS & REMOTE COMMANDS */}
      {tab === "sms" && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            {/* Remote Command Config */}
            {smsCfg && (
              <form
                onSubmit={handleSaveSmsCfg}
                className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4"
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Shield className="w-4 h-4 text-emerald-600" />
                    <h3 className="font-bold text-slate-900 text-sm">{t("smsRemoteTitle")}</h3>
                  </div>
                  <label className="inline-flex items-center gap-1.5 text-xs font-semibold">
                    <input
                      type="checkbox"
                      disabled={!isAdmin}
                      checked={smsCfg.enabled}
                      onChange={(e) => setSmsCfg({ ...smsCfg, enabled: e.target.checked })}
                    />
                    {t("enabled")}
                  </label>
                </div>
                <p className="text-xs text-slate-500">{t("smsRemoteDesc")}</p>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {t("smsWhitelistLabel")}
                  </label>
                  <textarea
                    rows={3}
                    disabled={!isAdmin}
                    value={whitelistText}
                    onChange={(e) => setWhitelistText(e.target.value)}
                    placeholder="+66812345678&#10;0891112222"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">{t("smsPinLabel")}</label>
                    <input
                      type="text"
                      disabled={!isAdmin}
                      value={smsCfg.pin}
                      onChange={(e) => setSmsCfg({ ...smsCfg, pin: e.target.value })}
                      placeholder="Optional e.g. 4321"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Poll Interval (s)</label>
                    <input
                      type="number"
                      min={10}
                      max={300}
                      disabled={!isAdmin}
                      value={smsCfg.poll_interval_seconds}
                      onChange={(e) => setSmsCfg({ ...smsCfg, poll_interval_seconds: Number(e.target.value) })}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap gap-3 text-xs pt-1">
                  <label className="inline-flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      disabled={!isAdmin}
                      checked={smsCfg.allow_status}
                      onChange={(e) => setSmsCfg({ ...smsCfg, allow_status: e.target.checked })}
                    />
                    <code>STATUS</code>
                  </label>
                  <label className="inline-flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      disabled={!isAdmin}
                      checked={smsCfg.allow_reboot}
                      onChange={(e) => setSmsCfg({ ...smsCfg, allow_reboot: e.target.checked })}
                    />
                    <code>REBOOT</code>
                  </label>
                  <label className="inline-flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      disabled={!isAdmin}
                      checked={smsCfg.allow_4g_reset}
                      onChange={(e) => setSmsCfg({ ...smsCfg, allow_4g_reset: e.target.checked })}
                    />
                    <code>4G RESET</code>
                  </label>
                  <label className="inline-flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      disabled={!isAdmin}
                      checked={smsCfg.allow_tunnel}
                      onChange={(e) => setSmsCfg({ ...smsCfg, allow_tunnel: e.target.checked })}
                    />
                    <code>TUNNEL START/STOP</code>
                  </label>
                </div>

                {isAdmin && (
                  <button
                    type="submit"
                    disabled={busy}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                  >
                    <Save className="w-3.5 h-3.5" />
                    {t("save")}
                  </button>
                )}
              </form>
            )}

            {/* Send Manual SMS + Simulator Inbound Test */}
            <div className="space-y-4">
              <form
                onSubmit={handleSendSms}
                className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3"
              >
                <h3 className="font-bold text-slate-900 text-sm flex items-center gap-2">
                  <Send className="w-4 h-4 text-sky-600" />
                  {t("smsSendTitle")}
                </h3>
                <input
                  type="text"
                  required
                  disabled={!isAdmin}
                  value={sendPhone}
                  onChange={(e) => setSendPhone(e.target.value)}
                  placeholder="+66812345678"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                />
                <textarea
                  rows={2}
                  required
                  disabled={!isAdmin}
                  value={sendMsg}
                  onChange={(e) => setSendMsg(e.target.value)}
                  placeholder="English (160 chars) or Thai UCS2 (70 chars)..."
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                />
                {isAdmin && (
                  <button
                    type="submit"
                    disabled={busy}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-sky-600 hover:bg-sky-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                  >
                    <Send className="w-3.5 h-3.5" />
                    {t("smsSendBtn")}
                  </button>
                )}
              </form>

              {smsMode === "mock" && isAdmin && (
                <div className="bg-amber-50/80 rounded-2xl border border-amber-200 p-4 space-y-2.5">
                  <h4 className="text-xs font-bold text-amber-950 flex items-center gap-1.5">
                    <FlaskConical className="w-4 h-4 text-amber-600" />
                    Simulator: Inject Inbound SMS Command
                  </h4>
                  <div className="flex flex-wrap gap-2">
                    <input
                      type="text"
                      value={simPhone}
                      onChange={(e) => setSimPhone(e.target.value)}
                      className="w-36 px-2.5 py-1.5 rounded-lg border border-amber-300 bg-white text-xs font-mono"
                    />
                    <input
                      type="text"
                      value={simMsg}
                      onChange={(e) => setSimMsg(e.target.value)}
                      placeholder="STATUS or 4321 TUNNEL START"
                      className="flex-1 min-w-[140px] px-2.5 py-1.5 rounded-lg border border-amber-300 bg-white text-xs font-mono"
                    />
                    <button
                      type="button"
                      disabled={busy}
                      onClick={handleSimulateInbound}
                      className="px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold cursor-pointer"
                    >
                      Simulate RX
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* SMS History Table */}
          <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
            <h3 className="font-bold text-slate-900 text-sm mb-3">{t("smsHistoryTitle")}</h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-slate-500 border-b border-slate-100">
                    <th className="py-2 pr-3">Time</th>
                    <th className="py-2 pr-3">Dir</th>
                    <th className="py-2 pr-3">Phone</th>
                    <th className="py-2 pr-3">Message</th>
                    <th className="py-2 pr-3">Command</th>
                    <th className="py-2">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {smsMessages.map((m) => (
                    <tr key={m.id}>
                      <td className="py-2 pr-3 font-mono text-slate-500 whitespace-nowrap">
                        {new Date(m.created_at).toLocaleString()}
                      </td>
                      <td className="py-2 pr-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                            m.direction === "in" ? "bg-indigo-100 text-indigo-800" : "bg-sky-100 text-sky-800"
                          }`}
                        >
                          {m.direction.toUpperCase()}
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono">{m.phone}</td>
                      <td className="py-2 pr-3 text-slate-800">{m.body}</td>
                      <td className="py-2 pr-3 font-mono text-slate-600">{m.command_executed || "--"}</td>
                      <td className="py-2 font-mono text-slate-700">{m.status}</td>
                    </tr>
                  ))}
                  {smsMessages.length === 0 && (
                    <tr>
                      <td colSpan={6} className="py-6 text-center text-slate-400">
                        No SMS messages yet
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: DELIVERY QUEUE */}
      {tab === "queue" && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              {(["all", "sent", "failed", "pending", "dead"] as const).map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setQueueFilter(st)}
                  className={`px-3 py-1 rounded-lg text-xs font-semibold uppercase cursor-pointer ${
                    queueFilter === st ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {st}
                </button>
              ))}
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={loadAll}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                {t("refresh")}
              </button>
              {isAdmin && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleRetryQueue}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  {t("notifRetryBtn")}
                </button>
              )}
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500 border-b border-slate-100">
                  <th className="py-2 pr-3">Time</th>
                  <th className="py-2 pr-3">Channel</th>
                  <th className="py-2 pr-3">Title & Message</th>
                  <th className="py-2 pr-3">Attempts</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {queueItems.map((q) => (
                  <tr key={q.id}>
                    <td className="py-2 pr-3 font-mono text-slate-500 whitespace-nowrap">
                      {new Date(q.created_at).toLocaleString()}
                    </td>
                    <td className="py-2 pr-3">
                      <span className="font-semibold text-slate-800">{q.channel_name}</span>
                      <span className="block text-[10px] font-mono text-slate-400 uppercase">{q.channel_type}</span>
                    </td>
                    <td className="py-2 pr-3">
                      <div className="font-semibold text-slate-900">{q.title}</div>
                      <div className="text-slate-600 truncate max-w-md">{q.message}</div>
                      {q.last_error && <div className="text-[11px] text-rose-600 font-mono mt-0.5">{q.last_error}</div>}
                    </td>
                    <td className="py-2 pr-3 font-mono">
                      {q.attempts}/{q.max_attempts}
                    </td>
                    <td className="py-2">
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase ${
                          q.status === "sent"
                            ? "bg-emerald-100 text-emerald-800"
                            : q.status === "failed" || q.status === "dead"
                            ? "bg-rose-100 text-rose-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {q.status === "sent" ? (
                          <CheckCircle2 className="w-3 h-3" />
                        ) : q.status === "failed" || q.status === "dead" ? (
                          <XCircle className="w-3 h-3" />
                        ) : (
                          <Clock className="w-3 h-3" />
                        )}
                        {q.status}
                      </span>
                    </td>
                  </tr>
                ))}
                {queueItems.length === 0 && (
                  <tr>
                    <td colSpan={5} className="py-6 text-center text-slate-400">
                      No queued notifications
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
