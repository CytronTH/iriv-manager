import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Plus,
  CheckCircle2,
  XCircle,
  Lock,
  Unlock,
  KeyRound,
  Trash2,
  Play,
  Save,
} from "lucide-react";
import {
  api,
  type ApnProfile,
  type ApplyStepResult,
  type FullStatus,
} from "../api/client";
import { SimSoftResetButton } from "../components/SimSoftResetButton";
import {
  DEFAULT_SOFT_REBOOT_COOLDOWN_SEC,
  useSoftRebootCooldown,
} from "../hooks/useSoftRebootCooldown";
import { useI18n } from "../i18n";

type ProfileFormState = Omit<
  ApnProfile,
  "id" | "is_preset" | "is_active" | "created_at" | "updated_at"
>;

const EMPTY_FORM: ProfileFormState = {
  name: "",
  carrier: "",
  apn: "",
  pdp_type: "IP",
  auth_type: "NONE",
  username: "",
  password: "",
  static_pdp_ip: "",
  network_mode: "AUTO",
  roaming_enabled: false,
};

export const SimApnPage: React.FC<{
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ notify }) => {
  const { t } = useI18n();
  const [profiles, setProfiles] = useState<ApnProfile[]>([]);
  const [status, setStatus] = useState<FullStatus | null>(null);
  const [selectedId, setSelectedId] = useState<number | "new">("new");
  const [form, setForm] = useState<ProfileFormState>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [applying, setApplying] = useState(false);
  const [applySteps, setApplySteps] = useState<ApplyStepResult[]>([]);
  const [assignedIp, setAssignedIp] = useState<string | null>(null);

  // SIM PIN state
  const [pinInput, setPinInput] = useState("");
  const [oldPin, setOldPin] = useState("");
  const [newPin, setNewPin] = useState("");
  const [pinBusy, setPinBusy] = useState(false);
  const [rebootBusy, setRebootBusy] = useState(false);
  const { cooldown: rebootCooldown, startCooldown, syncFromServer } = useSoftRebootCooldown();
  const prevCooldownRef = useRef(0);

  const loadData = useCallback(async () => {
    try {
      const [profs, st] = await Promise.all([api.listProfiles(), api.getStatus()]);
      setProfiles(profs);
      setStatus(st);
      syncFromServer(st.soft_reboot_cooldown_remaining);
      setSelectedId((prev) => {
        if (prev === "new" && profs.length > 0) {
          const active = profs.find((p) => p.is_active) || profs[0];
          setForm({
            name: active.name,
            carrier: active.carrier,
            apn: active.apn,
            pdp_type: active.pdp_type,
            auth_type: active.auth_type,
            username: active.username,
            password: active.password,
            static_pdp_ip: active.static_pdp_ip,
            network_mode: active.network_mode,
            roaming_enabled: active.roaming_enabled,
          });
          return active.id;
        }
        return prev;
      });
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Failed to load profiles");
    }
  }, [notify, syncFromServer]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Automatically refresh SIM status while a modem soft-reboot is in progress
  const isRebooting = rebootCooldown > 0;
  useEffect(() => {
    if (isRebooting) {
      prevCooldownRef.current = 1;
      const timer = window.setInterval(loadData, 3500);
      return () => window.clearInterval(timer);
    }
    if (prevCooldownRef.current > 0) {
      prevCooldownRef.current = 0;
      loadData();
    }
  }, [isRebooting, loadData]);

  const handleSimSoftReset = async () => {
    if (rebootBusy || rebootCooldown > 0) return;
    setRebootBusy(true);
    try {
      const res = await api.softReboot();
      if (res.ok) {
        startCooldown(res.data?.cooldown_remaining ?? DEFAULT_SOFT_REBOOT_COOLDOWN_SEC);
      } else if (res.data?.cooldown_remaining) {
        startCooldown(res.data.cooldown_remaining);
      }
      notify(res.ok ? "success" : "warn", res.message);
      await loadData();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Soft reboot failed");
    } finally {
      setRebootBusy(false);
    }
  };

  const selectProfile = (p: ApnProfile) => {
    setSelectedId(p.id);
    setApplySteps([]);
    setAssignedIp(null);
    setForm({
      name: p.name,
      carrier: p.carrier,
      apn: p.apn,
      pdp_type: p.pdp_type,
      auth_type: p.auth_type,
      username: p.username,
      password: p.password,
      static_pdp_ip: p.static_pdp_ip,
      network_mode: p.network_mode,
      roaming_enabled: p.roaming_enabled,
    });
  };

  const startNewProfile = () => {
    setSelectedId("new");
    setApplySteps([]);
    setAssignedIp(null);
    setForm({ ...EMPTY_FORM, name: "Custom Fixed IP Profile" });
  };

  const handleSave = async (): Promise<ApnProfile | null> => {
    setSaving(true);
    try {
      let saved: ApnProfile;
      if (selectedId === "new") {
        saved = await api.createProfile(form);
        setSelectedId(saved.id);
      } else {
        saved = await api.updateProfile(selectedId, form);
      }
      notify("success", `${t("saveProfile")}: ${saved.name}`);
      await loadData();
      return saved;
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Save failed");
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleSaveAndApply = async () => {
    const saved = await handleSave();
    if (!saved) return;
    setApplying(true);
    setApplySteps([]);
    setAssignedIp(null);
    try {
      const res = await api.applyProfile(saved.id);
      setApplySteps(res.steps);
      setAssignedIp(res.assigned_ip || null);
      notify(
        res.ok ? "success" : "error",
        res.ok
          ? `Connected: ${saved.name} (${res.assigned_ip || "PDP Active"})`
          : "Some AT configuration steps failed"
      );
      await loadData();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Apply failed");
    } finally {
      setApplying(false);
    }
  };

  const handleDelete = async (p: ApnProfile) => {
    if (!window.confirm(`Delete "${p.name}"?`)) return;
    try {
      await api.deleteProfile(p.id);
      notify("success", `Deleted ${p.name}`);
      setSelectedId("new");
      await loadData();
    } catch (e) {
      notify("error", e instanceof Error ? e.message : "Delete failed");
    }
  };

  const handleUnlockSim = async (e: React.FormEvent) => {
    e.preventDefault();
    setPinBusy(true);
    try {
      const res = await api.unlockSim(pinInput);
      notify("success", res.message);
      setPinInput("");
      await loadData();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Unlock failed");
    } finally {
      setPinBusy(false);
    }
  };

  const handlePinLock = async (enable: boolean) => {
    if (!pinInput) {
      notify("warn", t("enterPin"));
      return;
    }
    setPinBusy(true);
    try {
      const res = await api.setSimPinLock(enable, pinInput);
      notify("success", res.message);
      setPinInput("");
      await loadData();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "PIN lock update failed");
    } finally {
      setPinBusy(false);
    }
  };

  const handleChangePin = async (e: React.FormEvent) => {
    e.preventDefault();
    setPinBusy(true);
    try {
      const res = await api.changeSimPin(oldPin, newPin);
      notify("success", res.message);
      setOldPin("");
      setNewPin("");
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Change PIN failed");
    } finally {
      setPinBusy(false);
    }
  };

  const simLocked = status?.sim.state === "SIM PIN";

  return (
    <div className="space-y-6">
      {/* SIM PIN Management Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div className="flex items-center gap-2">
            {simLocked ? (
              <Lock className="w-5 h-5 text-amber-600" />
            ) : (
              <Unlock className="w-5 h-5 text-emerald-600" />
            )}
            <h2 className="font-semibold text-slate-900">{t("simPinTitle")}</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`text-xs font-mono font-semibold px-2.5 py-1 rounded-full ${
                simLocked
                  ? "bg-amber-100 text-amber-800"
                  : status?.sim.state === "READY"
                  ? "bg-emerald-100 text-emerald-800"
                  : "bg-rose-100 text-rose-700"
              }`}
            >
              SIM: {status?.sim.state || "--"}
            </span>
            {(status?.sim.state === "NOT INSERTED" ||
              (rebootCooldown > 0 &&
                status?.sim.state !== "READY" &&
                status?.sim.state !== "SIM PIN" &&
                status?.sim.state !== "SIM PUK")) && (
              <SimSoftResetButton
                busy={rebootBusy}
                cooldown={rebootCooldown}
                onTrigger={handleSimSoftReset}
              />
            )}
          </div>
        </div>

        {simLocked && (
          <div className="mb-4 p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-sm text-amber-900">
            {t("simPinLockedBanner")}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {/* Unlock / Lock toggle */}
          <form onSubmit={handleUnlockSim} className="bg-slate-50 rounded-xl p-4 border border-slate-200/70 space-y-3">
            <label className="block text-xs font-semibold text-slate-700">{t("enterPin")}</label>
            <input
              type="password"
              inputMode="numeric"
              maxLength={8}
              value={pinInput}
              onChange={(e) => setPinInput(e.target.value)}
              placeholder="1234"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
            <div className="flex flex-wrap gap-2">
              {simLocked && (
                <button
                  type="submit"
                  disabled={pinBusy || pinInput.length < 4}
                  className="px-3.5 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  {t("unlockSimBtn")}
                </button>
              )}
              <button
                type="button"
                disabled={pinBusy || pinInput.length < 4 || simLocked}
                onClick={() => handlePinLock(true)}
                className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-900 text-white text-xs font-semibold disabled:opacity-40 cursor-pointer"
              >
                {t("enablePinLock")}
              </button>
              <button
                type="button"
                disabled={pinBusy || pinInput.length < 4 || simLocked}
                onClick={() => handlePinLock(false)}
                className="px-3 py-2 rounded-xl bg-white border border-slate-300 hover:bg-slate-100 text-slate-700 text-xs font-semibold disabled:opacity-40 cursor-pointer"
              >
                {t("disablePinLock")}
              </button>
            </div>
          </form>

          {/* Change SIM PIN */}
          <form onSubmit={handleChangePin} className="bg-slate-50 rounded-xl p-4 border border-slate-200/70 space-y-3">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
              <KeyRound className="w-3.5 h-3.5 text-slate-500" />
              {t("changePinTitle")}
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <input
                type="password"
                inputMode="numeric"
                maxLength={8}
                placeholder={t("oldPin")}
                value={oldPin}
                onChange={(e) => setOldPin(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
              <input
                type="password"
                inputMode="numeric"
                maxLength={8}
                placeholder={t("newPin")}
                value={newPin}
                onChange={(e) => setNewPin(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>
            <button
              type="submit"
              disabled={pinBusy || oldPin.length < 4 || newPin.length < 4}
              className="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-900 text-white text-xs font-semibold disabled:opacity-40 cursor-pointer"
            >
              {t("changePinBtn")}
            </button>
          </form>
        </div>
      </div>

      {/* APN & Fixed IP Profiles */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Profile List */}
        <div className="lg:col-span-4 bg-white rounded-2xl border border-slate-200 p-4 shadow-xs h-fit">
          <div className="flex items-center justify-between mb-3">
            <h3 className="font-semibold text-slate-900 text-sm">{t("apnProfilesTitle")}</h3>
            <button
              onClick={startNewProfile}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-700 text-xs font-semibold cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              {t("newProfileBtn")}
            </button>
          </div>

          <div className="space-y-2">
            {profiles.map((p) => {
              const selected = selectedId === p.id;
              return (
                <div
                  key={p.id}
                  onClick={() => selectProfile(p)}
                  className={`p-3 rounded-xl border transition cursor-pointer ${
                    selected
                      ? "border-emerald-500 bg-emerald-50/60"
                      : "border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-slate-900 truncate">{p.name}</p>
                      <p className="text-xs text-slate-500 font-mono truncate">APN: {p.apn}</p>
                      {p.static_pdp_ip && (
                        <p className="text-[11px] text-sky-700 font-mono mt-0.5">
                          Fixed PDP IP: {p.static_pdp_ip}
                        </p>
                      )}
                    </div>
                    <div className="flex flex-col items-end gap-1 shrink-0">
                      {p.is_active && (
                        <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-600 text-white">
                          {t("active")}
                        </span>
                      )}
                      {!p.is_active && !p.is_preset && (
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            handleDelete(p);
                          }}
                          className="text-slate-400 hover:text-rose-600 p-1"
                          title={t("delete")}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Profile Editor Form */}
        <div className="lg:col-span-8 bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-xs">
          <h3 className="font-semibold text-slate-900 mb-4">
            {selectedId === "new" ? t("newProfileBtn") : form.name}
          </h3>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("profileName")}</label>
              <input
                type="text"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("carrierLabel")}</label>
              <input
                type="text"
                value={form.carrier}
                onChange={(e) => setForm({ ...form, carrier: e.target.value })}
                placeholder="AIS / TrueMove H / Private"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("apnName")} *</label>
              <input
                type="text"
                value={form.apn}
                onChange={(e) => setForm({ ...form, apn: e.target.value })}
                placeholder="internet"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("pdpType")}</label>
              <select
                value={form.pdp_type}
                onChange={(e) => setForm({ ...form, pdp_type: e.target.value as ProfileFormState["pdp_type"] })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                <option value="IP">IPv4 (IP)</option>
                <option value="IPV4V6">Dual Stack (IPV4V6)</option>
                <option value="IPV6">IPv6 (IPV6)</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("authType")}</label>
              <select
                value={form.auth_type}
                onChange={(e) => setForm({ ...form, auth_type: e.target.value as ProfileFormState["auth_type"] })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                <option value="NONE">None</option>
                <option value="PAP">PAP</option>
                <option value="CHAP">CHAP</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("networkMode")}</label>
              <select
                value={form.network_mode}
                onChange={(e) =>
                  setForm({ ...form, network_mode: e.target.value as ProfileFormState["network_mode"] })
                }
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                <option value="AUTO">Auto (4G / 3G / 2G)</option>
                <option value="LTE">4G LTE Only</option>
                <option value="WCDMA">3G WCDMA Only</option>
              </select>
            </div>

            {form.auth_type !== "NONE" && (
              <>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">{t("authUser")}</label>
                  <input
                    type="text"
                    value={form.username}
                    onChange={(e) => setForm({ ...form, username: e.target.value })}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">{t("authPass")}</label>
                  <input
                    type="password"
                    value={form.password}
                    onChange={(e) => setForm({ ...form, password: e.target.value })}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  />
                </div>
              </>
            )}

            <div className="sm:col-span-2">
              <label className="block text-xs font-semibold text-slate-700 mb-1">{t("staticPdpIp")}</label>
              <input
                type="text"
                value={form.static_pdp_ip}
                onChange={(e) => setForm({ ...form, static_pdp_ip: e.target.value })}
                placeholder="e.g. 10.220.45.10 (optional)"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
              <p className="text-[11px] text-slate-500 mt-1">{t("staticPdpIpHelp")}</p>
            </div>

            <div className="sm:col-span-2">
              <label className="inline-flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={form.roaming_enabled}
                  onChange={(e) => setForm({ ...form, roaming_enabled: e.target.checked })}
                  className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                />
                <span>{t("roamingToggle")}</span>
              </label>
            </div>
          </div>

          <div className="mt-6 pt-4 border-t border-slate-100 flex flex-wrap gap-3">
            <button
              disabled={saving || applying || !form.name || !form.apn}
              onClick={handleSave}
              className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-sm font-semibold disabled:opacity-50 cursor-pointer"
            >
              <Save className="w-4 h-4" />
              {saving ? t("saving") : t("saveProfile")}
            </button>
            <button
              disabled={saving || applying || !form.name || !form.apn}
              onClick={handleSaveAndApply}
              className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold shadow-xs disabled:opacity-50 cursor-pointer"
            >
              <Play className="w-4 h-4" />
              {applying ? t("applying") : t("applyAndConnect")}
            </button>
          </div>

          {/* Live AT Provisioning Results */}
          {applySteps.length > 0 && (
            <div className="mt-5 p-4 rounded-xl bg-slate-900 text-slate-100">
              <div className="flex items-center justify-between mb-2.5">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  {t("applyProgressTitle")}
                </h4>
                {assignedIp && (
                  <span className="text-xs font-mono px-2.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                    IP: {assignedIp}
                  </span>
                )}
              </div>
              <div className="space-y-2">
                {applySteps.map((s, idx) => (
                  <div key={idx} className="flex items-start gap-2 text-xs">
                    {s.ok ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                    ) : (
                      <XCircle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                    )}
                    <div className="min-w-0">
                      <p className="font-medium text-slate-100">{s.step}</p>
                      {s.command && <p className="font-mono text-slate-400 break-all">{s.command}</p>}
                      {!s.ok && <p className="text-rose-300">{s.detail}</p>}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
