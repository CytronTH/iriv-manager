<p align="center">
  <img src="docs/images/hero-banner.jpg" alt="IRIV Manager — แพลตฟอร์มจัดการบอร์ด Cytron IRIV Series" width="100%" />
</p>

<h1 align="center">IRIV Manager (<code>iriv-manager</code>)</h1>

<p align="center">
  <a href="README.md">🌐 English</a> &nbsp;|&nbsp; <strong>🇹🇭 ภาษาไทย (Thai)</strong>
</p>

<p align="center">
  <strong>แพลตฟอร์ม Web GUI แบบ Modular สำหรับจัดการและตรวจสอบบอร์ด Cytron IRIV Series (IRIV PiControl CM4/CM5 &amp; IRIV EdgeAI CM5)</strong><br />
  รวมการจัดการ 4G LTE / Fixed IP, Multi-WAN Failover, Wi-Fi AP &amp; DHCP Router, จอ OLED &amp; ระบบแจ้งเตือน Buzzer, Remote Support (Cloudflare Tunnel + Web Terminal) และ Auto-Updater ไว้ในหน้าเดียว
</p>

<p align="center">
  <a href="https://github.com/CytronTH/iriv-manager/releases"><img src="https://img.shields.io/badge/Version-v1.2.0-10b981?style=for-the-badge" alt="Version v1.2.0" /></a>
  <a href="#รองรับบอร์ด-cytron-iriv-series"><img src="https://img.shields.io/badge/Hardware-IRIV%20PiControl%20%7C%20EdgeAI-0f172a?style=for-the-badge" alt="Cytron IRIV Series" /></a>
  <a href="#การติดตั้งบนบอร์ด-cytron-iriv-raspberry-pi-os"><img src="https://img.shields.io/badge/OS-Raspberry%20Pi%20OS%20(11%2F12%2F13)-c51a4a?style=for-the-badge&logo=raspberrypi&logoColor=white" alt="Raspberry Pi OS" /></a>
  <a href="#สถาปัตยกรรมระบบ-system-architecture"><img src="https://img.shields.io/badge/Stack-FastAPI%20%2B%20React%20%2B%20SQLite-0284c7?style=for-the-badge" alt="FastAPI + React + SQLite" /></a>
  <a href="README.md"><img src="https://img.shields.io/badge/Docs-English-f59e0b?style=for-the-badge" alt="Read in English" /></a>
</p>

---

## สารบัญ (Table of Contents)

- [รองรับบอร์ด Cytron IRIV Series](#รองรับบอร์ด-cytron-iriv-series)
- [ฟีเจอร์หลักและภาพประกอบหน้าจอ (Installed Modules)](#ฟีเจอร์หลักและภาพประกอบหน้าจอ-installed-modules)
  - [1. System Overview, Board Power & Node-RED Manager](#1-system-overview-board-power--node-red-manager)
  - [2. OLED Display Controller, GPIO 4 Button & Alarm/Buzzer Engine](#2-oled-display-controller-gpio-4-button--alarmbuzzer-engine)
  - [3. Cellular Manager (4G LTE / Fixed IP / Private APN / Watchdog)](#3-cellular-manager-4g-lte--fixed-ip--private-apn--watchdog)
  - [4. Multi-WAN Routing, DHCP Router/NAT & Wi-Fi AP](#4-multi-wan-routing-dhcp-routernat--wi-fi-ap)
  - [5. Remote Support (Cloudflare Tunnel) & Web Terminal](#5-remote-support-cloudflare-tunnel--web-terminal)
  - [6. System Auto-Updater & Safe Rollback](#6-system-auto-updater--safe-rollback)
- [สถาปัตยกรรมระบบ (System Architecture)](#สถาปัตยกรรมระบบ-system-architecture)
- [การติดตั้งบนบอร์ด Cytron IRIV (Raspberry Pi OS)](#การติดตั้งบนบอร์ด-cytron-iriv-raspberry-pi-os)
- [ตัวอย่างการใช้งาน OLED / Alarm / Buzzer REST API](#ตัวอย่างการใช้งาน-oled--alarm--buzzer-rest-api)
- [การรันบนเครื่องพัฒนา (Simulator Mode) & Tests](#การรันบนเครื่องพัฒนา-simulator-mode--tests)

---

## รองรับบอร์ด Cytron IRIV Series

`IRIV Manager` ตรวจจับรุ่นบอร์ด, SoM (`CM4` / `CM5`), GPIO Chip (`bcm2711` / `rp1`), โมดูล Wi-Fi และ AI HAT+ ให้อัตโนมัติ (สามารถ Override ผ่านตัวแปร `IRIVM_BOARD_MODEL` ได้)

| รุ่นบอร์ด | Compute Module | การตรวจจับฮาร์ดแวร์เฉพาะรุ่น | การรองรับหลัก |
| :--- | :---: | :--- | :--- |
| **IRIV PiControl CM4** | Raspberry Pi CM4 | RTC `PCF85063`, ADC `ADS1115`, RS232/RS485 | Dual GbE, Mini PCIe 4G (GPIO 6), OLED I2C, GPIO 4 Button, GPIO 19 Buzzer |
| **IRIV PiControl CM5** | Raspberry Pi CM5 | `pinctrl-rp1`, RTC `PCF85063`, ADC `ADS1115`, RS232/RS485 | Dual GbE, Mini PCIe 4G (GPIO 6), OLED I2C, GPIO 4 Button, GPIO 19 Buzzer |
| **IRIV EdgeAI CM5** | Raspberry Pi CM5 | **Hailo-8 / Hailo-8L AI HAT+** (TOPS & Firmware), PWM Lighting, RS485 | Dual GbE, Mini PCIe 4G (GPIO 6), OLED I2C, GPIO 4 Button, GPIO 19 Buzzer |

> **หมายเหตุสำหรับรุ่น Non-WiFi:** ระบบจะตรวจจับฮาร์ดแวร์ `wlan0` อัตโนมัติ และซ่อน/ปรับตัวเลือก Wi-Fi และ QR Code ให้เหมาะสมโดยไม่เกิด Error

---

## ฟีเจอร์หลักและภาพประกอบหน้าจอ (Installed Modules)

### 1. System Overview, Board Power & Node-RED Manager
> Endpoints: `/api/system/*`, `/api/auth/*`

<p align="center">
  <img src="docs/images/th/overview.png" alt="System Overview — Cytron IRIV Hardware Health & Modules" width="96%" />
</p>

- **Real-time Hardware Telemetry**: แสดงรุ่นบอร์ด, Hostname, Serial Number, OS/Kernel, **AI HAT+ (Hailo-8 / 8L)**, ป้ายฮาร์ดแวร์บนบอร์ด, CPU Load, Memory, Storage, อุณหภูมิ SoC และ System Uptime พร้อมการ์ดสรุปสถานะทุกโมดูล
- **Board Power Control**: สั่ง **Reboot** หรือ **Shutdown** บอร์ดจากหน้าเว็บได้อย่างปลอดภัย พร้อมแสดงข้อความแจ้งเตือนบนจอ OLED และเคลียร์จอก่อนดับเครื่อง
- **Centralized Node-RED Service Manager**: ตรวจจับ Flow ที่ชนกับ OLED / Wi-Fi Hotspot, เปิด-ปิด `nodered.service` จากหน้า Settings และรองรับ **Selective Takeover** เพื่อไม่กระทบ Custom Industrial Flows (Modbus / MQTT / Serial)
- **Security & Bilingual UI**: ระบบ Login ด้วย `scrypt` + Signed JWT `HttpOnly` Cookie + Brute-force Rate Limiter, แยกสิทธิ์ `admin` กับ `support` ชั่วคราว และสลับภาษา **ไทย / English** ได้ทันที

---

### 2. OLED Display Controller, GPIO 4 Button & Alarm/Buzzer Engine
> Endpoints: `/api/oled/*`

<p align="center">
  <img src="docs/images/th/oled-display.png" alt="OLED Display Controller — Live Preview, Carousel, QR Codes, GPIO Button & Alarms" width="96%" />
</p>

- **128×64 I2C OLED (`SSD1306` / `SH1106`)**:
  - **Live OLED Preview** บนหน้าเว็บ (เลือกธีมจำลองสีจอ `Y/B`, `Cyan`, `White`), สั่งเปลี่ยนหน้า/พักจอ/ทดสอบพิกเซล และสแกนหา I2C Address (`i2c-1 0x3c`) ได้ทันที
  - **Auto-Carousel & Custom Splash/Logo**: เปิด-ปิดและเรียงลำดับหน้าจออัตโนมัติ (System, Network, Cellular, Remote Support, Custom Text, QR Codes) พร้อมอัปโหลดโลโก้บริษัท (แปลงเป็น 1-bit อัตโนมัติ ปรับ Threshold / Dither / Invert ได้)
  - **Smart QR Codes**:
    - **Web UI QR Code** — เลือก Interface เป้าหมายได้ (`wlan0`, `eth0`, `eth1`, `cellular`, `auto`) โดยค่าเริ่มต้นชี้ไปที่ Wi-Fi AP เพื่อสแกนเปิดหน้าตั้งค่าได้ทันที
    - **Wi-Fi AP Join QR Code** — แสดง QR พร้อม SSID/Password ปัจจุบัน สแกนเชื่อม Wi-Fi ของบอร์ดจากมือถือได้ในครั้งเดียว
- **Physical GPIO 4 User Button (3-Tier Press)**:
  - **กดสั้น (Short Press)**: เปลี่ยนหน้าจอ OLED หรือปลุกจอจากโหมดพักจอ
  - **กดค้าง 1.5 วินาที (Long Press)**: กดรับทราบ (**ACK Alarm**) เพื่อปิดเสียง Buzzer (พร้อมแถบยืนยัน 2 วินาทีบนจอ OLED) หรือสลับพักจอ
  - **กดค้าง 5 วินาที (Shutdown Hold)**: สั่ง Safe Shutdown พร้อมแถบความคืบหน้าบนจอ OLED
- **GPIO 19 Active Buzzer & Alarm Rules Engine**:
  - ตั้งกฎแจ้งเตือนอัตโนมัติ (เช่น อุณหภูมิ SoC สูง, 4G Offline, พื้นที่ใกล้เต็ม) พร้อมรูปแบบเสียง Buzzer หลายแพตเทิร์น, Cooldown และปุ่ม Test Rule
  - **Push API & Node-RED Takeover**: ส่งข้อความขึ้นจอ OLED, Trigger Alarm หรือสั่ง Buzzer จาก Node-RED / Python / SCADA ผ่าน REST API (`X-API-Key`) พร้อมระบบยึด/คืนสิทธิ์ Node OLED และ GPIO pin 7 ใน Node-RED อัตโนมัติ

---

### 3. Cellular Manager (4G LTE / Fixed IP / Private APN / Watchdog)
> Endpoints: `/api/cellular/*`

<p align="center">
  <img src="docs/images/th/cellular-dashboard.png" alt="Cellular Dashboard — Real-time 4G LTE RF Signal & Modem Telemetry" width="96%" />
</p>

- **Real-time 4G LTE Dashboard**: แสดงสถานะการเชื่อมต่อ, Cellular IP, PDP Context IP, ค่ายมือถือ, เทคโนโลยีและย่านความถี่ (`4G LTE B3 FDD`), คุณภาพสัญญาณ RF เชิงลึก (`RSSI`, `RSRP`, `RSRQ`, `SINR`, `CSQ`, `Cell ID`, `PCI`), ข้อมูลซิม/โมดูล (`ICCID`, `IMEI`, `IMSI`, `Firmware`, USB Mode), ปริมาณข้อมูล (`Rx/Tx`) และปุ่มควบคุมด่วน (**Reconnect** / **Soft Reboot AT** / **IRIV GPIO 6 Hard Reset**)
- **SIM & APN / Fixed IP Provisioning**:
  - จัดการ SIM PIN (ปลดล็อก, เปิด/ปิด PIN Lock, เปลี่ยน PIN)
  - Preset ค่ายมือถือไทย (`AIS`, `TrueMove H`, `dtac`, `NT`) พร้อมสร้าง/สลับ Profile เองได้ไม่จำกัด
  - รองรับ **Fixed IP / Private APN** ครบถ้วน: APN, PDP Type (`IP` / `IPV6` / `IPV4V6`), Auth (`None` / `PAP` / `CHAP`), **Static PDP IP (`AT+CGDCONT`)**, Network Mode (`Auto` / `LTE Only` / `WCDMA`) และ Data Roaming
- **Auto-Reconnect Watchdog (3-Level Escalation)**:
  - ตรวจสอบ Ping Health Check ต่อเนื่อง หากเน็ตหลุดจะกู้คืนตามลำดับความรุนแรงพร้อม Cooldown และบันทึก Event Logs + **Export Diagnostics (`.json`)**
- **Interactive AT Command Console & Multi-Vendor Drivers**:
  - ส่งคำสั่ง AT ผ่าน Serial Lock อย่างปลอดภัย (ไม่ชนกับ Background Poller) พร้อมคำสั่งลัด, ทดสอบ Ping/DNS, รองรับไดรเวอร์ **Quectel** และ **SIMCom** และมี **Mock Hardware Simulator** สำหรับทดสอบบน Windows/macOS

---

### 4. Multi-WAN Routing, DHCP Router/NAT & Wi-Fi AP
> Endpoints: `/api/cellular/network/*`

<p align="center">
  <img src="docs/images/th/network-routing.png" alt="Network & Routing — Multi-WAN Priority, Ethernet DHCP Router, Wi-Fi AP & USB Mode" width="96%" />
</p>

- **Multi-WAN Priority & Failover**: จัดลำดับความสำคัญการออกอินเทอร์เน็ต (`eth0`, `eth1`, `wlan0`, `4G LTE`) ด้วยการลากวางหรือกดลูกศร พร้อมโหมดกำหนด Custom Route Metrics และจัดการ **Static Routes**
- **Per-Interface Ethernet & LAN DHCP Router / NAT**: ตั้งค่า `eth0` / `eth1` เป็น `DHCP Client`, `Static IP` หรือเปิดเป็น **LAN DHCP Server + NAT Router** (`dnsmasq` + `iptables`) เพื่อแชร์เน็ต 4G ให้ PLC / HMI / กล้อง IP พร้อมหน้าดูตาราง **DHCP Leases** และ **Lockout Confirmation Modal** ป้องกันเผลอตัดการเชื่อมต่อตัวเอง
- **Wi-Fi 3-Mode Manager (`wlan0`)**: สลับการทำงานระหว่าง **Wi-Fi Access Point (Hotspot)**, **Wi-Fi Client (สแกนและเชื่อมต่อ SSID)** หรือปิดใช้งาน พร้อมระบบ **Node-RED Hotspot Takeover**
- **Cellular IP & Quectel USB Network Mode**: ตั้งค่า `DHCP` / `Static IPv4` + Custom DNS (Apply DNS ลง `resolv.conf` อัตโนมัติทั้ง ECM, QMI, MBIM) และสลับโหมด USB (`ECM`, `QMI`, `RNDIS`, `MBIM`) ผ่าน `AT+QCFG="usbnet"`

---

### 5. Remote Support (Cloudflare Tunnel) & Web Terminal
> Endpoints: `/api/remote/*`

<table>
  <tr>
    <td width="50%">
      <img src="docs/images/th/remote-support.png" alt="Remote Support — 1-Click Cloudflare Quick Tunnel" width="100%" />
      <p align="center"><sub><strong>Remote Support (Cloudflare Quick &amp; Named Tunnel)</strong></sub></p>
    </td>
    <td width="50%">
      <img src="docs/images/th/web-terminal.png" alt="Web Terminal — Interactive Raspberry Pi Shell" width="100%" />
      <p align="center"><sub><strong>Web Terminal (xterm.js + Linux PTY)</strong></sub></p>
    </td>
  </tr>
</table>

- **Cloudflare Quick Tunnel (1-Click Remote Support)**:
  - กดปุ่มเดียวเพื่อเปิดลิงก์ HTTPS ชั่วคราว (`https://*.trycloudflare.com`) ทะลุ **4G CGNAT** และ Firewall โดยไม่ต้องเปิด Port Forward และไม่ต้องสมัครบัญชี Cloudflare
  - **Temporary Support Passcode**: สุ่มรหัสผ่านชั่วคราวสำหรับบัญชี `support` (ไม่ต้องแชร์รหัส `admin` จริง) พร้อมปุ่ม **"คัดลอกข้อความส่งให้ Support"** เพื่อส่งทาง LINE / แชทได้ทันที
  - **Auto-Expire Timer & Kill Switch**: ตั้งเวลาปิดอัตโนมัติ (15 นาที – 4 ชั่วโมง), ต่อเวลา +30 นาที และกดปิดได้ทุกเมื่อจากแถบด้านบน (ยกเลิกบัญชี `support` และตัด Web Terminal ทันที)
  - รองรับ **Cloudflare Named Tunnel** (ใส่ Token จาก Zero Trust Dashboard) สำหรับลิงก์โดเมนถาวร
- **Web Terminal (Interactive Raspberry Pi Shell)**:
  - เข้าใช้งาน Linux Shell จริงในเบราว์เซอร์ (`xterm.js` + Linux PTY ผ่าน WebSocket) ได้ทั้งผ่าน LAN และผ่าน Cloudflare Tunnel
  - มาพร้อมปุ่มคำสั่งตรวจสอบด่วนสำหรับ Cytron IRIV (`System & Uptime`, `IP & Routes`, `USB / 4G Modem`, `NetworkManager`, `Service Status`, `Recent Logs`, `Disk & RAM`)

---

### 6. System Auto-Updater & Safe Rollback
> Endpoints: `/api/updater/*`

<p align="center">
  <img src="docs/images/th/settings-updater.png" alt="System Auto-Updater — 1-Click Update, Maintenance Window & Safe Rollback" width="96%" />
</p>

- **Web-based 1-Click Update & Scheduled Auto-Update**:
  - รองรับทั้ง **GitHub Releases (`Stable`)** พร้อมแสดง Release Notes / ตรวจสอบ `SHA256SUMS` และโหมดติดตาม **Branch `main`**
  - ตรวจสอบเวอร์ชันใหม่อัตโนมัติเบื้องหลังพร้อมแถบแจ้งเตือนบนหน้าเว็บ และเปิด **Scheduled Auto-Install** เฉพาะช่วง Maintenance Window (เช่น `03:00` น.) ได้
- **Safety & Auto-Rollback**:
  - รันสคริปต์อัปเดตแยก cgroup ผ่าน `systemd-run` (`deploy/update.sh`), สำรองไฟล์แอปและฐานข้อมูล SQLite อัตโนมัติก่อนติดตั้ง และตรวจ `/api/health` หลังรีสตาร์ต — หากไม่ผ่านจะ **Rollback กลับเวอร์ชันเดิมให้อัตโนมัติ** และสามารถกดย้อนกลับเวอร์ชันเองได้จากหน้า Settings

---

### 7. Operational Essentials & External Alerting (ใหม่ใน v1.2.0)
> Endpoints: `/api/notifications/*`, `/api/telemetry/*`, `/api/backup/*`, `/api/services/*`, `/api/system/time-identity`

- **Unified Notification Engine & 4G SMS Remote Commands**:
  - ส่งต่อเหตุการณ์จาก Alarm Rules และ Watchdog ออกไปยัง **Telegram Bot**, **LINE Messaging API**, **Generic Webhook** (Discord/Slack/Teams/n8n/SCADA), **MQTT**, **SMTP Email** และ **4G SMS** (รองรับทั้งอังกฤษและไทย UCS2 อัตโนมัติ) พร้อม **Offline Retry Queue** ที่ส่งซ้ำทันทีเมื่อเน็ตกลับมา
  - รองรับการสั่งงานระยะไกลผ่าน **4G SMS** เฉพาะเบอร์ใน Whitelist (+ Optional PIN) เช่น `STATUS`, `REBOOT`, `4G RESET`, `TUNNEL START/STOP` แม้ในขณะที่อินเทอร์เน็ตล่ม
- **Telemetry History Charts & โควต้าซิม 4G รายเดือน**:
  - เก็บประวัติย้อนหลังใน SQLite Ring Buffer (**24 ชม. / 7 วัน / 30 วัน**) แสดงกราฟ SVG แบบเบาๆ (CPU, RAM, อุณหภูมิ SoC, 4G RSRP/SINR, WAN Uptime) พร้อมตัวนับโควต้าซิมรายเดือนที่ผูกเข้ากับ Alarm Rules (`sim_data_used_percent`)
- **System Identity, Timezone / NTP & ฮาร์ดแวร์ RTC (`PCF85063`)**:
  - ตั้งค่า Hostname, โซนเวลา, NTP Auto-Sync และตรวจสอบ/ซิงก์นาฬิกา Hardware RTC (`PCF85063`) พร้อมสถานะแบตเตอรี่
- **Config Backup / Restore & Clone Profile**:
  - แยกโหมด **Clone Profile** (ตัดรหัสผ่าน/Token และค่าเฉพาะเครื่องป้องกัน IP ชนกันเวลา Deploy หลายสิบเครื่อง) และ **Full Encrypted Backup** (`AES-256-GCM` + `scrypt`) พร้อม Dry-Run Preview และ Pre-Restore Snapshot อัตโนมัติ
- **Service Manager, Live Logs (`journalctl`) & Lightweight Docker Manager**:
  - จัดการ `systemd` services (พร้อมปักหมุด Service เองได้), ดู/กรอง/สตรีมสด/ดาวน์โหลด Log จาก `journalctl` และแสดงแท็บจัดการ **Docker Containers** อัตโนมัติเฉพาะเครื่องที่ติดตั้ง Docker ไว้
  - ดูแผนพัฒนาเฟสถัดไป (**v1.3** Hardware Commissioning และ **v2.0** OT VPN & Fleet Agent) ได้ใน [docs/ROADMAP.md](docs/ROADMAP.md)

---

## สถาปัตยกรรมระบบ (System Architecture)

```mermaid
flowchart LR
    subgraph Client["Web Browser (LAN / Wi-Fi AP / Cloudflare HTTPS)"]
        UI["React + Vite SPA\n(TH/EN, OLED Canvas, xterm.js)"]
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

## การติดตั้งบนบอร์ด Cytron IRIV (Raspberry Pi OS)

*(รองรับ Raspberry Pi OS Bullseye / Bookworm / Trixie — ไม่ต้องติดตั้ง Node.js ล่วงหน้า เพราะโปรเจกต์รวมไฟล์ Frontend ที่ Build แล้วไว้ใน `backend/static/`)*

### ติดตั้งแบบบรรทัดเดียว (แนะนำสำหรับบอร์ดใหม่ และใช้รันอัปเดตซ้ำได้)

```bash
curl -fsSL https://raw.githubusercontent.com/CytronTH/iriv-manager/main/deploy/bootstrap.sh | sudo bash
```

หรือระบุพอร์ต / รหัสผ่าน Admin เริ่มต้น / นโยบาย Node-RED / รีบูตอัตโนมัติในบรรทัดเดียว:

```bash
curl -fsSL https://raw.githubusercontent.com/CytronTH/iriv-manager/main/deploy/bootstrap.sh | sudo bash -s -- \
  --port 8080 --password yourpassword --keep-nodered --reboot
```

#### ตัวเลือกเสริม (Installer Flags)
| Flag | คำอธิบาย |
| :--- | :--- |
| `--port <PORT>` | กำหนดพอร์ต Web UI (ค่าเริ่มต้น `8080`) |
| `--password <PASS>` | กำหนดรหัสผ่านเริ่มต้นของบัญชี `admin` (ค่าเริ่มต้น `irivadmin`) |
| `--keep-nodered` | คงการทำงานของ `nodered.service` ไว้ (IRIV Manager จะใช้ Selective Takeover) |
| `--disable-nodered` | หยุดและปิด Auto-start ของ `nodered.service` (เปิดกลับมาได้ตลอดในหน้า Settings) |
| `--reboot` | รีบูตบอร์ดอัตโนมัติหลังติดตั้งเสร็จ เพื่อให้การตั้งค่า GPIO 6 และ I2C-1 มีผลสมบูรณ์ |

> **Smart Node-RED Check (ค่าเริ่มต้น):** หากไม่ระบุ `--keep-nodered` หรือ `--disable-nodered` ตัวติดตั้งจะสแกนไฟล์ Flow ของ Node-RED ให้อัตโนมัติ — หากพบ **Custom Industrial Flows** (เช่น Modbus, MQTT, Serial, Database) จะเปิด Node-RED ทิ้งไว้ให้ทำงานต่ออย่างปลอดภัย แต่หากมีเฉพาะ Stock Demo Flows จะปิด `nodered.service` เพื่อประหยัด RAM และป้องกันการชนกันของ I2C/Wi-Fi

### ติดตั้งแบบ Clone เอง (ทางเลือก)

```bash
sudo apt update && sudo apt install -y git
git clone https://github.com/CytronTH/iriv-manager.git
cd iriv-manager
sudo bash deploy/install.sh --port 8080
```

สคริปต์ติดตั้งจะดำเนินการให้อัตโนมัติครบทั้ง 8 ขั้นตอน:
1. ติดตั้งแพ็กเกจระบบ (`python3-venv`, `gpiod`, `i2c-tools`, `libqmi-utils`, `libmbim-utils`, `dnsmasq-base`, `iptables`, `curl`)
2. ติดตั้ง **`cloudflared`** อัตโนมัติตามสถาปัตยกรรม (`arm64` / `armhf` / `amd64`)
3. เปิดไฟเลี้ยง Mini PCIe (`gpio=6=op,dh`) และบัส I2C (`dtparam=i2c_arm=on`, `i2c-dev`) ใน `/boot/firmware/config.txt` (หรือ `/boot/config.txt`)
4. ติดตั้ง udev rule `/etc/udev/rules.d/78-iriv-manager-mm-ignore.rules` ป้องกัน `ModemManager` แย่งพอร์ต Serial
5. ติดตั้งแอปไปที่ `/opt/iriv-manager`, สร้าง `/etc/iriv-manager.env`, และสร้าง Virtual Environment
6. ตรวจสอบ Node-RED แบบอัจฉริยะ (Smart Node-RED Check)
7. เปิดใช้งานและสตาร์ต `iriv-manager.service`

เปิดเบราว์เซอร์ไปที่ `http://<IRIV-IP>:8080` (ค่าเริ่มต้น: `admin` / `irivadmin`)

---

## ตัวอย่างการใช้งาน OLED / Alarm / Buzzer REST API

สามารถเรียกใช้จาก Node-RED (`http request` node), Python หรือ SCADA เพื่อแสดงข้อความขึ้นจอ OLED, สั่ง Alarm หรือสั่งเสียง Buzzer ได้ทันทีโดยใช้ `X-API-Key` จากหน้า **จอแสดงผล OLED → แท็บ Push API**:

```bash
# 1. ส่งข้อความชั่วคราวขึ้นจอ OLED พร้อมเสียง Buzzer
curl -X POST http://<IRIV-IP>:8080/api/oled/push \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <YOUR_OLED_API_KEY>" \
  -d '{
    "title": "LINE A STATUS",
    "lines": ["Temp: 42.5 C", "Pressure: 6.2 bar", "State: RUNNING"],
    "ttl_seconds": 20,
    "buzzer_pattern": "double_beep"
  }'

# 2. แจ้งเตือน Alarm ระดับ Critical (ขึ้นจอ OLED + ส่งเสียงซ้ำจนกว่าจะกด ACK)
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

## การรันบนเครื่องพัฒนา (Simulator Mode) & Tests

เมื่อรันบน Windows หรือ macOS (หรือกำหนด `IRIVM_MODE=mock`) ระบบจะเข้าสู่ **Hardware Simulator Mode** อัตโนมัติ (จำลองบอร์ด Cytron IRIV, โมเด็ม Quectel EC25-E, จอ OLED 128×64, ปุ่ม GPIO 4, Buzzer GPIO 19, Cloudflare Tunnel และ Auto-Updater)

```powershell
# 1. ติดตั้ง Backend dependencies
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Build Frontend (เฉพาะเมื่อแก้ไขโค้ดใน frontend/)
cd ..\frontend
npm.cmd install
npm.cmd run build

# 3. รัน IRIV Manager (เสิร์ฟทั้ง API และ Web UI บนพอร์ต 8080)
cd ..\backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8080
```

เปิดเบราว์เซอร์ที่ `http://127.0.0.1:8080` (ค่าเริ่มต้น: `admin` / `irivadmin`)

### การรัน Automated Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
