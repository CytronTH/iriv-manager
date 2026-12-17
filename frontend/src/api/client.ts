export interface UserInfo {
  username: string;
  must_change_password: boolean;
  mode: "hardware" | "mock";
  role: "admin" | "support";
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

export interface WanPriorityItem {
  interface: string;
  enabled: boolean;
  custom_metric: number;
}

export interface WanPlanEntry {
  key: string;
  interface: string;
  rank: number;
  enabled: boolean;
  configured_enabled: boolean;
  blocked_reason: string;
  metric: number;
}

export interface StaticRouteEntry {
  id: string;
  destination: string;
  gateway: string;
  interface: string;
  metric: number;
  comment: string;
}

export interface DhcpReservation {
  mac: string;
  ip: string;
  hostname: string;
}

export interface DhcpServerConfig {
  gateway_ip: string;
  prefix_length: number;
  range_start: string;
  range_end: string;
  lease_time: string;
  dns_servers: string[];
  internet_mode: "isolated" | "auto_wan" | "pin_wan";
  pinned_wan: string;
  reservations: DhcpReservation[];
}

export interface InterfacePortConfig {
  mode: "dhcp_client" | "static" | "router";
  static_ip: string;
  prefix_length: number;
  gateway: string;
  dns_servers: string[];
  dhcp?: DhcpServerConfig | null;
}

export interface WifiConfig {
  interface: string;
  mode: "ap" | "client" | "disabled";
  ap_ssid: string;
  ap_password: string;
  ap_band: "bg" | "a";
  ap_channel: number;
  ap_dhcp?: DhcpServerConfig | null;
  client_ssid: string;
  client_password: string;
}

export interface NodeRedMatchedNode {
  id: string;
  name: string;
  tab_name: string;
  command: string;
  disabled: boolean;
}

export interface NodeRedHotspotStatus {
  detected: boolean;
  active_conflict: boolean;
  taken_over: boolean;
  flows_path: string;
  backup_path: string;
  nodered_service_active: boolean;
  matched_nodes: NodeRedMatchedNode[];
}

export interface DhcpLease {
  interface: string;
  mac: string;
  ip: string;
  hostname: string;
  expires_at: string | null;
  is_static: boolean;
}

export interface WifiScanResult {
  ssid: string;
  signal: number;
  security: string;
  in_use: boolean;
  freq: string;
}

export interface BoardNetworkConfig {
  wan_priority: WanPriorityItem[];
  use_custom_metrics: boolean;
  static_routes: StaticRouteEntry[];
  interfaces: Record<string, InterfacePortConfig>;
  wifi: WifiConfig;
  nodered_takeover: {
    taken_over: boolean;
    flows_path: string;
    backup_path: string;
    disabled_node_ids: string[];
    taken_over_at: string | null;
  };
}

export interface NetworkStateResponse {
  backend: string;
  config: NetworkConfig;
  usb_mode: string;
  interfaces: NetworkInterface[];
  routes: RouteEntry[];
  board_network: BoardNetworkConfig;
  wan_plan: Record<string, WanPlanEntry>;
  nodered_hotspot: NodeRedHotspotStatus;
  dhcp_leases: Record<string, DhcpLease[]>;
  client_ip: string;
  client_interface: string | null;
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
  soft_reboot_cooldown_remaining?: number;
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

export interface SystemInfo {
  hostname: string;
  board_model: string;
  os_name: string;
  kernel: string;
  architecture: string;
  cpu_cores: number;
  cpu_percent: number;
  load_avg: number[];
  memory_total_mb: number;
  memory_used_mb: number;
  memory_percent: number;
  disk_total_gb: number;
  disk_used_gb: number;
  disk_percent: number;
  temperature_c: number | null;
  system_uptime_seconds: number;
  service_uptime_seconds: number;
}

export interface ModuleOverviewItem {
  id: string;
  name: string;
  enabled: boolean;
  status: string;
  summary: {
    cellular_ip?: string;
    carrier?: string;
    rat?: string;
    band?: string;
    signal_quality?: string;
    rsrp?: number | null;
    active_apn?: string;
    active_profile_name?: string;
    sim_state?: string;
    modem_model?: string;
    watchdog_enabled?: boolean;
    watchdog_action?: string;
    tunnel_state?: string;
    tunnel_mode?: string | null;
    public_url?: string;
    remaining_seconds?: number;
    cloudflared_installed?: boolean;
    active_terminals?: number;
  };
}

export interface RemoteStatus {
  state: "stopped" | "starting" | "running" | "error";
  mode: "quick" | "named" | null;
  app_mode: "hardware" | "mock";
  public_url: string;
  started_at: string | null;
  expires_at: string | null;
  remaining_seconds: number;
  duration_minutes: number;
  support_access_enabled: boolean;
  support_username: string;
  support_passcode: string;
  cloudflared_installed: boolean;
  cloudflared_path: string;
  cloudflared_version: string;
  has_named_token: boolean;
  named_hostname_hint: string;
  default_duration_minutes: number;
  default_enable_support_passcode: boolean;
  error: string;
  logs: string[];
  active_terminals: number;
  hostname: string;
}

export interface SystemOverview {
  app: string;
  version: string;
  mode: "hardware" | "mock";
  system: SystemInfo;
  modules: ModuleOverviewItem[];
  interfaces: NetworkInterface[];
  recent_logs: EventLog[];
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

  // System Overview & Hardware
  getSystemOverview: () => request<SystemOverview>("/api/system/overview"),
  getHardwareSettings: () =>
    request<{
      mode: string;
      hardware: HardwareSettings;
      active_port: string;
      active_driver: string;
      detected_ports: DetectedPort[];
    }>("/api/system/hardware"),
  updateHardwareSettings: (hw: HardwareSettings) =>
    request<{ ok: boolean; message: string }>("/api/system/hardware", {
      method: "PUT",
      body: JSON.stringify(hw),
    }),

  // Cellular Dashboard & Modem
  getStatus: () => request<FullStatus>("/api/cellular/status"),
  connectActive: () =>
    request<{ ok: boolean; message: string }>("/api/cellular/connect", { method: "POST" }),
  softReboot: () =>
    request<{ ok: boolean; message: string; data?: { cooldown_remaining?: number } }>(
      "/api/cellular/reboot",
      { method: "POST" }
    ),
  hardResetGpio: () =>
    request<{ ok: boolean; message: string }>("/api/cellular/hard-reset", { method: "POST" }),

  // SIM
  unlockSim: (pin: string) =>
    request<{ ok: boolean; message: string }>("/api/cellular/sim/unlock", {
      method: "POST",
      body: JSON.stringify({ pin }),
    }),
  setSimPinLock: (enabled: boolean, pin: string) =>
    request<{ ok: boolean; message: string }>("/api/cellular/sim/pin-lock", {
      method: "POST",
      body: JSON.stringify({ enabled, pin }),
    }),
  changeSimPin: (old_pin: string, new_pin: string) =>
    request<{ ok: boolean; message: string }>("/api/cellular/sim/change-pin", {
      method: "POST",
      body: JSON.stringify({ old_pin, new_pin }),
    }),

  // Profiles
  listProfiles: () => request<ApnProfile[]>("/api/cellular/profiles"),
  createProfile: (payload: Omit<ApnProfile, "id" | "is_preset" | "is_active" | "created_at" | "updated_at">) =>
    request<ApnProfile>("/api/cellular/profiles", { method: "POST", body: JSON.stringify(payload) }),
  updateProfile: (
    id: number,
    payload: Omit<ApnProfile, "id" | "is_preset" | "is_active" | "created_at" | "updated_at">
  ) => request<ApnProfile>(`/api/cellular/profiles/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteProfile: (id: number) =>
    request<{ ok: boolean; message: string }>(`/api/cellular/profiles/${id}`, { method: "DELETE" }),
  applyProfile: (id: number) =>
    request<ProfileApplyResponse>(`/api/cellular/profiles/${id}/apply`, { method: "POST" }),

  // Network
  getNetwork: () => request<NetworkStateResponse>("/api/cellular/network"),
  updateNetworkConfig: (cfg: NetworkConfig) =>
    request<{ ok: boolean; message: string }>("/api/cellular/network/config", {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
  setUsbMode: (mode: "ECM" | "QMI" | "MBIM" | "RNDIS", reboot_now: boolean) =>
    request<{ ok: boolean; message: string }>("/api/cellular/network/usb-mode", {
      method: "POST",
      body: JSON.stringify({ mode, reboot_now }),
    }),
  updateWanPriority: (wan_priority: WanPriorityItem[], use_custom_metrics: boolean) =>
    request<{ ok: boolean; message: string }>("/api/cellular/network/wan-priority", {
      method: "PUT",
      body: JSON.stringify({ wan_priority, use_custom_metrics }),
    }),
  addStaticRoute: (payload: Omit<StaticRouteEntry, "id">) =>
    request<{ ok: boolean; message: string }>("/api/cellular/network/static-routes", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteStaticRoute: (id: string) =>
    request<{ ok: boolean; message: string }>(`/api/cellular/network/static-routes/${id}`, {
      method: "DELETE",
    }),
  updateInterfaceConfig: (iface: string, payload: InterfacePortConfig) =>
    request<{ ok: boolean; message: string }>(`/api/cellular/network/interfaces/${iface}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  getDhcpLeases: (iface?: string) =>
    request<{ leases: Record<string, DhcpLease[]> }>(
      iface ? `/api/cellular/network/dhcp-leases?interface=${encodeURIComponent(iface)}` : "/api/cellular/network/dhcp-leases"
    ),
  scanWifi: (iface = "wlan0") =>
    request<{ interface: string; networks: WifiScanResult[] }>(
      `/api/cellular/network/wifi/scan?interface=${encodeURIComponent(iface)}`
    ),
  updateWifi: (payload: WifiConfig) =>
    request<{ ok: boolean; message: string }>("/api/cellular/network/wifi", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  takeoverNodeRedHotspot: () =>
    request<{ ok: boolean; message: string }>("/api/cellular/network/wifi/takeover-nodered", {
      method: "POST",
    }),
  restoreNodeRedHotspot: () =>
    request<{ ok: boolean; message: string }>("/api/cellular/network/wifi/restore-nodered", {
      method: "POST",
    }),

  // Watchdog & Logs
  getWatchdog: () => request<WatchdogStatus>("/api/cellular/watchdog"),
  updateWatchdog: (cfg: WatchdogConfig) =>
    request<{ ok: boolean; message: string }>("/api/cellular/watchdog/config", {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
  runWatchdogNow: () => request<WatchdogStatus>("/api/cellular/watchdog/check-now", { method: "POST" }),
  listLogs: (params?: { limit?: number; category?: string; level?: string; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.category && params.category !== "ALL") qs.set("category", params.category);
    if (params?.level && params?.level !== "ALL") qs.set("level", params.level);
    if (params?.search) qs.set("search", params.search);
    return request<{ logs: EventLog[]; count: number }>(`/api/cellular/watchdog/logs?${qs.toString()}`);
  },
  clearLogs: () => request<{ ok: boolean; message: string }>("/api/cellular/watchdog/logs", { method: "DELETE" }),
  exportDiagnostics: () => request<Record<string, unknown>>("/api/cellular/watchdog/diagnostics-export"),

  // Console & Diagnostics
  sendAt: (command: string, timeout = 5) =>
    request<{
      command: string;
      ok: boolean;
      lines: string[];
      raw: string;
      error: string | null;
      duration_ms: number;
    }>("/api/cellular/console/at", { method: "POST", body: JSON.stringify({ command, timeout }) }),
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
    }>("/api/cellular/console/ping", {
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
    }>("/api/cellular/console/dns", { method: "POST", body: JSON.stringify({ hostname }) }),

  // Simulator (Mock Mode)
  getSimulator: () => request<{ enabled: boolean; state?: SimulatorState }>("/api/cellular/simulator"),
  updateSimulator: (payload: Record<string, unknown>) =>
    request<{ enabled: boolean; state: SimulatorState }>("/api/cellular/simulator", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Remote Support (Cloudflare Tunnel & Web Terminal)
  getRemoteStatus: () => request<RemoteStatus>("/api/remote/status"),
  startTunnel: (payload: {
    mode: "quick" | "named";
    duration_minutes: number;
    enable_support_passcode: boolean;
  }) =>
    request<RemoteStatus>("/api/remote/tunnel/start", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  stopTunnel: () =>
    request<RemoteStatus>("/api/remote/tunnel/stop", {
      method: "POST",
    }),
  extendTunnel: (extra_minutes = 30) =>
    request<RemoteStatus>("/api/remote/tunnel/extend", {
      method: "POST",
      body: JSON.stringify({ extra_minutes }),
    }),
  updateRemoteConfig: (payload: {
    default_duration_minutes?: number;
    default_enable_support_passcode?: boolean;
    named_tunnel_token?: string;
    named_hostname_hint?: string;
  }) =>
    request<{ ok: boolean; message: string }>("/api/remote/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  clearNamedToken: () =>
    request<{ ok: boolean; message: string }>("/api/remote/config/token", {
      method: "DELETE",
    }),
};
