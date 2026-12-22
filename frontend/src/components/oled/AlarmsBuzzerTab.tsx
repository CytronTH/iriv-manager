import React, { useCallback, useEffect, useState } from "react";
import {
  Volume2,
  VolumeX,
  BellRing,
  Plus,
  Play,
  Pencil,
  Trash2,
  Check,
  X,
  Siren,
  Save,
} from "lucide-react";
import {
  api,
  type AlarmMetricName,
  type AlarmOperatorName,
  type AlarmRule,
  type AlarmsOverview,
  type BuzzerPatternName,
  type NotificationChannel,
  type OledBuzzerConfig,
} from "../../api/client";
import { useI18n } from "../../i18n";

const METRIC_OPTIONS: { value: AlarmMetricName; label: string; unit: string }[] = [
  { value: "temperature_c", label: "SoC Temperature", unit: "°C" },
  { value: "cpu_percent", label: "CPU Usage", unit: "%" },
  { value: "memory_percent", label: "RAM Usage", unit: "%" },
  { value: "disk_percent", label: "Disk Usage", unit: "%" },
  { value: "cellular_connected", label: "4G Connected (1=Up, 0=Down)", unit: "" },
  { value: "cellular_rsrp", label: "4G Signal RSRP", unit: "dBm" },
  { value: "watchdog_failures", label: "Watchdog Ping Failures", unit: "" },
  { value: "eth0_up", label: "Ethernet eth0 Link (1=Up, 0=Down)", unit: "" },
  { value: "sim_data_used_percent", label: "Monthly SIM Data Quota Used", unit: "%" },
];

const OPERATOR_OPTIONS: AlarmOperatorName[] = [">=", ">", "<=", "<", "==", "!="];

const BUZZER_PATTERN_OPTIONS: { value: BuzzerPatternName; label: string }[] = [
  { value: "none", label: "None (Silent)" },
  { value: "single", label: "Single Beep" },
  { value: "double", label: "Double Beep" },
  { value: "triple", label: "Triple Beep" },
  { value: "warning", label: "Warning (2x Long)" },
  { value: "alarm", label: "Alarm (3x Strong)" },
  { value: "sos", label: "SOS Pattern" },
  { value: "continuous_pulse", label: "Continuous Pulse (until Ack)" },
];

type RuleDraft = Omit<AlarmRule, "id" | "created_at" | "updated_at">;

const EMPTY_RULE_DRAFT: RuleDraft = {
  name: "Custom Alarm",
  enabled: true,
  metric: "temperature_c",
  operator: ">=",
  threshold: 75,
  duration_seconds: 10,
  cooldown_seconds: 120,
  severity: "critical",
  oled_title: "TEMP ALARM",
  oled_message: "SoC Temp: {value} C\nLimit: {threshold} C",
  show_on_oled: true,
  oled_ttl_seconds: 0,
  buzzer_pattern: "alarm",
  buzzer_repeat_interval: 15,
  notify_channel_ids: [],
};

interface AlarmsBuzzerTabProps {
  isAdmin: boolean;
  buzzerConfig: OledBuzzerConfig;
  onChangeBuzzerConfig: (next: OledBuzzerConfig) => void;
  onSaveBuzzerConfig: () => Promise<void>;
  onStatusRefresh: () => Promise<void>;
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}

export const AlarmsBuzzerTab: React.FC<AlarmsBuzzerTabProps> = ({
  isAdmin,
  buzzerConfig,
  onChangeBuzzerConfig,
  onSaveBuzzerConfig,
  onStatusRefresh,
  notify,
}) => {
  const { t } = useI18n();
  const [overview, setOverview] = useState<AlarmsOverview | null>(null);
  const [notifChannels, setNotifChannels] = useState<NotificationChannel[]>([]);
  const [busy, setBusy] = useState(false);

  // Rule Editor Modal/Inline State
  const [editingRuleId, setEditingRuleId] = useState<number | "new" | null>(null);
  const [ruleDraft, setRuleDraft] = useState<RuleDraft>(EMPTY_RULE_DRAFT);

  // Manual Alarm Trigger state
  const [trigTitle, setTrigTitle] = useState("PLANT ALARM");
  const [trigMessage, setTrigMessage] = useState("Tank High Level\nPress BTN to Ack");
  const [trigSeverity, setTrigSeverity] = useState<"warning" | "critical">("critical");
  const [trigPattern, setTrigPattern] = useState<BuzzerPatternName>("alarm");
  const [trigRepeat, setTrigRepeat] = useState<number>(10);
  const [trigTtl, setTrigTtl] = useState<number>(0);

  const loadAlarms = useCallback(async () => {
    try {
      const [data, chRes] = await Promise.all([
        api.getOledAlarms(),
        api.listNotificationChannels().catch(() => ({ channels: [] })),
      ]);
      setOverview(data);
      setNotifChannels(chRes.channels);
    } catch {
      // ignore transient errors
    }
  }, []);

  useEffect(() => {
    loadAlarms();
    const timer = setInterval(loadAlarms, 3000);
    return () => clearInterval(timer);
  }, [loadAlarms]);

  const handleTestBeep = async (pattern: BuzzerPatternName) => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.buzzerBeep({ pattern });
      notify(res.ok ? "success" : "warn", res.message);
      await loadAlarms();
      await onStatusRefresh();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Buzzer beep failed");
    } finally {
      setBusy(false);
    }
  };

  const handleSilence = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      await api.buzzerSilence();
      notify("success", "Buzzer silenced");
      await loadAlarms();
      await onStatusRefresh();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Silence failed");
    } finally {
      setBusy(false);
    }
  };

  const handleToggleRule = async (rule: AlarmRule) => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      await api.updateAlarmRule(rule.id, { enabled: !rule.enabled });
      await loadAlarms();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to toggle rule");
    } finally {
      setBusy(false);
    }
  };

  const openNewRule = () => {
    setRuleDraft({ ...EMPTY_RULE_DRAFT });
    setEditingRuleId("new");
  };

  const openEditRule = (rule: AlarmRule) => {
    const { id: _id, created_at: _c, updated_at: _u, ...rest } = rule;
    setRuleDraft(rest);
    setEditingRuleId(rule.id);
  };

  const handleSaveRule = async () => {
    if (!isAdmin || editingRuleId === null) return;
    setBusy(true);
    try {
      if (editingRuleId === "new") {
        await api.createAlarmRule(ruleDraft);
        notify("success", "Alarm rule created");
      } else {
        await api.updateAlarmRule(editingRuleId, ruleDraft);
        notify("success", "Alarm rule updated");
      }
      setEditingRuleId(null);
      await loadAlarms();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to save alarm rule");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteRule = async (ruleId: number) => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      await api.deleteAlarmRule(ruleId);
      notify("success", "Alarm rule deleted");
      await loadAlarms();
      await onStatusRefresh();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to delete rule");
    } finally {
      setBusy(false);
    }
  };

  const handleTestRule = async (ruleId: number) => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.testAlarmRule(ruleId);
      notify("warn", res.message);
      await loadAlarms();
      await onStatusRefresh();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to test rule");
    } finally {
      setBusy(false);
    }
  };

  const handleTriggerManual = async () => {
    if (!isAdmin) return;
    setBusy(true);
    try {
      const res = await api.triggerOledAlarm({
        title: trigTitle,
        message: trigMessage,
        severity: trigSeverity,
        buzzer_pattern: trigPattern,
        buzzer_repeat_interval: trigRepeat,
        ttl_seconds: trigTtl,
        show_on_oled: true,
      });
      notify("warn", res.message);
      await loadAlarms();
      await onStatusRefresh();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to trigger alarm");
    } finally {
      setBusy(false);
    }
  };

  const buzzerSt = overview?.buzzer;
  const metrics = overview?.metrics_snapshot || {};

  return (
    <div className="space-y-6">
      {/* Row 1: Buzzer Hardware Config & Manual Alarm Trigger */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Buzzer Card */}
        <div className="lg:col-span-7 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-bold text-slate-900 text-sm flex items-center gap-2">
                <Volume2 className="w-4 h-4 text-emerald-600" />
                {t("oledBuzzerTitle")}
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">{t("oledBuzzerDesc")}</p>
            </div>
            {buzzerSt && (
              <span
                className={`px-2.5 py-1 rounded-full text-[11px] font-mono font-semibold border ${
                  buzzerSt.is_sounding
                    ? "bg-rose-50 text-rose-700 border-rose-200 animate-pulse"
                    : buzzerSt.mute
                    ? "bg-amber-50 text-amber-800 border-amber-200"
                    : buzzerSt.enabled
                    ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                    : "bg-slate-100 text-slate-500 border-slate-200"
                }`}
              >
                {buzzerSt.is_sounding
                  ? "SOUNDING"
                  : buzzerSt.mute
                  ? "MUTED"
                  : `${buzzerSt.gpio_chip} GPIO ${buzzerSt.gpio_pin}`}
              </span>
            )}
          </div>

          {buzzerSt?.last_error && (
            <div className="px-3 py-2 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-mono break-all">
              Buzzer error: {buzzerSt.last_error}
            </div>
          )}

          <div className="space-y-2.5 text-xs">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={buzzerConfig.enabled}
                disabled={!isAdmin}
                onChange={(e) => onChangeBuzzerConfig({ ...buzzerConfig, enabled: e.target.checked })}
                className="w-4 h-4 accent-emerald-600"
              />
              <span className="font-semibold text-slate-800">{t("oledBuzzerEnabled")}</span>
            </label>
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={buzzerConfig.beep_on_button}
                disabled={!isAdmin}
                onChange={(e) => onChangeBuzzerConfig({ ...buzzerConfig, beep_on_button: e.target.checked })}
                className="w-4 h-4 accent-emerald-600"
              />
              <span className="text-slate-700">{t("oledBuzzerBeepOnBtn")}</span>
            </label>
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={buzzerConfig.mute}
                disabled={!isAdmin}
                onChange={(e) => onChangeBuzzerConfig({ ...buzzerConfig, mute: e.target.checked })}
                className="w-4 h-4 accent-rose-600"
              />
              <span className="text-rose-700 font-medium">{t("oledBuzzerMute")}</span>
            </label>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 pt-1">
              <div>
                <label className="block text-[11px] text-slate-600 mb-1">GPIO Chip</label>
                <input
                  type="text"
                  disabled={!isAdmin}
                  value={buzzerConfig.gpio_chip}
                  placeholder="auto"
                  onChange={(e) => onChangeBuzzerConfig({ ...buzzerConfig, gpio_chip: e.target.value })}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono"
                />
                <p className="text-[10px] text-slate-400 mt-0.5">{t("gpioChipHint")}</p>
              </div>
              <div>
                <label className="block text-[11px] text-slate-600 mb-1">{t("oledBuzzerPin")}</label>
                <input
                  type="number"
                  min={0}
                  max={53}
                  disabled={!isAdmin}
                  value={buzzerConfig.gpio_pin}
                  onChange={(e) => onChangeBuzzerConfig({ ...buzzerConfig, gpio_pin: Number(e.target.value) || 0 })}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-600 mb-1">{t("oledBuzzerShortMs")}</label>
                <input
                  type="number"
                  min={15}
                  max={1000}
                  disabled={!isAdmin}
                  value={buzzerConfig.button_short_ms}
                  onChange={(e) =>
                    onChangeBuzzerConfig({ ...buzzerConfig, button_short_ms: Number(e.target.value) || 60 })
                  }
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-600 mb-1">{t("oledBuzzerLongMs")}</label>
                <input
                  type="number"
                  min={30}
                  max={2000}
                  disabled={!isAdmin}
                  value={buzzerConfig.button_long_ms}
                  onChange={(e) =>
                    onChangeBuzzerConfig({ ...buzzerConfig, button_long_ms: Number(e.target.value) || 160 })
                  }
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono"
                />
              </div>
            </div>
          </div>

          <div className="pt-3 border-t border-slate-100 space-y-2">
            <span className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
              {t("oledBuzzerTestLabel")}
            </span>
            <div className="flex flex-wrap gap-2">
              {(["click", "double", "triple", "warning", "alarm", "sos"] as const).map((pat) => (
                <button
                  key={pat}
                  onClick={() => handleTestBeep(pat)}
                  disabled={!isAdmin || busy}
                  className="px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 disabled:opacity-50 text-slate-800 text-xs font-semibold capitalize cursor-pointer"
                >
                  {pat}
                </button>
              ))}
              <button
                onClick={handleSilence}
                disabled={!isAdmin || busy}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-rose-50 hover:bg-rose-100 border border-rose-200 text-rose-700 text-xs font-semibold cursor-pointer"
              >
                <VolumeX className="w-3.5 h-3.5" />
                {t("oledBuzzerSilenceBtn")}
              </button>
            </div>
          </div>

          {isAdmin && (
            <div className="flex justify-end pt-1">
              <button
                onClick={onSaveBuzzerConfig}
                disabled={busy}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
              >
                <Save className="w-3.5 h-3.5" />
                {t("oledSaveDisplayBtn")}
              </button>
            </div>
          )}
        </div>

        {/* Manual External Alarm Trigger Card */}
        <div className="lg:col-span-5 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3.5 self-start">
          <div>
            <h3 className="font-bold text-slate-900 text-sm flex items-center gap-2">
              <Siren className="w-4 h-4 text-rose-600" />
              {t("oledAlarmTriggerTitle")}
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">{t("oledAlarmTriggerDesc")}</p>
          </div>
          <div className="space-y-2.5 text-xs">
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="block font-medium text-slate-700 mb-1">{t("oledPushTitleLabel")}</label>
                <input
                  type="text"
                  maxLength={32}
                  disabled={!isAdmin}
                  value={trigTitle}
                  onChange={(e) => setTrigTitle(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-xl border border-slate-300 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Severity</label>
                <select
                  disabled={!isAdmin}
                  value={trigSeverity}
                  onChange={(e) => setTrigSeverity(e.target.value as "warning" | "critical")}
                  className="w-full px-2.5 py-1.5 rounded-xl border border-slate-300 bg-white"
                >
                  <option value="critical">CRITICAL</option>
                  <option value="warning">WARNING</option>
                </select>
              </div>
            </div>
            <div>
              <label className="block font-medium text-slate-700 mb-1">{t("oledPushMsgLabel")}</label>
              <textarea
                rows={2}
                disabled={!isAdmin}
                value={trigMessage}
                onChange={(e) => setTrigMessage(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded-xl border border-slate-300 font-mono"
              />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="block text-[11px] font-medium text-slate-700 mb-1">{t("oledBuzzerPatternLabel")}</label>
                <select
                  disabled={!isAdmin}
                  value={trigPattern}
                  onChange={(e) => setTrigPattern(e.target.value as BuzzerPatternName)}
                  className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white text-[11px]"
                >
                  {BUZZER_PATTERN_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-700 mb-1">Repeat (s, 0=once)</label>
                <input
                  type="number"
                  min={0}
                  max={3600}
                  disabled={!isAdmin}
                  value={trigRepeat}
                  onChange={(e) => setTrigRepeat(Number(e.target.value) || 0)}
                  className="w-full px-2 py-1.5 rounded-lg border border-slate-300 font-mono"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-700 mb-1">TTL (s, 0=latch)</label>
                <input
                  type="number"
                  min={0}
                  max={3600}
                  disabled={!isAdmin}
                  value={trigTtl}
                  onChange={(e) => setTrigTtl(Number(e.target.value) || 0)}
                  className="w-full px-2 py-1.5 rounded-lg border border-slate-300 font-mono"
                />
              </div>
            </div>
            <button
              onClick={handleTriggerManual}
              disabled={!isAdmin || busy}
              className="w-full inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 disabled:opacity-50 text-white font-semibold cursor-pointer"
            >
              <BellRing className="w-4 h-4" />
              {t("oledAlarmTriggerBtn")}
            </button>
          </div>
        </div>
      </div>

      {/* Row 2: Alarm Rules Engine */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-bold text-slate-900 text-sm flex items-center gap-2">
              <BellRing className="w-4 h-4 text-amber-600" />
              {t("oledAlarmRulesTitle")}
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">{t("oledAlarmRulesDesc")}</p>
          </div>
          {isAdmin && (
            <button
              onClick={openNewRule}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              {t("oledAlarmAddRuleBtn")}
            </button>
          )}
        </div>

        {/* Live Telemetry Snapshot Pills */}
        <div className="flex flex-wrap gap-2 bg-slate-50 rounded-xl p-3 border border-slate-200 text-[11px] font-mono">
          <span className="text-slate-500 font-sans font-semibold mr-1">Live Board Values:</span>
          <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
            Temp: <strong>{metrics.temperature_c ?? "--"}°C</strong>
          </span>
          <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
            CPU: <strong>{metrics.cpu_percent ?? "--"}%</strong>
          </span>
          <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
            RAM: <strong>{metrics.memory_percent ?? "--"}%</strong>
          </span>
          <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
            Disk: <strong>{metrics.disk_percent ?? "--"}%</strong>
          </span>
          <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
            4G: <strong>{metrics.cellular_connected === 1 ? "UP" : "DOWN"}</strong>
          </span>
          <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
            RSRP: <strong>{metrics.cellular_rsrp ?? "--"} dBm</strong>
          </span>
          <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
            eth0: <strong>{metrics.eth0_up === 1 ? "UP" : "DOWN"}</strong>
          </span>
        </div>

        {/* Rule Editor Form */}
        {editingRuleId !== null && (
          <div className="bg-slate-50 rounded-2xl border-2 border-slate-300 p-4 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <h4 className="font-bold text-slate-900">
                {editingRuleId === "new" ? t("oledAlarmNewRuleTitle") : t("oledAlarmEditRuleTitle")}
              </h4>
              <button
                onClick={() => setEditingRuleId(null)}
                className="p-1 rounded-lg hover:bg-slate-200 text-slate-500 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div>
                <label className="block font-medium text-slate-700 mb-1">Rule Name</label>
                <input
                  type="text"
                  maxLength={80}
                  value={ruleDraft.name}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, name: e.target.value })}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Metric</label>
                <select
                  value={ruleDraft.metric}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, metric: e.target.value as AlarmMetricName })}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                >
                  {METRIC_OPTIONS.map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Operator</label>
                  <select
                    value={ruleDraft.operator}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, operator: e.target.value as AlarmOperatorName })}
                    className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
                  >
                    {OPERATOR_OPTIONS.map((op) => (
                      <option key={op} value={op}>
                        {op}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Threshold</label>
                  <input
                    type="number"
                    step="any"
                    value={ruleDraft.threshold}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, threshold: Number(e.target.value) })}
                    className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">For (sec)</label>
                  <input
                    type="number"
                    min={0}
                    max={3600}
                    value={ruleDraft.duration_seconds}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, duration_seconds: Number(e.target.value) || 0 })}
                    className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Cooldown (s)</label>
                  <input
                    type="number"
                    min={5}
                    max={86400}
                    value={ruleDraft.cooldown_seconds}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, cooldown_seconds: Number(e.target.value) || 60 })}
                    className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
                  />
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div>
                <label className="block font-medium text-slate-700 mb-1">OLED Header Title</label>
                <input
                  type="text"
                  maxLength={32}
                  value={ruleDraft.oled_title}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, oled_title: e.target.value })}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">
                  OLED Message ({"{value}"}, {"{threshold}"})
                </label>
                <textarea
                  rows={2}
                  value={ruleDraft.oled_message}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, oled_message: e.target.value })}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Buzzer Pattern</label>
                <select
                  value={ruleDraft.buzzer_pattern}
                  onChange={(e) =>
                    setRuleDraft({ ...ruleDraft, buzzer_pattern: e.target.value as BuzzerPatternName })
                  }
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                >
                  {BUZZER_PATTERN_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
                <div className="mt-2 flex items-center gap-3">
                  <label className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={ruleDraft.show_on_oled}
                      onChange={(e) => setRuleDraft({ ...ruleDraft, show_on_oled: e.target.checked })}
                      className="accent-emerald-600"
                    />
                    Show on OLED
                  </label>
                  <select
                    value={ruleDraft.severity}
                    onChange={(e) =>
                      setRuleDraft({ ...ruleDraft, severity: e.target.value as "warning" | "critical" })
                    }
                    className="px-2 py-0.5 rounded border border-slate-300 bg-white"
                  >
                    <option value="warning">Warning</option>
                    <option value="critical">Critical</option>
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">OLED TTL (0=latch)</label>
                  <input
                    type="number"
                    min={0}
                    max={3600}
                    value={ruleDraft.oled_ttl_seconds}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, oled_ttl_seconds: Number(e.target.value) || 0 })}
                    className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Re-beep (s)</label>
                  <input
                    type="number"
                    min={0}
                    max={3600}
                    value={ruleDraft.buzzer_repeat_interval}
                    onChange={(e) =>
                      setRuleDraft({ ...ruleDraft, buzzer_repeat_interval: Number(e.target.value) || 0 })
                    }
                    className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
                  />
                </div>
              </div>
            </div>

            {/* External Notification Routing (v1.2) */}
            {notifChannels.length > 0 && (
              <div className="pt-2 border-t border-slate-200/80 space-y-1.5">
                <label className="block font-medium text-slate-700">
                  External Alert Channels (leave unchecked to broadcast to all matching enabled channels)
                </label>
                <div className="flex flex-wrap gap-2">
                  {notifChannels.map((ch) => {
                    const selected = (ruleDraft.notify_channel_ids || []).includes(ch.id);
                    return (
                      <label
                        key={ch.id}
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] cursor-pointer ${
                          selected
                            ? "bg-emerald-50 border-emerald-300 text-emerald-900 font-semibold"
                            : "bg-white border-slate-200 text-slate-600"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={selected}
                          onChange={() => {
                            const cur = ruleDraft.notify_channel_ids || [];
                            const next = selected ? cur.filter((x) => x !== ch.id) : [...cur, ch.id];
                            setRuleDraft({ ...ruleDraft, notify_channel_ids: next });
                          }}
                        />
                        {ch.name} ({ch.channel_type})
                      </label>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <button
                onClick={() => setEditingRuleId(null)}
                className="px-3.5 py-1.5 rounded-xl bg-slate-200 hover:bg-slate-300 text-slate-700 font-semibold cursor-pointer"
              >
                Cancel
              </button>
              <button
                onClick={handleSaveRule}
                disabled={busy}
                className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold cursor-pointer"
              >
                <Check className="w-3.5 h-3.5" />
                Save Rule
              </button>
            </div>
          </div>
        )}

        {/* Rules Table */}
        <div className="overflow-x-auto border border-slate-200 rounded-xl">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-slate-500 text-left">
              <tr>
                <th className="py-2.5 px-3">On</th>
                <th className="py-2.5 px-3">Rule</th>
                <th className="py-2.5 px-3">Condition</th>
                <th className="py-2.5 px-3">OLED / Buzzer</th>
                <th className="py-2.5 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(overview?.rules || []).map((r) => (
                <tr key={r.id} className={r.enabled ? "bg-white" : "bg-slate-50/50 text-slate-400"}>
                  <td className="py-2.5 px-3">
                    <input
                      type="checkbox"
                      checked={r.enabled}
                      disabled={!isAdmin || busy}
                      onChange={() => handleToggleRule(r)}
                      className="w-4 h-4 accent-emerald-600 cursor-pointer"
                    />
                  </td>
                  <td className="py-2.5 px-3">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`w-2 h-2 rounded-full ${
                          r.severity === "critical" ? "bg-rose-500" : "bg-amber-500"
                        }`}
                      />
                      <span className={`font-semibold ${r.enabled ? "text-slate-900" : "text-slate-500"}`}>
                        {r.name}
                      </span>
                    </div>
                  </td>
                  <td className="py-2.5 px-3 font-mono text-[11px]">
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-800">
                      {r.metric} {r.operator} {r.threshold}
                    </span>
                    <span className="ml-1.5 text-slate-400">({r.duration_seconds}s)</span>
                  </td>
                  <td className="py-2.5 px-3 text-[11px]">
                    <span className="font-mono text-slate-700">{r.oled_title}</span>
                    <span className="mx-1.5 text-slate-300">·</span>
                    <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 font-mono">
                      {r.buzzer_pattern}
                    </span>
                    {r.oled_ttl_seconds === 0 && (
                      <span className="ml-1 px-1.5 py-0.5 rounded bg-rose-50 text-rose-700 font-mono">latch</span>
                    )}
                  </td>
                  <td className="py-2.5 px-3 text-right">
                    <div className="inline-flex items-center gap-1">
                      <button
                        onClick={() => handleTestRule(r.id)}
                        disabled={!isAdmin || busy}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-sky-50 hover:bg-sky-100 text-sky-800 font-semibold cursor-pointer disabled:opacity-40"
                        title="Test Alarm Rule"
                      >
                        <Play className="w-3 h-3" />
                        {t("oledAlarmTestRuleBtn")}
                      </button>
                      <button
                        onClick={() => openEditRule(r)}
                        disabled={!isAdmin || busy}
                        className="p-1.5 rounded-lg hover:bg-slate-200 text-slate-600 cursor-pointer disabled:opacity-40"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                      <button
                        onClick={() => handleDeleteRule(r.id)}
                        disabled={!isAdmin || busy}
                        className="p-1.5 rounded-lg hover:bg-rose-100 text-rose-600 cursor-pointer disabled:opacity-40"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
