# IRIV Manager Product Roadmap (v1.2 → v1.3 → v2.0)

> **Vision:** Standard Pre-installed OS Management & Commissioning Tool for **Cytron IRIV Series** (`IRIV PiControl CM4/CM5` & `IRIV EdgeAI CM5`) — balancing out-of-the-box commissioning ease with reliable unattended production operations.

---

## Core Architectural Principles

1. **Product Boundary — Device & Infrastructure Manager + Commissioning Tool:**
   - Focuses on OS administration, connectivity/VPN, 4G LTE, hardware diagnostics/commissioning, alerting, and fleet-readiness.
   - Exposes clean **REST / MQTT APIs** so customer applications (`Node-RED`, Python, CODESYS, SCADA, Hailo AI apps) handle business logic without competition or bloat.
2. **Hardware Safety First (`On-Demand` + `Auto-Release`):**
   - Never locks customer-facing GPIO, I2C, RS485/RS232, Camera, or Hailo NPU resources in the background by default.
   - Checks process ownership conflicts before opening a Commissioning Test Session and releases ports automatically on exit/timeout.
   - Provides an explicit **opt-in Managed I/O Bridge** mode for users who want IRIV Manager to act as the permanent hardware REST/MQTT broker.
3. **Security Guardrails (2 Roles: `admin` / `support`):**
   - Retains the clean 2-role model (`admin` + temporary `support` over Cloudflare Quick Tunnel).
   - Enforces strict guardrails on `support`: allows read-only telemetry, logs, and safe read tests; blocks Secret Exports, Firewall/VPN edits, Shutdown/Factory Reset; requires explicit confirmation before DO/Relay toggles or Service restarts.
   - Config exports split clearly into **Clone Profile (sanitized secrets & omits per-board identity)** vs. **Full Encrypted Backup (passphrase-protected)**.
4. **Lightweight Image & Simulator Parity:**
   - Lightweight Python dependencies (`paho-mqtt`, `pymodbus`, etc.) live in `.venv`; large/optional OS packages (`tailscale`, `wireguard-tools`, `docker`) are auto-detected and offered via **On-Demand 1-Click Install** in the UI.
   - Every new module ships with **Hardware Simulator Mode** support (Windows/macOS), automated `pytest` tests, and bilingual **English / Thai** UI.

---

## Release Roadmap Overview

```mermaid
flowchart LR
    V11["v1.1.0 (Current)\nOverview, OLED/Alarm,\n4G/Multi-WAN, Tunnel,\nAuto-Updater"]
    V12["v1.2 Operational Essentials\nUnified Alerting + SMS,\nBackup/Clone, RTC/NTP,\nHistory Charts, Services/Docker"]
    V13["v1.3 Hardware Commissioning\nDI/DO/ADC, RS485/Modbus,\nPWM L0/L1, Hailo Self-Test,\nCamera Snapshot"]
    V20["v2.0 OT Network & Fleet\nTailscale + WireGuard,\nFirewall/HTTPS, Modbus GW,\nLightweight Fleet Agent"]

    V11 --> V12 --> V13 --> V20
```

---

## v1.2 — Operational Essentials & Alerting

**Goal:** Close unattended-operation and multi-unit deployment gaps across every Cytron IRIV board.

### 1. Unified Notification Engine (`backend/app/modules/notifications/`)
- **Channels:**
  - **Telegram Bot** (`bot_token` + `chat_id`)
  - **LINE Messaging API** (`channel_access_token` + `to` user/group ID — replacing deprecated LINE Notify)
  - **Generic Webhook** (custom URL, HTTP method, headers, JSON template — supports Discord, Slack, MS Teams, n8n, Home Assistant, SCADA/ERP)
  - **MQTT Alert & Telemetry Publish** (broker host/port, TLS, username/password, configurable base topic + alarm/status payload)
  - **Email (SMTP)** (STARTTLS / SSL, credentials, sender/recipients)
  - **4G SMS Alert & SMS Remote Command** (shares `ModemService` serial lock; sends SMS alerts even when IP/WAN is down; receives whitelisted SMS commands such as `STATUS`, `REBOOT`, `TUNNEL` with optional PIN verification)
- **Delivery & Routing:**
  - Plugs directly into `AlarmManager` (per-rule channel routing) and `WatchdogService` (WAN failover / recovery / GPIO 6 hard-reset events).
  - Persistent SQLite **Offline Retry Queue** so alerts queued during a temporary WAN drop flush automatically on reconnect.
  - Per-channel **Send Test** action, delivery history log, and cooldown/dedup controls.

### 2. System Identity, Timezone / NTP & Hardware RTC (`PCF85063`)
- Manage board **Hostname**, **Timezone** (`timedatectl`), and **NTP Server** status/sync.
- On `IRIV PiControl` (auto-detected `has_rtc_pcf85063`), read **Hardware RTC (`hwclock` / `/dev/rtc*`)**, display drift vs. system clock, perform 1-click **Sync System ↔ RTC**, and check RTC battery/oscillator status.

### 3. Config Backup / Restore & Clone Profile (`backend/app/modules/backup/`)
- **Clone Profile Mode (Default for Multi-Board Rollout):**
  - Exports reusable settings (APN profiles, Multi-WAN priority, LAN DHCP router template, OLED layout/logo, Alarm Rules, Notification channel templates, Timezone).
  - Automatically **sanitizes secrets** (passwords, tokens, API keys) and **omits per-board identity** (Hostname, Static IP / Fixed PDP IP, Named Cloudflare Tunnel token, admin password hash) to prevent IP/tunnel collisions when provisioning 10–100 boards.
- **Full Encrypted Backup Mode (Single-Board Disaster Recovery):**
  - Passphrase-encrypted bundle (`PBKDF2`/`scrypt` + authenticated encryption) including secrets and full configuration.
- **Safe Restore Workflow:** Schema version check, dry-run diff preview before applying, and automatic pre-restore snapshot.

### 4. Telemetry History, Trend Charts & SIM Data Quota (`backend/app/modules/telemetry/`)
- Lightweight **SQLite Ring Buffer** sampling & downsampling over **24h / 7d / 30d** (CPU, RAM, Disk, SoC Temp, 4G `RSRP`/`SINR`, WAN uptime state, Cellular Rx/Tx counters) with bounded DB size to protect SD/eMMC write wear.
- Interactive trend charts on Overview & Cellular Dashboard (responsive SVG/canvas, zero heavy CDN dependencies).
- **Monthly SIM Data Quota:** Configurable billing cycle reset day + GB cap + warning/critical thresholds integrated directly into `AlarmManager` and OLED status.

### 5. Service Manager, Live System Logs & Lightweight Docker Manager (`backend/app/modules/services/`)
- **Systemd Service Manager:** Monitor status/uptime/RAM and Start/Stop/Restart curated & user-registered industrial services (`nodered`, custom Python/AI services, `cloudflared`, `mosquitto`, `tailscaled`, etc.).
- **Live System Logs (`journalctl`):** Filter by unit, priority level, search text, tail live output, and download `.log` files without opening Web Terminal.
- **Lightweight Docker Container Manager (Auto-Detected):** Shown automatically only when Docker daemon is present; lists containers, state, CPU/RAM, Start/Stop/Restart, and container log viewer.

---

## v1.3 — Hardware Commissioning & Diagnostics (Board-Aware)

**Goal:** Deliver an out-of-the-box hardware testing & calibration suite tailored to each Cytron IRIV model without interfering with customer apps.

### Hardware Ownership Model
- **Default (`On-Demand Test Session`):** Checks active process ownership (`fuser`/`lsof`/sysfs) before claiming any pin/bus/device; automatically releases hardware on page close or inactivity timeout.
- **Opt-In (`Managed I/O Bridge`):** Explicit toggle allowing IRIV Manager to own DI/DO/ADC/PWM continuously and expose versioned **REST / MQTT APIs** + Alarm rule hooks.

### Board-Specific Modules (`backend/app/modules/commissioning/`)
- **Digital I/O & Relay Monitor/Tester (`PiControl` & `EdgeAI`):** Live DI state badges, DO/Relay manual toggle & pulse test with **Safety Auto-Off Timeout**.
- **Analog Input (`ADS1115` ADC) Monitor (`PiControl`):** Live 0–10V / 4–20mA channels, raw ADC counts, configurable engineering unit scaling preview.
- **RS485 / RS232 Toolkit (`PiControl` & `EdgeAI`):** Modbus RTU Slave ID Scanner, Coil/Register Read & Write tester (FC01–FC06/16), baudrate/parity configuration, and Live Serial Monitor (HEX/ASCII).
- **PWM Lighting Controller `L0`/`L1` (`EdgeAI CM5`):** Brightness slider (0–100%), PWM frequency setting, and strobe test for machine vision illumination.
- **Hailo-8 / Hailo-8L AI HAT+ Diagnostics (`EdgeAI CM5`):** Live NPU temperature, PCIe/driver health, active processes using `/dev/hailo*`, and **1-Click Self-Test / Benchmark**.
- **Vision Camera Quick Test (`EdgeAI CM5`):** Detects CSI / USB (`/dev/video*`) / RTSP streams and renders live Snapshot Preview right alongside PWM Lighting `L0`/`L1` controls for rapid on-site alignment via mobile browser.

---

## v2.0 — OT Networking, VPN & Fleet-Ready Agent

**Goal:** Enable secure Layer-3 remote engineering access to downstream OT equipment (PLCs, HMIs, IP cameras) across 4G CGNAT and make every IRIV unit Fleet-ready.

### 1. Tailscale VPN + Subnet Router
- Auto-detects `tailscale` with **1-Click On-Demand Install**.
- Supports Auth Key or interactive login URL, displays Tailscale IP & peer health, and configures **Subnet Routing** so remote engineers reach downstream LAN PLCs/HMIs/cameras seamlessly.

### 2. WireGuard VPN
- Auto-detects `wireguard-tools` with **1-Click On-Demand Install**.
- Import `.conf` or generate keypairs in the Web UI, manage peer endpoints/AllowedIPs, and monitor live handshake timestamps & Rx/Tx counters for enterprise site-to-site tunnels.

### 3. Firewall, Port Forwarding & HTTPS/TLS
- Safe `iptables`/`nftables` UI: default inbound policy, allowed ports, IP whitelist, and **Port Forwarding** rules (WAN/VPN → LAN PLC/HMI/Node-RED) with lockout protection.
- Web UI **HTTPS/TLS** toggle with built-in self-signed certificate generation or custom PEM certificate upload.

### 4. Modbus TCP-to-RTU & Serial-to-TCP Gateway
- Bridges onboard RS485/RS232 ports over TCP/IP (LAN or VPN) so remote SCADA and engineering software communicate directly with serial field devices, sharing the v1.3 serial ownership lock.

### 5. Lightweight Fleet Agent
- Standardized **MQTT / Webhook Heartbeat** publishing device identity (Serial, Board SKU, Hostname, IRIV Manager Version, Online/Offline LWT, 4G RSRP/Carrier, CPU/RAM/Temp, Active Alarm count).
- Extensible command hooks for remote **OTA Update Trigger** and **Config Profile Sync** — ready for a future companion `IRIV Fleet Hub` or direct integration with ThingsBoard, SCADA, or Home Assistant.
