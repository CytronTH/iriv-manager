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
  wifi_available?: boolean;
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
  port_kind?: "cellular_modem" | "onboard_serial" | "usb_serial";
}

export interface BoardCapabilities {
  has_wifi: boolean;
  has_ai_hat_slot: boolean;
  has_rtc_pcf85063: boolean;
  has_adc_ads1115: boolean;
  has_rs232: boolean;
  has_pwm_lighting: boolean;
  has_minipcie_reset_gpio5: boolean;
}

export interface AiHatInfo {
  detected: boolean;
  architecture: string;
  model: string;
  firmware: string;
  board_name: string;
}

export interface NodeRedServiceStatus {
  service_name: string;
  installed: boolean;
  active: boolean;
  active_state: string;
  enabled: boolean;
  enabled_state: string;
  pid: number | null;
  memory_mb: number | null;
  port: number;
  flows_path: string;
  can_manage: boolean;
  has_custom_flows?: boolean;
  custom_tabs?: string[];
  custom_node_count?: number;
  oled_conflict?: boolean;
  wifi_conflict?: boolean;
}

export interface SystemInfo {
  hostname: string;
  board_model: string;
  board_family?: "picontrol" | "edgeai" | "unknown";
  som_model?: "CM4" | "CM5" | "Unknown";
  board_sku?: string;
  capabilities?: BoardCapabilities;
  serial_number?: string;
  ai_hat?: AiHatInfo;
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
    current_page?: string;
    driver?: string;
    i2c_bus?: number;
    i2c_address?: string;
    resolution?: string;
    driver_ready?: boolean;
    nodered_taken_over?: boolean;
    nodered_conflict?: boolean;
    preview_data_url?: string;
    preview_theme?: "cyan" | "white" | "yellow_blue";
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
  nodered_service?: NodeRedServiceStatus;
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

export interface UpdaterBuildInfo {
  version: string;
  commit_sha: string;
  commit_short: string;
  branch: string;
  channel: string;
  repo: string;
  installed_at: string | null;
  updated_via: string;
}

export interface UpdaterConfig {
  enabled: boolean;
  check_interval_hours: number;
  auto_install: boolean;
  maintenance_window: string;
  channel: "release" | "branch";
  branch: string;
  github_repo: string;
}

export interface UpdaterLatestInfo {
  channel: "release" | "branch";
  version: string;
  tag: string;
  target: string;
  commit_sha: string;
  commit_short: string;
  published_at: string | null;
  release_notes: string;
  html_url: string;
  tarball_url: string;
  sha256: string;
}

export interface UpdaterJobStatus {
  action: "none" | "update" | "rollback";
  state: "idle" | "running" | "succeeded" | "failed" | "rolled_back";
  phase: string;
  progress: number;
  message: string;
  error: string;
  from_version: string;
  to_version: string;
  channel: string;
  target: string;
  backup_id: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface UpdaterBackupItem {
  id: string;
  version: string;
  commit_sha: string;
  commit_short: string;
  created_at: string | null;
  before_updating_to?: string;
  has_db_backup?: boolean;
}

export interface UpdaterStatus {
  mode: "hardware" | "mock";
  current: UpdaterBuildInfo;
  config: UpdaterConfig;
  update_available: boolean;
  latest: UpdaterLatestInfo | null;
  last_check_at: string | null;
  last_check_error: string;
  check_note: string;
  job: UpdaterJobStatus;
  backups: UpdaterBackupItem[];
  updater_ready: boolean;
  systemd_run_available: boolean;
  update_script_path: string;
  scheduler_running: boolean;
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
  rebootSystem: () =>
    request<{ ok: boolean; message: string; data: Record<string, unknown> }>("/api/system/power/reboot", {
      method: "POST",
    }),
  shutdownSystem: () =>
    request<{ ok: boolean; message: string; data: Record<string, unknown> }>("/api/system/power/shutdown", {
      method: "POST",
    }),
  getNodeRedServiceStatus: () => request<NodeRedServiceStatus>("/api/system/nodered"),
  disableNodeRedService: () =>
    request<{ ok: boolean; message: string; data: { status: NodeRedServiceStatus } }>("/api/system/nodered/disable", {
      method: "POST",
    }),
  enableNodeRedService: () =>
    request<{ ok: boolean; message: string; data: { status: NodeRedServiceStatus } }>("/api/system/nodered/enable", {
      method: "POST",
    }),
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

  // System Auto-Updater
  getHealth: () =>
    request<{ app: string; status: string; version: string; commit: string; mode: string }>("/api/health"),
  getUpdaterStatus: () => request<UpdaterStatus>("/api/updater/status"),
  checkUpdatesNow: () => request<UpdaterStatus>("/api/updater/check", { method: "POST" }),
  updateUpdaterConfig: (payload: Partial<UpdaterConfig>) =>
    request<{ ok: boolean; message: string; data: UpdaterConfig }>("/api/updater/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  applyUpdateNow: (force = false) =>
    request<UpdaterStatus>("/api/updater/apply", {
      method: "POST",
      body: JSON.stringify({ force }),
    }),
  rollbackVersion: (backup_id: string, restore_db = false) =>
    request<UpdaterStatus>("/api/updater/rollback", {
      method: "POST",
      body: JSON.stringify({ backup_id, restore_db }),
    }),
  getUpdaterLogs: (tail = 200) =>
    request<{ lines: string[]; count: number }>(`/api/updater/logs?tail=${tail}`),

  // OLED Display Controller
  getOledStatus: () => request<OledStatus>("/api/oled/status"),
  updateOledConfig: (payload: Partial<OledConfigPatch>) =>
    request<{ ok: boolean; message: string; data: { config: OledConfig } }>("/api/oled/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  updateOledHardware: (payload: OledHardwareConfig) =>
    request<{ ok: boolean; message: string; data: { hardware: OledHardwareConfig } }>("/api/oled/hardware", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  scanOledI2c: () =>
    request<{ ok: boolean; buses: OledI2cBusScan[] }>("/api/oled/hardware/scan", {
      method: "POST",
    }),
  controlOled: (payload: {
    action:
      | "power_on"
      | "power_off"
      | "wake"
      | "sleep"
      | "next_page"
      | "prev_page"
      | "goto_page"
      | "test_pattern"
      | "simulate_button";
    page_id?: OledPageId;
    press_type?: "short" | "long" | "shutdown_hold";
  }) =>
    request<{ ok: boolean; message: string; data: Record<string, unknown> }>("/api/oled/control", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  uploadOledLogo: (payload: { image_b64: string; threshold: number; dither: boolean; invert: boolean }) =>
    request<{ ok: boolean; message: string; data: { logo: OledLogoConfig } }>("/api/oled/logo", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteOledLogo: () =>
    request<{ ok: boolean; message: string }>("/api/oled/logo", {
      method: "DELETE",
    }),
  takeoverNodeRedOled: () =>
    request<{ ok: boolean; message: string; data: Record<string, unknown> }>("/api/oled/nodered/takeover", {
      method: "POST",
    }),
  restoreNodeRedOled: () =>
    request<{ ok: boolean; message: string; data: Record<string, unknown> }>("/api/oled/nodered/restore", {
      method: "POST",
    }),
  pushOledMessage: (payload: {
    title: string;
    message?: string;
    lines?: string[];
    ttl_seconds?: number;
    priority?: "normal" | "alert";
    wake_screen?: boolean;
    buzzer_pattern?: BuzzerPatternName;
  }) =>
    request<{ ok: boolean; message: string; data: Record<string, unknown> }>("/api/oled/push", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  clearOledPush: () =>
    request<{ ok: boolean; message: string }>("/api/oled/push", {
      method: "DELETE",
    }),
  regenerateOledApiKey: () =>
    request<{ ok: boolean; message: string; data: { api_key: string } }>("/api/oled/push-api/regenerate-key", {
      method: "POST",
    }),

  // OLED Buzzer & Alarms
  buzzerBeep: (payload: { pattern?: BuzzerPatternName; duration_ms?: number; repeat?: number; gap_ms?: number }) =>
    request<{ ok: boolean; message: string; data: { buzzer: BuzzerStatus } }>("/api/oled/buzzer/beep", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  buzzerSilence: () =>
    request<{ ok: boolean; message: string; data: { buzzer: BuzzerStatus } }>("/api/oled/buzzer/silence", {
      method: "POST",
    }),
  getOledAlarms: () => request<AlarmsOverview>("/api/oled/alarms"),
  triggerOledAlarm: (payload: {
    title: string;
    message?: string;
    lines?: string[];
    severity?: "warning" | "critical";
    buzzer_pattern?: BuzzerPatternName;
    buzzer_repeat_interval?: number;
    ttl_seconds?: number;
    show_on_oled?: boolean;
  }) =>
    request<{ ok: boolean; message: string; data: { alarm: ActiveAlarm } }>("/api/oled/alarms/trigger", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  ackOledAlarms: (alarm_id?: string | null) =>
    request<{ ok: boolean; message: string }>("/api/oled/alarms/ack", {
      method: "POST",
      body: JSON.stringify({ alarm_id: alarm_id ?? null }),
    }),
  createAlarmRule: (payload: Omit<AlarmRule, "id" | "created_at" | "updated_at">) =>
    request<{ ok: boolean; message: string; data: { rule: AlarmRule } }>("/api/oled/alarms/rules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateAlarmRule: (ruleId: number, payload: Partial<Omit<AlarmRule, "id" | "created_at" | "updated_at">>) =>
    request<{ ok: boolean; message: string; data: { rule: AlarmRule } }>(`/api/oled/alarms/rules/${ruleId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteAlarmRule: (ruleId: number) =>
    request<{ ok: boolean; message: string }>(`/api/oled/alarms/rules/${ruleId}`, {
      method: "DELETE",
    }),
  testAlarmRule: (ruleId: number) =>
    request<{ ok: boolean; message: string; data: { alarm: ActiveAlarm } }>(`/api/oled/alarms/rules/${ruleId}/test`, {
      method: "POST",
    }),

  // v1.2 System Identity, Timezone & Hardware RTC
  getTimeIdentity: () => request<TimeIdentityInfo>("/api/system/time-identity"),
  getTimezones: () => request<{ timezones: string[] }>("/api/system/timezones"),
  updateHostname: (hostname: string) =>
    request<{ ok: boolean; message: string; data: TimeIdentityInfo }>("/api/system/hostname", {
      method: "PUT",
      body: JSON.stringify({ hostname }),
    }),
  updateTimeConfig: (payload: { timezone: string; ntp_enabled: boolean; manual_time_iso?: string | null }) =>
    request<{ ok: boolean; message: string; data: TimeIdentityInfo }>("/api/system/time", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  syncHardwareRtc: (direction: "system_to_rtc" | "rtc_to_system") =>
    request<{ ok: boolean; message: string; data: TimeIdentityInfo }>("/api/system/rtc/sync", {
      method: "POST",
      body: JSON.stringify({ direction }),
    }),

  // v1.2 Config Backup, Restore & Clone Profile
  exportBackup: (payload: { mode: "clone" | "full_encrypted"; passphrase?: string; include_sections?: string[] }) =>
    request<{ ok: boolean; bundle: Record<string, unknown> }>("/api/backup/export", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  previewBackupRestore: (bundle: Record<string, unknown>, passphrase = "") =>
    request<BackupPreviewResult>("/api/backup/preview", {
      method: "POST",
      body: JSON.stringify({ bundle, passphrase }),
    }),
  applyBackupRestore: (bundle: Record<string, unknown>, passphrase = "", sections?: string[]) =>
    request<{ ok: boolean; message: string; data: { applied_sections: string[]; pre_restore_snapshot: string } }>(
      "/api/backup/restore",
      {
        method: "POST",
        body: JSON.stringify({ bundle, passphrase, sections }),
      }
    ),

  // v1.2 Telemetry History & Monthly SIM Data Quota
  getTelemetryHistory: (range: "24h" | "7d" | "30d" = "24h") =>
    request<TelemetryHistoryResponse>(`/api/telemetry/history?range=${range}`),
  getSimQuota: () => request<SimQuotaStatus>("/api/telemetry/quota"),
  updateSimQuota: (payload: {
    enabled: boolean;
    quota_enabled: boolean;
    quota_gb: number;
    reset_day: number;
    warn_percent: number;
    crit_percent: number;
  }) =>
    request<{ ok: boolean; message: string; data: SimQuotaStatus }>("/api/telemetry/quota", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  resetSimQuota: () =>
    request<{ ok: boolean; message: string; data: SimQuotaStatus }>("/api/telemetry/quota/reset", {
      method: "POST",
    }),

  // v1.2 Unified Notifications & 4G SMS
  listNotificationChannels: () => request<{ channels: NotificationChannel[] }>("/api/notifications/channels"),
  createNotificationChannel: (payload: Omit<NotificationChannel, "id" | "created_at" | "updated_at">) =>
    request<{ ok: boolean; channel: NotificationChannel }>("/api/notifications/channels", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateNotificationChannel: (
    id: number,
    payload: Partial<Omit<NotificationChannel, "id" | "created_at" | "updated_at">>
  ) =>
    request<{ ok: boolean; channel: NotificationChannel }>(`/api/notifications/channels/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteNotificationChannel: (id: number) =>
    request<{ ok: boolean; message: string }>(`/api/notifications/channels/${id}`, { method: "DELETE" }),
  testNotificationChannel: (id: number) =>
    request<{ ok: boolean; message: string }>(`/api/notifications/channels/${id}/test`, { method: "POST" }),
  listNotificationQueue: (status = "all", limit = 100) =>
    request<{ items: NotificationQueueItem[] }>(`/api/notifications/queue?status=${encodeURIComponent(status)}&limit=${limit}`),
  retryNotificationQueue: () =>
    request<{ ok: boolean; message: string }>("/api/notifications/queue/retry", { method: "POST" }),
  getSmsConfig: () => request<{ config: SmsRemoteConfig; mode: "hardware" | "mock" }>("/api/notifications/sms/config"),
  updateSmsConfig: (payload: SmsRemoteConfig) =>
    request<{ ok: boolean; message: string; data: { config: SmsRemoteConfig } }>("/api/notifications/sms/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  listSmsMessages: (limit = 100) => request<{ messages: SmsMessageItem[] }>(`/api/notifications/sms/messages?limit=${limit}`),
  sendSms: (phone: string, message: string) =>
    request<{ ok: boolean; message: string }>("/api/notifications/sms/send", {
      method: "POST",
      body: JSON.stringify({ phone, message }),
    }),
  simulateInboundSms: (phone: string, message: string) =>
    request<{ ok: boolean; message: string; data: { results: { command: string; reply: string }[] } }>(
      "/api/notifications/sms/simulate-inbound",
      {
        method: "POST",
        body: JSON.stringify({ phone, message }),
      }
    ),

  // v1.2 Systemd Services, Live System Logs & Docker
  listSystemdUnits: () => request<{ units: SystemdUnitInfo[]; pinned_units: string[] }>("/api/services/units"),
  pinSystemdUnit: (unit: string) =>
    request<{ ok: boolean; message: string; data: { pinned_units: string[] } }>("/api/services/units/pin", {
      method: "POST",
      body: JSON.stringify({ unit }),
    }),
  unpinSystemdUnit: (unit: string) =>
    request<{ ok: boolean; message: string }>(`/api/services/units/pin/${encodeURIComponent(unit)}`, {
      method: "DELETE",
    }),
  controlSystemdUnit: (unit: string, action: "start" | "stop" | "restart" | "enable" | "disable") =>
    request<{ ok: boolean; message: string }>(`/api/services/units/${encodeURIComponent(unit)}/${action}`, {
      method: "POST",
    }),
  getSystemLogs: (params?: { unit?: string; priority?: string; lines?: number; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.unit) qs.set("unit", params.unit);
    if (params?.priority) qs.set("priority", params.priority);
    if (params?.lines) qs.set("lines", String(params.lines));
    if (params?.search) qs.set("search", params.search);
    return request<{ entries: JournalLogEntry[]; count: number }>(`/api/services/logs?${qs.toString()}`);
  },
  getDockerOverview: () => request<DockerOverview>("/api/services/docker"),
  controlDockerContainer: (containerId: string, action: "start" | "stop" | "restart") =>
    request<{ ok: boolean; message: string }>(
      `/api/services/docker/${encodeURIComponent(containerId)}/${action}`,
      { method: "POST" }
    ),
  getDockerContainerLogs: (containerId: string, tail = 200) =>
    request<{ ok: boolean; container_id: string; name?: string; logs: string }>(
      `/api/services/docker/${encodeURIComponent(containerId)}/logs?tail=${tail}`
    ),
};

export type OledPageId =
  | "system"
  | "network"
  | "cellular"
  | "remote"
  | "custom_text"
  | "wifi_ap"
  | "qr_code"
  | "logo";

export interface OledHardwareConfig {
  i2c_bus: number;
  i2c_address: string;
  driver: "ssd1306" | "sh1106";
  width: 128;
  height: 32 | 64;
  rotation: 0 | 180;
}

export interface OledPageItem {
  id: OledPageId;
  enabled: boolean;
}

export interface OledDisplayConfig {
  contrast: number;
  invert: boolean;
  preview_theme: "cyan" | "white" | "yellow_blue";
  dim_after_seconds: number;
  dim_contrast: number;
  sleep_after_seconds: number;
  pixel_shift: boolean;
  splash_enabled: boolean;
  splash_seconds: number;
  cycle_seconds: number;
  pages: OledPageItem[];
}

export interface OledCustomTextConfig {
  title: string;
  lines: string[];
}

export interface OledQrConfig {
  source: "webui" | "wifi_ap" | "remote" | "custom";
  webui_interface: "wlan0" | "eth0" | "eth1" | "cellular" | "auto";
  custom_content: string;
  label: string;
  show_wifi_password?: boolean;
}

export interface LiveWifiApInfo {
  active: boolean;
  ssid: string;
  password?: string;
  password_set: boolean;
  ip: string;
  source: string;
}

export interface WebUiQrTargets {
  selected_interface: "wlan0" | "eth0" | "eth1" | "cellular" | "auto";
  resolved_interface: string;
  resolved_ip: string;
  resolved_url: string;
  port: number;
  ips: {
    wlan0: string;
    eth0: string;
    eth1: string;
    cellular: string;
  };
}

export interface OledLogoConfig {
  has_custom_logo: boolean;
  threshold: number;
  dither: boolean;
  invert: boolean;
  image_b64: string;
}

export interface OledButtonConfig {
  enabled: boolean;
  gpio_chip: string;
  gpio_pin: number;
  active_low: boolean;
  long_press_ms: number;
  short_press_action: "next_page" | "wake_only";
  long_press_action: "toggle_power" | "show_qr" | "show_network";
  shutdown_hold_enabled: boolean;
  shutdown_hold_ms: number;
}

export type BuzzerPatternName =
  | "none"
  | "click"
  | "long_click"
  | "single"
  | "double"
  | "triple"
  | "warning"
  | "alarm"
  | "sos"
  | "continuous_pulse";

export interface OledBuzzerConfig {
  enabled: boolean;
  gpio_chip: string;
  gpio_pin: number;
  active_high: boolean;
  beep_on_button: boolean;
  button_short_ms: number;
  button_long_ms: number;
  mute: boolean;
}

export interface BuzzerStatus {
  enabled: boolean;
  mute: boolean;
  gpio_chip: string;
  gpio_pin: number;
  active_high: boolean;
  beep_on_button: boolean;
  is_sounding: boolean;
  beep_count: number;
  last_pattern: string;
  last_error: string;
}

export type AlarmMetricName =
  | "temperature_c"
  | "cpu_percent"
  | "memory_percent"
  | "disk_percent"
  | "cellular_connected"
  | "cellular_rsrp"
  | "watchdog_failures"
  | "eth0_up"
  | "sim_data_used_percent";

export type AlarmOperatorName = ">" | ">=" | "<" | "<=" | "==" | "!=";

export interface AlarmRule {
  id: number;
  name: string;
  enabled: boolean;
  metric: AlarmMetricName;
  operator: AlarmOperatorName;
  threshold: number;
  duration_seconds: number;
  cooldown_seconds: number;
  severity: "warning" | "critical";
  oled_title: string;
  oled_message: string;
  show_on_oled: boolean;
  oled_ttl_seconds: number;
  buzzer_pattern: BuzzerPatternName;
  buzzer_repeat_interval: number;
  notify_channel_ids?: number[];
  created_at: string;
  updated_at: string;
}

export interface ActiveAlarm {
  id: string;
  source: string;
  rule_id: number | null;
  rule_name: string;
  title: string;
  message: string;
  lines: string[];
  severity: "warning" | "critical";
  show_on_oled: boolean;
  buzzer_pattern: BuzzerPatternName;
  buzzer_repeat_interval: number;
  value: number | null;
  triggered_at: string;
  ttl_seconds: number;
  remaining_seconds: number | null;
  acknowledged: boolean;
}

export interface AlarmsOverview {
  active_alarms: ActiveAlarm[];
  rules: AlarmRule[];
  metrics_snapshot: Record<string, number | null>;
  buzzer: BuzzerStatus;
}

export interface OledPushApiConfig {
  enabled: boolean;
  api_key: string;
  allow_localhost_no_key: boolean;
  default_ttl_seconds: number;
}

export interface OledNodeRedNodeMatch {
  id: string;
  type: string;
  name: string;
  tab_name: string;
  reason: string;
  disabled: boolean;
}

export interface OledNodeRedStatus {
  detected: boolean;
  active_conflict: boolean;
  taken_over: boolean;
  released_to_nodered: boolean;
  auto_takeover: boolean;
  flows_path: string;
  backup_path: string;
  nodered_service_active: boolean;
  detected_hw_hint: Record<string, unknown>;
  matched_nodes: OledNodeRedNodeMatch[];
}

export interface OledConfig {
  enabled: boolean;
  power_on: boolean;
  hardware: OledHardwareConfig;
  display: OledDisplayConfig;
  custom_text: OledCustomTextConfig;
  qr_code: OledQrConfig;
  logo: OledLogoConfig;
  button: OledButtonConfig;
  buzzer: OledBuzzerConfig;
  push_api: OledPushApiConfig;
  nodered_takeover: {
    auto_takeover: boolean;
    released_to_nodered: boolean;
    taken_over: boolean;
    flows_path: string;
    backup_path: string;
    disabled_node_ids: string[];
    taken_over_at: string | null;
  };
}

export interface OledConfigPatch {
  enabled: boolean;
  power_on: boolean;
  display: OledDisplayConfig;
  custom_text: OledCustomTextConfig;
  qr_code: OledQrConfig;
  button: OledButtonConfig;
  buzzer: OledBuzzerConfig;
  push_api: Omit<OledPushApiConfig, "api_key">;
  auto_takeover: boolean;
}

export interface OledOverrideState {
  title: string;
  lines: string[];
  priority: "normal" | "alert";
  remaining_seconds: number;
  ttl_seconds: number;
  source: string;
}

export interface OledI2cBusScan {
  bus: number;
  device_path: string;
  devices: {
    address: string;
    decimal: number;
    label: string;
    is_oled: boolean;
    in_use_by_kernel?: boolean;
  }[];
  error: string;
}

export interface OledStatus {
  mode: "hardware" | "mock";
  wifi_available?: boolean;
  live_wifi_ap?: LiveWifiApInfo;
  state: "ACTIVE" | "DIMMED" | "SLEEPING" | "OFF" | "RELEASED";
  current_page: string;
  driver_ready: boolean;
  driver_name: string;
  frames_pushed: number;
  last_error: string;
  button_running: boolean;
  button_chip: string;
  button_press_count: number;
  button_last_error: string;
  buzzer: BuzzerStatus;
  active_alarms: ActiveAlarm[];
  active_override: OledOverrideState | null;
  webui_qr_targets?: WebUiQrTargets;
  nodered: OledNodeRedStatus;
  config: OledConfig;
  preview_data_url: string;
}

// ── v1.2 Types ────────────────────────────────────────────────────────────────
export interface RtcStatusInfo {
  present: boolean;
  device: string;
  chip_name: string;
  rtc_time: string | null;
  drift_seconds: number | null;
  battery_ok: boolean | null;
}

export interface TimeIdentityInfo {
  hostname: string;
  timezone: string;
  ntp_enabled: boolean;
  ntp_synchronized: boolean;
  system_time_utc: string;
  rtc: RtcStatusInfo;
}

export interface BackupPreviewResult {
  ok: boolean;
  mode: "clone" | "full_encrypted";
  encrypted: boolean;
  app_version: string;
  exported_at: string;
  source_board: {
    board_sku?: string;
    board_family?: string;
    hostname?: string;
  };
  available_sections: string[];
  summary: Record<string, Record<string, unknown>>;
  warnings: string[];
}

export interface TelemetrySample {
  resolution: string;
  ts_epoch: number;
  cpu_pct: number | null;
  mem_pct: number | null;
  disk_pct: number | null;
  temp_c: number | null;
  rsrp: number | null;
  sinr: number | null;
  cellular_up: boolean;
  wan_up: boolean;
  cell_rx_bytes: number;
  cell_tx_bytes: number;
}

export interface TelemetryHistoryResponse {
  range: "24h" | "7d" | "30d";
  resolution: string;
  summary: {
    count: number;
    avg_cpu_pct: number | null;
    max_temp_c: number | null;
    avg_rsrp: number | null;
    cellular_uptime_pct: number | null;
    wan_uptime_pct: number | null;
  };
  samples: TelemetrySample[];
}

export interface SimQuotaStatus {
  config: {
    enabled: boolean;
    sample_interval_seconds: number;
    quota_enabled: boolean;
    quota_gb: number;
    reset_day: number;
    warn_percent: number;
    crit_percent: number;
  };
  billing_cycle: string;
  rx_bytes: number;
  tx_bytes: number;
  total_bytes: number;
  used_gb: number;
  quota_gb: number;
  used_percent: number;
  status: "ok" | "warning" | "critical" | "disabled";
  updated_at: string | null;
}

export type NotificationChannelType = "telegram" | "line" | "webhook" | "mqtt" | "smtp" | "sms";

export interface NotificationChannel {
  id: number;
  name: string;
  channel_type: NotificationChannelType;
  enabled: boolean;
  config: Record<string, unknown>;
  events: string[];
  min_severity: "info" | "warning" | "critical";
  created_at: string;
  updated_at: string;
}

export interface NotificationQueueItem {
  id: number;
  channel_id: number;
  channel_name: string;
  channel_type: string;
  event_type: string;
  severity: string;
  title: string;
  message: string;
  status: "pending" | "sent" | "failed" | "dead";
  attempts: number;
  max_attempts: number;
  next_retry_at: string | null;
  last_error: string;
  created_at: string;
  sent_at: string | null;
}

export interface SmsRemoteConfig {
  enabled: boolean;
  whitelist: string[];
  pin: string;
  allow_status: boolean;
  allow_reboot: boolean;
  allow_4g_reset: boolean;
  allow_tunnel: boolean;
  poll_interval_seconds: number;
}

export interface SmsMessageItem {
  id: number;
  direction: "in" | "out";
  phone: string;
  body: string;
  status: string;
  command_executed: string;
  created_at: string;
}

export interface SystemdUnitInfo {
  unit: string;
  description: string;
  installed: boolean;
  active_state: string;
  sub_state: string;
  enabled: boolean;
  pid: number | null;
  memory_mb: number | null;
  protected: boolean;
  pinned: boolean;
}

export interface JournalLogEntry {
  timestamp: string;
  unit: string;
  priority: string;
  pid: number | null;
  message: string;
}

export interface DockerContainerInfo {
  id: string;
  name: string;
  image: string;
  state: string;
  status: string;
  cpu_percent: string;
  mem_usage: string;
  ports: string;
}

export interface DockerOverview {
  available: boolean;
  version: string;
  containers: DockerContainerInfo[];
}
