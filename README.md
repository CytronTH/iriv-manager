# IRIV Manager (`iriv-manager`)

แพลตฟอร์ม Web GUI แบบ Modular สำหรับจัดการและตรวจสอบบอร์ด **Cytron IRIV PiControl** (Raspberry Pi CM4/CM5) โดยมี **Cellular Manager** เป็นฟีเจอร์โมดูลหลักสำหรับจัดการการเชื่อมต่อ 4G LTE / Fixed IP / Private APN และออกแบบให้รองรับการเพิ่มฟีเจอร์อื่นในอนาคตได้ง่าย (เช่น GPIO/Relay I/O, RS485/Modbus, Wi-Fi/VPN)

---

## โครงสร้างฟีเจอร์ (Installed Modules)

### 1. System Overview & Platform Core (`/api/system/*`, `/api/auth/*`)
- **System Overview**: ตรวจสอบสุขภาพบอร์ด IRIV PiControl แบบ Real-time (Model, Hostname, OS, Kernel, CPU Load, Memory, Storage, SoC Temperature, System Uptime) พร้อมการ์ดสรุปสถานะของทุกโมดูลที่ติดตั้ง
- **Security**: Single Admin Login (`scrypt` + Signed JWT `HttpOnly` cookie + Brute-force rate limiter) และรองรับสองภาษา **ไทย / English**

### 2. Cellular Manager (`/api/cellular/*`)
- **Real-time Dashboard**: แสดงสถานะการเชื่อมต่อ, Cellular IP, ค่ายมือถือ, เทคโนโลยีและ Band (`4G LTE B3`), คุณภาพสัญญาณ RF เชิงลึก (`RSSI`, `RSRP`, `RSRQ`, `SINR`), ข้อมูลซิม/โมดูล (`ICCID`, `IMSI`, `IMEI`, `Firmware`), ปริมาณข้อมูล (`Rx/Tx`) และปุ่มควบคุมด่วน (Reconnect / Soft Reboot / **IRIV GPIO 6 Hard Reset**)
- **SIM & APN / Fixed IP Provisioning**:
  - ปลดล็อก SIM PIN, เปิด/ปิด PIN Lock และเปลี่ยนรหัส PIN
  - Preset ค่ายมือถือไทย (`AIS`, `TrueMove H`, `dtac`, `NT`) + สร้างและสลับ Profile เอง
  - รองรับ **Fixed IP / Private APN** ครบถ้วน: APN, PDP Type (`IP`/`IPV6`/`IPV4V6`), Auth (`None`/`PAP`/`CHAP` + Username/Password), **Static PDP IP (`AT+CGDCONT`)**, Network Mode (`Auto`/`LTE Only`/`WCDMA`), และ Data Roaming
- **Linux Network Interface, USB Mode & Failover Routing**:
  - ตั้งค่า `DHCP` หรือ `Static IPv4` + Custom DNS บน Linux Interface (`usb0`/`wwan0`) ผ่าน `NetworkManager (nmcli)` หรือ `iproute2`
  - สลับโหมด USB Network (`ECM`, `QMI`, `RNDIS`, `MBIM`) ผ่าน `AT+QCFG="usbnet"`
  - ตั้งค่า Failover Priority (`Ethernet หลัก → Cellular สำรอง`, `Cellular หลัก → Ethernet สำรอง`, หรือ Custom Route Metrics)
- **Auto-Reconnect Watchdog (3-Level Escalation)**:
  - Ping Health Check ต่อเนื่อง หากเน็ตหลุดจะกู้คืนทีละขั้น: **1) PDP/Interface Bounce → 2) Soft Reset (`AT+CFUN=1,1`) → 3) IRIV GPIO 6 Hardware Power Cycle** (พร้อม Cooldown)
  - Event Logs + **Export Diagnostics (.json)**
- **Interactive AT Command Console & Diagnostics**: ส่งคำสั่ง AT อย่างปลอดภัยผ่าน Serial Lock พร้อมคำสั่งลัด และทดสอบ Ping / DNS
- **Hardware Simulator Mode (Mock Quectel EC25-E)**: เปิดใช้งานอัตโนมัติบน Windows/macOS (หรือ `IRIVM_MODE=mock`)

### 3. Remote Support & Web Terminal (`/api/remote/*`)
- **Cloudflare Quick Tunnel (1-Click Remote Support)**:
  - กดปุ่มเดียวเพื่อเปิดลิงก์ HTTPS ชั่วคราว (`https://*.trycloudflare.com`) ทะลุ 4G CGNAT และ Firewall โดยไม่ต้องเปิด Port Forward และไม่ต้องสมัครบัญชี
  - **Temporary Support Passcode**: สร้างรหัสผ่านชั่วคราวสำหรับบัญชี `support` อัตโนมัติ (ลูกค้าไม่ต้องแชร์รหัส `admin` จริง) พร้อมปุ่ม **"คัดลอกข้อความส่งให้ Support"** เพื่อวางส่งทาง LINE/แชทได้ทันที
  - **Auto-Expire Timer & Kill Switch**: ตั้งเวลาปิดอัตโนมัติ (15 นาที – 4 ชั่วโมง), ต่อเวลา +30 นาที และกดปิดได้ทุกเมื่อจากแถบแจ้งเตือนด้านบน (ยกเลิกสิทธิ์บัญชี `support` และตัด Web Terminal ทันที)
  - รองรับ **Cloudflare Named Tunnel** (ใส่ Token เอง) สำหรับผู้ที่ต้องการลิงก์โดเมนถาวร
- **Web Terminal (Interactive Raspberry Pi Shell)**:
  - Terminal จริงในเบราว์เซอร์ (`xterm.js` + Linux PTY ผ่าน WebSocket) ใช้งานได้ทั้งผ่าน LAN และผ่าน Cloudflare Tunnel
  - มาพร้อมปุ่มคำสั่งตรวจสอบด่วนสำหรับ IRIV PiControl (`uname`, `ip a/r`, `lsusb`, `nmcli`, `systemctl status`, `journalctl`) และ Simulator Shell เมื่อทดสอบบน Windows/macOS

### 4. System Auto-Updater (`/api/updater/*`)
- **Web-based 1-Click Update & Scheduled Auto-Update**:
  - รองรับทั้ง **GitHub Releases (`Stable`)** พร้อมแสดง Release Notes / ตรวจสอบ `SHA256SUMS` และโหมดติดตาม **Branch `main`**
  - ตรวจสอบเวอร์ชันใหม่อัตโนมัติเบื้องหลังพร้อมแถบแจ้งเตือนบนหน้าเว็บ และเลือกเปิด **Scheduled Auto-Install** เฉพาะช่วง Maintenance Window (เช่น `03:00` น.) ได้
- **Safety & Auto-Rollback**:
  - รันสคริปต์อัปเดตแยก cgroup ผ่าน `systemd-run` (`deploy/update.sh`), สำรองไฟล์แอปและฐานข้อมูล SQLite อัตโนมัติก่อนติดตั้ง และตรวจสอบ `/api/health` หลังรีสตาร์ต (หากไม่ผ่านจะ Rollback กลับเวอร์ชันเดิมให้อัตโนมัติ)
  - รองรับการกด **Rollback** กลับเวอร์ชันก่อนหน้าจากหน้า Settings และรองรับ Mock Mode บน Windows/macOS สำหรับทดสอบ flow การอัปเดตครบขั้นตอน

---

## การติดตั้งบน IRIV PiControl (Raspberry Pi OS)

*(ไม่ต้องติดตั้ง Node.js และไม่ต้องติดตั้ง `git` ล่วงหน้า เพราะสคริปต์จัดการให้ครบพร้อมไฟล์ Frontend ที่ Build แล้วใน `backend/static/`)*

### ติดตั้งแบบบรรทัดเดียว (แนะนำสำหรับบอร์ดใหม่และใช้อัปเดตซ้ำได้)

```bash
curl -fsSL https://raw.githubusercontent.com/CytronTH/iriv-manager/main/deploy/bootstrap.sh | sudo bash
```

หรือระบุพอร์ต / รหัสผ่าน Admin เริ่มต้น / รีบูตอัตโนมัติในบรรทัดเดียว:

```bash
curl -fsSL https://raw.githubusercontent.com/CytronTH/iriv-manager/main/deploy/bootstrap.sh | sudo bash -s -- --port 8080 --password yourpassword --reboot
```

### ติดตั้งแบบ Clone เอง (ทางเลือก)

1. Clone โปรเจกต์และรันสคริปต์ติดตั้งบน **IRIV PiControl**:
   ```bash
   sudo apt update && sudo apt install -y git
   git clone https://github.com/CytronTH/iriv-manager.git
   cd iriv-manager
   sudo bash deploy/install.sh --port 8080
   ```
   *(เฉพาะกรณีที่แก้ไขโค้ด Frontend เอง ให้รัน `cd frontend && npm install && npm run build` บนเครื่องพัฒนาที่มี Node.js 20+ ก่อน deploy)*
   สคริปต์จะติดตั้งและตั้งค่าให้อัตโนมัติ:
   - ติดตั้ง `python3-venv`, `gpiod`, `libqmi-utils`, `libmbim-utils` และ **`cloudflared`** (สำหรับ Remote Support Tunnel)
   - เพิ่ม `gpio=6=op,dh` ใน `/boot/firmware/config.txt` (หรือ `/boot/config.txt`) เพื่อเปิดไฟเลี้ยง Mini PCIe ตอนบูต
   - ติดตั้ง udev rule `/etc/udev/rules.d/99-iriv-manager-mm-ignore.rules` กัน `ModemManager` แย่งพอร์ต Serial
   - ติดตั้งไปที่ `/opt/iriv-manager`, ตั้งค่า `/etc/iriv-manager.env`, และเปิดใช้งาน `iriv-manager.service`

3. เปิด Browser ไปที่ `http://<IRIV-IP>:8080`

---

## การรันและทดสอบบนเครื่องพัฒนา (Windows / macOS / Linux Mock Mode)

```powershell
# 1. ติดตั้ง Backend dependencies
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Build Frontend
cd ..\frontend
npm.cmd install
npm.cmd run build

# 3. รัน IRIV Manager (เสิร์ฟทั้ง API และ Web UI บนพอร์ต 8080)
cd ..\backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8080
```

เปิด Browser ที่ `http://127.0.0.1:8080` (ค่าเริ่มต้น: `admin` / `irivadmin`)

---

## การรัน Automated Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
