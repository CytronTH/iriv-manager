export interface UserInfo {
  username: string;
  must_change_password: boolean;
  mode: "hardware" | "mock";
}

export interface ApnProfile {
  id: number;
  name: string;
  carrier: string;
  apn: string;
  pdp_type: "IP" | "IPV6" | "IPV4V6";
  auth_type: "NONE" | "PAP" | "CHAP";
  username: string;
  password: string;
  static_pdp_ip: string;
  network_mode: "AUTO" | "LTE" | "WCDMA";
  roaming_enabled: boolean;
  is_preset: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ApplyStepResult {
  step: string;
  command?: string | null;
  ok: boolean;
  detail: string;
}

export interface ProfileApplyResponse {
  ok: boolean;
  profile: ApnProfile;
  steps: ApplyStepResult[];
  assigned_ip?: string | null;
}

export interface NetworkInterface {
  name: string;
  role: string;
  state: string;
  ipv4: string;
  prefix_length: number;
  gateway: string;
  dns: string[];
  metric: number;
  ip_mode: string;
  mac: string;
  rx_bytes: number;
  tx_bytes: number;
}

export interface RouteEntry {
  dst: string;
  gateway: string;
  dev: string;
  metric: number;
  protocol: string;
}

export interface NetworkConfig {
  cellular_interface: string;
  ip_mode: "dhcp" | "static";
  static_ip: string;
  prefix_length: number;
  gateway: string;
  dns_primary: string;
  dns_secondary: string;
  routing_mode: "eth_primary" | "cellular_primary" | "custom";
  eth_interface: string;
  eth_metric: number;
  cellular_metric: number;
}

export interface WatchdogConfig {
  enabled: boolean;
  interval_seconds: number;
  ping_targets: string[];
  ping_timeout_seconds: number;
  fail_threshold: number;
  enable_interface_bounce: boolean;
  enable_soft_reset: boolean;
  enable_hard_reset: boolean;
  hard_reset_cooldown_seconds: number;
}

export interface WatchdogStatus {
  running: boolean;
  enabled: boolean;
  consecutive_failures: number;
  fail_threshold: number;
  recovery_stage: number;
  last_check_at: string | null;
  last_check_ok: boolean | null;
  last_target: string | null;
  last_rtt_ms: number | null;
  last_action: string;
  total_checks: number;
  total_recoveries: number;
  hard_reset_cooldown_remaining: number;
  config: WatchdogConfig;
}

export interface EventLog {
  id: number;
  timestamp: string;
  level: string;
  category: string;
  message: string;
  details: Record<string, unknown>;
}

export interface FullStatus {
  mode: "hardware" | "mock";
  connection_state: string;
  uptime_seconds: number;
  modem: {
    driver: string;
    manufacturer: string;
    model: string;
    firmware: string;
    imei: string;
    port: string;
    baudrate: number;
    usb_mode: string;
    connected: boolean;
  };
  sim: {
    state: string;
    iccid: string;
    imsi: string;
  };
  network_registration: {
    registration: string;
    operator: string;
    rat_hint: string;
  };
  signal: {
    csq: number | null;
    ber: number | null;
    rssi_dbm: number | null;
    rsrp: number | null;
    rsrq: number | null;
    sinr: number | null;
    rat: string;
    band: string;
    earfcn: number | null;
    cell_id: string;
    pci: number | null;
    quality: string;
  };
  cellular_ip: string;
  pdp_ip: string;
  active_profile: ApnProfile | null;
  cellular_interface: NetworkInterface | null;
  interfaces: NetworkInterface[];
  routes: RouteEntry[];
  routing_mode: string;
  watchdog: WatchdogStatus;
  recent_logs: EventLog[];
}

export interface HardwareSettings {
  serial_port: string;
  serial_baudrate: number;
  driver_override: "auto" | "quectel" | "simcom" | "generic";
  gpio_chip: string;
  gpio_pin: number;
  gpio_pulse_seconds: number;
}

export interface DetectedPort {
  device: string;
  description: string;
  manufacturer: string;
  vid: string | null;
  pid: string | null;
  interface: string;
  is_known_modem: number;
}

export interface SimulatorState {
  sim_state: "READY" | "SIM PIN" | "SIM PUK" | "NOT INSERTED";
  sim_pin_hint: string;
  signal_preset: "EXCELLENT" | "GOOD" | "FAIR" | "POOR" | "NO_SIGNAL";
  simulate_outage: boolean;
  carrier: string;
  assigned_ip: string;
  usbnet_mode: number;
  apn: string;
  pdp_active: boolean;
  reboot_count: number;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    ...init,
  });

  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      if (typeof data?.detail === "string") {
        detail = data.detail;
      } else if (Array.isArray(data?.detail)) {
        detail = data.detail.map((d: { msg?: string }) => d.msg || "").join("; ");
      }
    } catch {
      // ignore json parse error
    }
    throw new ApiError(resp.status, detail);
  }
  return (await resp.json()) as T;
}

export const api = {
  // Auth
  me: () => request<UserInfo>("/api/auth/me"),
  login: (username: string, password: string) =>
    request<UserInfo>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<{ ok: boolean; message: string }>("/api/auth/logout", { method: "POST" }),
  changePassword: (current_password: string, new_password: string) =>
    request<{ ok: boolean; message: string }>("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),

  // Dashboard & Modem
  getStatus: () => request<FullStatus>("/api/status"),
  connectActive: () =>
    request<{ ok: boolean; message: string }>("/api/modem/connect", { method: "POST" }),
  softReboot: () =>
    request<{ ok: boolean; message: string }>("/api/modem/reboot", { method: "POST" }),
  hardResetGpio: () =>
    request<{ ok: boolean; message: string }>("/api/modem/hard-reset", { method: "POST" }),

  // SIM
  unlockSim: (pin: string) =>
    request<{ ok: boolean; message: string }>("/api/sim/unlock", {
      method: "POST",
      body: JSON.stringify({ pin }),
    }),
  setSimPinLock: (enabled: boolean, pin: string) =>
    request<{ ok: boolean; message: string }>("/api/sim/pin-lock", {
      method: "POST",
      body: JSON.stringify({ enabled, pin }),
    }),
  changeSimPin: (old_pin: string, new_pin: string) =>
    request<{ ok: boolean; message: string }>("/api/sim/change-pin", {
      method: "POST",
      body: JSON.stringify({ old_pin, new_pin }),
    }),

  // Profiles
  listProfiles: () => request<ApnProfile[]>("/api/profiles"),
  createProfile: (payload: Omit<ApnProfile, "id" | "is_preset" | "is_active" | "created_at" | "updated_at">) =>
    request<ApnProfile>("/api/profiles", { method: "POST", body: JSON.stringify(payload) }),
  updateProfile: (
    id: number,
    payload: Omit<ApnProfile, "id" | "is_preset" | "is_active" | "created_at" | "updated_at">
  ) => request<ApnProfile>(`/api/profiles/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteProfile: (id: number) =>
    request<{ ok: boolean; message: string }>(`/api/profiles/${id}`, { method: "DELETE" }),
  applyProfile: (id: number) =>
    request<ProfileApplyResponse>(`/api/profiles/${id}/apply`, { method: "POST" }),

  // Network
  getNetwork: () =>
    request<{
      backend: string;
      config: NetworkConfig;
      usb_mode: string;
      interfaces: NetworkInterface[];
      routes: RouteEntry[];
    }>("/api/network"),
  updateNetworkConfig: (cfg: NetworkConfig) =>
    request<{ ok: boolean; message: string }>("/api/network/config", {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
  setUsbMode: (mode: "ECM" | "QMI" | "MBIM" | "RNDIS", reboot_now: boolean) =>
    request<{ ok: boolean; message: string }>("/api/network/usb-mode", {
      method: "POST",
      body: JSON.stringify({ mode, reboot_now }),
    }),

  // Watchdog & Logs
  getWatchdog: () => request<WatchdogStatus>("/api/watchdog"),
  updateWatchdog: (cfg: WatchdogConfig) =>
    request<{ ok: boolean; message: string }>("/api/watchdog/config", {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
  runWatchdogNow: () => request<WatchdogStatus>("/api/watchdog/check-now", { method: "POST" }),
  listLogs: (params?: { limit?: number; category?: string; level?: string; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.category && params.category !== "ALL") qs.set("category", params.category);
    if (params?.level && params.level !== "ALL") qs.set("level", params.level);
    if (params?.search) qs.set("search", params.search);
    return request<{ logs: EventLog[]; count: number }>(`/api/watchdog/logs?${qs.toString()}`);
  },
  clearLogs: () => request<{ ok: boolean; message: string }>("/api/watchdog/logs", { method: "DELETE" }),
  exportDiagnostics: () => request<Record<string, unknown>>("/api/watchdog/diagnostics-export"),

  // Console & Diagnostics
  sendAt: (command: string, timeout = 5) =>
    request<{
      command: string;
      ok: boolean;
      lines: string[];
      raw: string;
      error: string | null;
      duration_ms: number;
    }>("/api/console/at", { method: "POST", body: JSON.stringify({ command, timeout }) }),
  pingTest: (target: string, count: number, interfaceName?: string) =>
    request<{
      ok: boolean;
      target: string;
      interface: string | null;
      transmitted: number;
      received: number;
      loss_percent: number;
      avg_ms: number | null;
      output: string;
    }>("/api/console/ping", {
      method: "POST",
      body: JSON.stringify({ target, count, interface: interfaceName || null }),
    }),
  dnsTest: (hostname: string) =>
    request<{
      ok: boolean;
      hostname: string;
      addresses: string[];
      duration_ms: number;
      error: string | null;
    }>("/api/console/dns", { method: "POST", body: JSON.stringify({ hostname }) }),

  // Hardware Settings
  getHardwareSettings: () =>
    request<{
      mode: string;
      hardware: HardwareSettings;
      active_port: string;
      active_driver: string;
      detected_ports: DetectedPort[];
    }>("/api/settings/hardware"),
  updateHardwareSettings: (hw: HardwareSettings) =>
    request<{ ok: boolean; message: string }>("/api/settings/hardware", {
      method: "PUT",
      body: JSON.stringify(hw),
    }),

  // Simulator (Mock Mode)
  getSimulator: () => request<{ enabled: boolean; state?: SimulatorState }>("/api/simulator"),
  updateSimulator: (payload: Record<string, unknown>) =>
    request<{ enabled: boolean; state: SimulatorState }>("/api/simulator", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
