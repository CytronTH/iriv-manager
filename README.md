<p align="center">
  <img src="docs/images/hero-banner.jpg" alt="IRIV Manager — Industrial Web Management Platform for Cytron IRIV Series" width="100%" />
</p>

<h1 align="center">IRIV Manager (<code>iriv-manager</code>)</h1>

<p align="center">
  <strong>🌐 English</strong> &nbsp;|&nbsp; <a href="README.th.md">🇹🇭 ภาษาไทย (Thai)</a>
</p>

<p align="center">
  <strong>A modular industrial Web GUI platform for managing and monitoring Cytron IRIV Series controllers (IRIV PiControl CM4/CM5 &amp; IRIV EdgeAI CM5).</strong><br />
  Unifies 4G LTE / Fixed IP management, Multi-WAN Failover, Wi-Fi AP &amp; DHCP Router/NAT, I2C OLED &amp; Buzzer Alarms, Remote Support (Cloudflare Tunnel + Web Terminal), and Safe Auto-Updates in one interface.
</p>

<p align="center">
  <a href="https://github.com/CytronTH/iriv-manager/releases"><img src="https://img.shields.io/badge/Version-v1.2.0-10b981?style=for-the-badge" alt="Version v1.2.0" /></a>
  <a href="#supported-cytron-iriv-hardware"><img src="https://img.shields.io/badge/Hardware-IRIV%20PiControl%20%7C%20EdgeAI-0f172a?style=for-the-badge" alt="Supported Cytron IRIV Hardware" /></a>
  <a href="#installation-on-cytron-iriv-raspberry-pi-os"><img src="https://img.shields.io/badge/OS-Raspberry%20Pi%20OS%20(11%2F12%2F13)-c51a4a?style=for-the-badge&logo=raspberrypi&logoColor=white" alt="Raspberry Pi OS" /></a>
  <a href="#system-architecture"><img src="https://img.shields.io/badge/Stack-FastAPI%20%2B%20React%20%2B%20SQLite-0284c7?style=for-the-badge" alt="FastAPI + React + SQLite" /></a>
  <a href="README.th.md"><img src="https://img.shields.io/badge/Docs-ภาษาไทย%20(Thai)-f59e0b?style=for-the-badge" alt="Read in Thai" /></a>
</p>

---

## Table of Contents

- [Supported Cytron IRIV Hardware](#supported-cytron-iriv-hardware)
- [Core Modules & UI Showcase](#core-modules--ui-showcase)
  - [1. System Overview, Board Power & Node-RED Manager](#1-system-overview-board-power--node-red-manager)
  - [2. OLED Display Controller, GPIO 4 Button & Alarm/Buzzer Engine](#2-oled-display-controller-gpio-4-button--alarmbuzzer-engine)
  - [3. Cellular Manager (4G LTE / Fixed IP / Private APN / Watchdog)](#3-cellular-manager-4g-lte--fixed-ip--private-apn--watchdog)
  - [4. Multi-WAN Routing, DHCP Router/NAT & Wi-Fi AP](#4-multi-wan-routing-dhcp-routernat--wi-fi-ap)
  - [5. Remote Support (Cloudflare Tunnel) & Web Terminal](#5-remote-support-cloudflare-tunnel--web-terminal)
  - [6. System Auto-Updater & Safe Rollback](#6-system-auto-updater--safe-rollback)
- [System Architecture](#system-architecture)
- [Installation on Cytron IRIV (Raspberry Pi OS)](#installation-on-cytron-iriv-raspberry-pi-os)
- [OLED / Alarm / Buzzer REST API Examples](#oled--alarm--buzzer-rest-api-examples)
- [Local Development (Simulator Mode) & Automated Tests](#local-development-simulator-mode--automated-tests)

---

## Supported Cytron IRIV Hardware

`IRIV Manager` automatically detects the controller model, Compute Module (`CM4` / `CM5`), GPIO chip (`pinctrl-bcm2711` / `pinctrl-rp1`), onboard Wi-Fi hardware, and Hailo AI HAT+ (can also be overridden via `IRIVM_BOARD_MODEL`).

| Controller Model | Compute Module | Model-Specific Detection | Core Support |
| :--- | :---: | :--- | :--- |
| **IRIV PiControl CM4** | Raspberry Pi CM4 | RTC `PCF85063`, ADC `ADS1115`, RS232/RS485 | Dual GbE, Mini PCIe 4G (GPIO 6), I2C OLED, GPIO 4 Button, GPIO 19 Buzzer |
| **IRIV PiControl CM5** | Raspberry Pi CM5 | `pinctrl-rp1`, RTC `PCF85063`, ADC `ADS1115`, RS232/RS485 | Dual GbE, Mini PCIe 4G (GPIO 6), I2C OLED, GPIO 4 Button, GPIO 19 Buzzer |
| **IRIV EdgeAI CM5** | Raspberry Pi CM5 | **Hailo-8 / Hailo-8L AI HAT+** (TOPS & Firmware), PWM Lighting, RS485 | Dual GbE, Mini PCIe 4G (GPIO 6), I2C OLED, GPIO 4 Button, GPIO 19 Buzzer |

> **Non-Wi-Fi CM4/CM5 Variants:** The system automatically detects whether `wlan0` hardware is present and safely adapts Wi-Fi controls and OLED QR code defaults without errors.

---

## Core Modules & UI Showcase

### 1. System Overview, Board Power & Node-RED Manager
> Endpoints: `/api/system/*`, `/api/auth/*`

<p align="center">
  <img src="docs/images/en/overview.png" alt="System Overview — Cytron IRIV Hardware Health & Modules" width="96%" />
</p>

- **Real-time Hardware Telemetry**: Displays board model, Hostname, Serial Number, OS/Kernel, **AI HAT+ (Hailo-8 / 8L)** status, onboard capability badges, CPU Load, Memory, Storage, SoC Temperature, and System Uptime alongside live status cards for all installed modules.
- **Board Power Control**: Safely trigger a board **Reboot** or **Shutdown** from the Web UI with instant OLED status notifications and clean display blanking before power-off.
- **Centralized Node-RED Service Manager**: Detects Node-RED OLED/Wi-Fi flow conflicts, lets you enable/disable `nodered.service` from Settings, and supports **Selective Takeover** so your custom industrial flows (Modbus / MQTT / Serial) continue running uninterrupted.
- **Security & Bilingual UI**: Single Admin authentication (`scrypt` + Signed JWT `HttpOnly` cookie + Brute-force rate limiter), isolated temporary `support` role, and instant **English / Thai** UI switching.

---

### 2. OLED Display Controller, GPIO 4 Button & Alarm/Buzzer Engine
> Endpoints: `/api/oled/*`

<p align="center">
  <img src="docs/images/en/oled-display.png" alt="OLED Display Controller — Live Preview, Carousel, QR Codes, GPIO Button & Alarms" width="96%" />
</p>

- **128×64 I2C OLED (`SSD1306` / `SH1106`)**:
  - **Live OLED Preview** in the browser (selectable `Y/B`, `Cyan`, or `White` color themes), manual page navigation, screen sleep/burn-in protection, pixel test pattern, and built-in I2C bus scanner (`i2c-1 0x3c`).
  - **Auto-Carousel & Custom Splash/Logo**: Enable, disable, and reorder live status pages (System, Network, Cellular, Remote Support, Custom Text, QR Codes) and upload a company logo with automatic 1-bit conversion (adjustable threshold, Floyd-Steinberg dithering, and invert).
  - **Smart QR Codes**:
    - **Web UI QR Code** — Select the target interface (`wlan0`, `eth0`, `eth1`, `cellular`, or `auto`; defaults to Wi-Fi AP) so technicians can scan and open the web portal immediately.
    - **Wi-Fi AP Join QR Code** — Displays a live scannable Wi-Fi QR code with the current Hotspot SSID and password.
- **Physical GPIO 4 User Button (3-Tier Press)**:
  - **Short Press**: Cycle to the next OLED page or wake the screen from sleep.
  - **Long Press (1.5s)**: Acknowledge (**ACK**) active alarms and silence the buzzer (with a 2-second confirmation banner on the OLED), or toggle screen sleep.
  - **Shutdown Hold (5s)**: Trigger a safe board shutdown with a live countdown/progress bar on the OLED.
- **GPIO 19 Active Buzzer & Alarm Rules Engine**:
  - Define automated threshold rules (e.g., high SoC temperature, 4G offline, low disk space) with configurable buzzer patterns, repeat intervals, cooldowns, and one-click rule testing.
  - **REST Push API & Node-RED Takeover**: Push custom messages, trigger alarms, or beep the buzzer externally from Node-RED / Python / SCADA via `X-API-Key`, plus one-click takeover/restore for conflicting Node-RED OLED and GPIO pin 7 nodes.

---

### 3. Cellular Manager (4G LTE / Fixed IP / Private APN / Watchdog)
> Endpoints: `/api/cellular/*`

<p align="center">
  <img src="docs/images/en/cellular-dashboard.png" alt="Cellular Dashboard — Real-time 4G LTE RF Signal & Modem Telemetry" width="96%" />
</p>

- **Real-time 4G LTE Dashboard**: Live connection status, Cellular IP, PDP Context IP, carrier, RAT & frequency band (`4G LTE B3 FDD`), deep RF metrics (`RSSI`, `RSRP`, `RSRQ`, `SINR`, `CSQ`, `Cell ID`, `PCI`), SIM/modem details (`ICCID`, `IMEI`, `IMSI`, `Firmware`, USB Mode), Rx/Tx data counters, and quick controls (**Reconnect** / **Soft Reboot AT** / **IRIV GPIO 6 Hard Reset**).
- **SIM & APN / Fixed IP Provisioning**:
  - Full SIM PIN management (unlock PIN, enable/disable PIN lock, change PIN).
  - Built-in carrier presets (`AIS`, `TrueMove H`, `dtac`, `NT`) plus unlimited custom APN profiles.
  - Complete **Fixed IP / Private APN** support: APN, PDP Type (`IP` / `IPV6` / `IPV4V6`), Auth (`None` / `PAP` / `CHAP`), **Static PDP IP (`AT+CGDCONT`)**, Network Mode (`Auto` / `LTE Only` / `WCDMA`), and Data Roaming.
- **Auto-Reconnect Watchdog (3-Level Escalation)**:
  - Continuous Ping Health Check with automatic 3-stage recovery, configurable cooldowns, searchable event logs, and **Export Diagnostics (`.json`)**.
- **Interactive AT Command Console & Multi-Vendor Drivers**:
  - Thread-safe AT console protected by serial locks, quick command shortcuts, Ping/DNS diagnostics, **Quectel** & **SIMCom** drivers, and an automatic **Mock Hardware Simulator** on Windows/macOS.

---

### 4. Multi-WAN Routing, DHCP Router/NAT & Wi-Fi AP
> Endpoints: `/api/cellular/network/*`

<p align="center">
  <img src="docs/images/en/network-routing.png" alt="Network & Routing — Multi-WAN Priority, Ethernet DHCP Router, Wi-Fi AP & USB Mode" width="96%" />
</p>

- **Multi-WAN Priority & Failover**: Drag-and-drop or reorder uplink priority across `eth0`, `eth1`, `wlan0`, and `4G LTE`, with optional custom route metrics and persistent **Static Routes**.
- **Per-Interface Ethernet & LAN DHCP Router / NAT**: Configure `eth0` / `eth1` as a `DHCP Client`, `Static IP`, or **LAN DHCP Server + NAT Router** (`dnsmasq` + `iptables`) to share 4G internet with downstream PLCs, HMIs, or IP cameras—complete with live **DHCP Leases** table and **Lockout Protection** confirmation modal.
- **Wi-Fi 3-Mode Manager (`wlan0`)**: Switch seamlessly between **Wi-Fi Access Point (Hotspot)**, **Wi-Fi Client (SSID scan & connect)**, or Disabled, including **Node-RED Hotspot Takeover**.
- **Cellular IP & Quectel USB Network Mode**: Configure `DHCP` or `Static IPv4` + Custom DNS (automatically applies DNS to `resolv.conf` across ECM, QMI, and MBIM) and switch USB network modes (`ECM`, `QMI`, `RNDIS`, `MBIM`) via `AT+QCFG="usbnet"`.

---

### 5. Remote Support (Cloudflare Tunnel) & Web Terminal
> Endpoints: `/api/remote/*`

<table>
  <tr>
    <td width="50%">
      <img src="docs/images/en/remote-support.png" alt="Remote Support — 1-Click Cloudflare Quick Tunnel" width="100%" />
      <p align="center"><sub><strong>Remote Support (Cloudflare Quick &amp; Named Tunnel)</strong></sub></p>
    </td>
    <td width="50%">
      <img src="docs/images/en/web-terminal.png" alt="Web Terminal — Interactive Raspberry Pi Shell" width="100%" />
      <p align="center"><sub><strong>Web Terminal (xterm.js + Linux PTY)</strong></sub></p>
    </td>
  </tr>
</table>

- **Cloudflare Quick Tunnel (1-Click Remote Support)**:
  - Launch a temporary HTTPS link (`https://*.trycloudflare.com`) that traverses **4G CGNAT** and corporate firewalls with zero port forwarding and no Cloudflare account required.
  - **Temporary Support Passcode**: Automatically generates a one-time passcode for the isolated `support` account (so you never share your real `admin` password), with a **"Copy Support Message"** button ready to paste into chat.
  - **Auto-Expire Timer & Kill Switch**: Set automatic expiration (15 min – 4 hours), extend by +30 min, or stop instantly from the global top banner (immediately revokes the `support` session and terminates active Web Terminals).
  - Also supports **Cloudflare Named Tunnel** (Zero Trust Token) for permanent custom domains.
- **Web Terminal (Interactive Raspberry Pi Shell)**:
  - Real browser-based Linux shell (`xterm.js` + Linux PTY over WebSocket) that works over both LAN and Cloudflare Tunnel.
  - Includes one-click diagnostic command buttons (`System & Uptime`, `IP & Routes`, `USB / 4G Modem`, `NetworkManager`, `Service Status`, `Recent Logs`, `Disk & RAM`).

---

### 6. System Auto-Updater & Safe Rollback
> Endpoints: `/api/updater/*`

<p align="center">
  <img src="docs/images/en/settings-updater.png" alt="System Auto-Updater — 1-Click Update, Maintenance Window & Safe Rollback" width="96%" />
</p>

- **Web-based 1-Click Update & Scheduled Auto-Update**:
  - Supports both **GitHub Releases (`Stable`)** with Release Notes & `SHA256SUMS` verification and tracking the **`main` branch**.
  - Background update checks with a top notification banner, plus optional **Scheduled Auto-Install** restricted to a configurable Maintenance Window (e.g., `03:00`).
- **Safety & Auto-Rollback**:
  - Executes updates in an isolated cgroup via `systemd-run` (`deploy/update.sh`), automatically backs up the application and SQLite database before upgrading, verifies `/api/health` after restart, and **automatically rolls back** on failure (manual one-click rollback is also available in Settings).

---

### 7. Operational Essentials & External Alerting (New in v1.2.0)
> Endpoints: `/api/notifications/*`, `/api/telemetry/*`, `/api/backup/*`, `/api/services/*`, `/api/system/time-identity`

- **Unified Notification Engine & 4G SMS Remote Commands**:
  - Routes Alarm Rules and Watchdog events to **Telegram Bot**, **LINE Messaging API**, **Generic Webhook** (Discord/Slack/Teams/n8n/SCADA), **MQTT**, **SMTP Email**, and **4G SMS** (supports both GSM ASCII and Thai UCS2 Unicode) with a persistent SQLite **Offline Retry Queue** that flushes automatically when connectivity recovers.
  - Whitelisted **4G SMS Remote Commands** (with optional PIN) let field engineers query `STATUS` or trigger `REBOOT`, `4G RESET`, and `TUNNEL START/STOP` even when IP/WAN is down.
- **Telemetry History Charts & Monthly SIM Data Quota**:
  - Bounded SQLite ring buffer (`24h` / `7d` / `30d`) with interactive zero-CDN SVG trend charts (CPU, RAM, SoC Temp, 4G RSRP/SINR, WAN Uptime) and Monthly SIM Data Quota tracking integrated into `AlarmManager` (`sim_data_used_percent`).
- **System Identity, Timezone / NTP & Hardware RTC (`PCF85063`)**:
  - Configure board Hostname, Timezone, NTP Auto-Sync, and PiControl Hardware RTC drift/battery status + 1-click System ↔ RTC sync.
- **Config Backup / Restore & Clone Profile**:
  - Export **Clone Profiles** (sanitizes secrets and omits Hostname/Static IP/OLED API Key for safe multi-board rollouts) or **Full Encrypted Backups** (`AES-256-GCM` + `scrypt`) with Dry-Run Diff Preview and automatic pre-restore snapshots.
- **Service Manager, Live System Logs (`journalctl`) & Lightweight Docker Manager**:
  - Manage curated and user-pinned `systemd` units, stream/filter/download `journalctl` logs, and inspect/control Docker containers automatically when Docker is installed.
  - See [docs/ROADMAP.md](docs/ROADMAP.md) for upcoming **v1.3** (Hardware Commissioning) and **v2.0** (OT VPN & Fleet Agent) milestones.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Client["Web Browser (LAN / Wi-Fi AP / Cloudflare HTTPS)"]
        UI["React + Vite SPA\n(EN/TH, OLED Canvas, xterm.js)"]
    end

    subgraph App["IRIV Manager Backend (FastAPI + SQLite)"]
        Core["Auth & System Core\n(Board Auto-Detect, Power, Node-RED)"]
        Cell["Cellular & Network\n(AT Lock, Multi-WAN, DHCP/NAT, Wi-Fi AP)"]
        WD["Watchdog Service\n(3-Level Escalation)"]
        OLED["OLED & Alarm Engine\n(Renderer, GPIO 4, Buzzer, Push API)"]
        Remote["Remote Support\n(Cloudflared + PTY WebSocket)"]
        Upd["Auto-Updater\n(Backup + Health Check + Rollback)"]
    end

    subgraph HW["Cytron IRIV Hardware & Linux OS"]
        Modem["Mini PCIe 4G LTE\n(Quectel / SIMCom + GPIO 6)"]
        Net["NetworkManager / iproute2\ndnsmasq + iptables"]
        I2C["I2C-1 OLED (0x3C)\nGPIO 4 Button + GPIO 19 Buzzer"]
        Sys["systemd / Node-RED\nHailo AI HAT+ / cloudflared"]
    end

    UI <-->|REST / WebSocket| App
    Cell <--> Modem
    Cell <--> Net
    WD --> Cell
    OLED <--> I2C
    Core <--> Sys
    Remote <--> Sys
    Upd <--> Sys
```

### Watchdog 3-Level Auto-Recovery Flow

```mermaid
flowchart LR
    Check["Ping Health Check\n(Continuous)"] -->|OK| Idle["Healthy\nReset Counter"]
    Check -->|Fail >= Threshold| L1["Level 1\nPDP / Interface Bounce"]
    L1 -->|Still Offline| L2["Level 2\nModem Soft Reset\n(AT+CFUN=1,1)"]
    L2 -->|Still Offline| L3["Level 3\nIRIV GPIO 6\nHardware Power Cycle"]
    L3 -->|Cooldown Wait| Check
```

---

## Installation on Cytron IRIV (Raspberry Pi OS)

*(Supports Raspberry Pi OS Bullseye / Bookworm / Trixie — no Node.js pre-installation required because the prebuilt React frontend bundle is included in `backend/static/`.)*

### One-Line Installer (Recommended for new boards & safe for repeat updates)

```bash
curl -fsSL https://raw.githubusercontent.com/CytronTH/iriv-manager/main/deploy/bootstrap.sh | sudo bash
```

Or specify a custom port, initial admin password, Node-RED policy, and automatic reboot in one command:

```bash
curl -fsSL https://raw.githubusercontent.com/CytronTH/iriv-manager/main/deploy/bootstrap.sh | sudo bash -s -- \
  --port 8080 --password yourpassword --keep-nodered --reboot
```

#### Installer Options
| Flag | Description |
| :--- | :--- |
| `--port <PORT>` | Web UI HTTP port (default: `8080`) |
| `--password <PASS>` | Initial `admin` password (default: `irivadmin`) |
| `--keep-nodered` | Leave `nodered.service` running (IRIV Manager uses Selective Takeover) |
| `--disable-nodered` | Stop and disable `nodered.service` (can be re-enabled anytime in Settings) |
| `--reboot` | Automatically reboot after install so GPIO 6 and I2C-1 boot configs take full effect |

> **Smart Node-RED Check (Default):** If neither `--keep-nodered` nor `--disable-nodered` is passed, the installer inspects your Node-RED flows automatically. If **Custom Industrial Flows** (Modbus, MQTT, Serial, Databases, etc.) are detected, `nodered.service` stays active; if only stock demo flows are found, `nodered.service` is stopped/disabled to save RAM and prevent I2C/Wi-Fi conflicts.

### Manual Clone Install (Alternative)

```bash
sudo apt update && sudo apt install -y git
git clone https://github.com/CytronTH/iriv-manager.git
cd iriv-manager
sudo bash deploy/install.sh --port 8080
```

The installer automatically performs all 8 setup steps:
1. Installs required system packages (`python3-venv`, `gpiod`, `i2c-tools`, `libqmi-utils`, `libmbim-utils`, `dnsmasq-base`, `iptables`, `curl`)
2. Downloads and installs **`cloudflared`** matching the board architecture (`arm64` / `armhf` / `amd64`)
3. Configures Mini PCIe power (`gpio=6=op,dh`) and I2C-1 (`dtparam=i2c_arm=on`, `i2c-dev`) in `/boot/firmware/config.txt` (or `/boot/config.txt`)
4. Installs udev rule `/etc/udev/rules.d/78-iriv-manager-mm-ignore.rules` so `ModemManager` does not claim serial AT ports
5. Installs the application into `/opt/iriv-manager`, writes `/etc/iriv-manager.env`, and builds the Python virtual environment
6. Runs the Smart Node-RED Check
7. Enables and starts `iriv-manager.service`

Open your browser at `http://<IRIV-IP>:8080` (default credentials: `admin` / `irivadmin`).

---

## OLED / Alarm / Buzzer REST API Examples

Integrate directly with Node-RED (`http request` node), Python scripts, or SCADA systems using the `X-API-Key` found under **OLED Display → Push API (Node-RED)**:

```bash
# 1. Push a temporary status message to the OLED with buzzer feedback
curl -X POST http://<IRIV-IP>:8080/api/oled/push \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <YOUR_OLED_API_KEY>" \
  -d '{
    "title": "LINE A STATUS",
    "lines": ["Temp: 42.5 C", "Pressure: 6.2 bar", "State: RUNNING"],
    "ttl_seconds": 20,
    "buzzer_pattern": "double_beep"
  }'

# 2. Trigger a Critical Alarm (OLED alert + repeating buzzer until ACK)
curl -X POST http://<IRIV-IP>:8080/api/oled/alarms/trigger \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <YOUR_OLED_API_KEY>" \
  -d '{
    "title": "OVER TEMP",
    "message": "Chiller #2 > 85 C",
    "severity": "critical",
    "buzzer_pattern": "critical_alarm",
    "buzzer_repeat_interval": 10
  }'
```

---

## Local Development (Simulator Mode) & Automated Tests

On Windows or macOS (or when `IRIVM_MODE=mock` is set), IRIV Manager automatically runs in **Hardware Simulator Mode** (simulating a Cytron IRIV board, Quectel EC25-E modem, 128×64 OLED display, GPIO 4 button, GPIO 19 buzzer, Cloudflare Tunnel, and Auto-Updater).

```powershell
# 1. Install Backend dependencies
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Build Frontend (only needed if you edit frontend/ source files)
cd ..\frontend
npm.cmd install
npm.cmd run build

# 3. Run IRIV Manager (serves both API and Web UI on port 8080)
cd ..\backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080` in your browser (default login: `admin` / `irivadmin`).

### Running Automated Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
