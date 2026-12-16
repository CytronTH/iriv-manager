# IRIV Pi Cellular Manager (`PiCellularManager`)

เครื่องมือ Web GUI สำหรับจัดการการเชื่อมต่อเครือข่ายเซลลูลาร์ (4G LTE) บนบอร์ด **Cytron IRIV PiControl** (Raspberry Pi CM4/CM5 + Mini PCIe 4G LTE Modem เช่น Quectel EC25 / EG25-G) ช่วยให้ตั้งค่าซิม, **Fixed IP / Private APN**, **Static IP บน Linux Interface**, **Failover Routing**, **Watchdog กู้คืนอัตโนมัติ**, และ **AT Console** ผ่าน Browser ได้ง่ายๆ โดยไม่ต้องพิมพ์ AT Command เองผ่าน `minicom`

---

## ความสามารถหลัก (Key Features)

- **Real-time Dashboard**: แสดงสถานะการเชื่อมต่อ, IP ของเซลลูลาร์, ค่ายมือถือ, เทคโนโลยีและย่านความถี่ (`4G LTE B3`), ค่าสัญญาณ RF เชิงลึก (`RSSI`, `RSRP`, `RSRQ`, `SINR`), ข้อมูลซิม/โมดูล (`ICCID`, `IMSI`, `IMEI`, `Firmware`), ปริมาณข้อมูล (`Rx/Tx`), และปุ่มควบคุมด่วน (Reconnect / Soft Reboot / **IRIV GPIO 6 Hard Reset**)
- **SIM & APN / Fixed IP Provisioning**:
  - ปลดล็อก SIM PIN, เปิด/ปิด PIN Lock และเปลี่ยนรหัส PIN
  - Preset ค่ายมือถือไทย (`AIS`, `TrueMove H`, `dtac`, `NT`) พร้อมสร้างและสลับ Profile เอง
  - รองรับ **Fixed IP / Private APN** เต็มรูปแบบ: APN, PDP Type (`IP`/`IPV6`/`IPV4V6`), Auth (`None`/`PAP`/`CHAP` + Username/Password), **Static PDP IP (`AT+CGDCONT`)**, Network Mode (`Auto`/`LTE Only`/`WCDMA`), และ Data Roaming
- **Linux Network Interface, USB Mode & Failover Routing**:
  - ตั้งค่า `DHCP` หรือ `Static IPv4` + Custom DNS บน Linux Interface (`usb0` / `wwan0`) ผ่าน `NetworkManager (nmcli)` หรือ `iproute2`
  - สลับโหมด USB Network (`ECM`, `QMI`, `RNDIS`, `MBIM`) ผ่าน `AT+QCFG="usbnet"`
  - ตั้งค่าลำดับความสำคัญเครือข่าย (`Ethernet หลัก → Cellular สำรอง`, `Cellular หลัก → Ethernet สำรอง`, หรือกำหนด Route Metric เอง)
- **Auto-Reconnect Watchdog (3-Level Recovery)**:
  - ตรวจสอบ Ping เป็นระยะผ่าน Cellular Interface หากหลุดจะกู้คืนทีละขั้น: **1) PDP/Interface Bounce → 2) Soft Reset (`AT+CFUN=1,1`) → 3) IRIV GPIO 6 Hardware Power Cycle** (พร้อม Cooldown)
  - บันทึก Event Logs พร้อมค้นหา กรอง และ **Export Diagnostics (.json)**
- **Interactive AT Command Console & Diagnostics**: ส่งคำสั่ง AT ตรงไปยังโมดูลอย่างปลอดภัยด้วย Serial Lock + คำสั่งลัด + ทดสอบ Ping / DNS
- **Bilingual UI (ไทย / English)** + **Single Admin Login** + **Hardware Simulator Mode (Mock Quectel EC25-E)** สำหรับทดสอบบน Windows/PC ได้ทันทีโดยไม่ต้องต่อฮาร์ดแวร์จริง

---

## การติดตั้งบน IRIV PiControl (Raspberry Pi OS)

1. Build หน้าเว็บเป็น Static Bundle (ทำบนเครื่องพัฒนาที่มี Node.js แล้วคัดลอกทั้งโปรเจกต์ไปที่ IRIV PiControl หรือทำบน Pi โดยตรง):
   ```bash
   cd frontend
   npm install
   npm run build
   ```
   *(ไฟล์ที่ Build แล้วจะถูกวางไว้ที่ `backend/static/` โดยอัตโนมัติ เพื่อให้ FastAPI เสิร์ฟจากพอร์ตเดียวโดยไม่ต้องใช้ Node.js บน Pi)*

2. รันสคริปต์ติดตั้งบน **IRIV PiControl**:
   ```bash
   sudo bash deploy/install.sh --port 8080
   ```
   สคริปต์จะดำเนินการให้ครบอัตโนมัติ:
   - ติดตั้ง `python3-venv` และ `gpiod`
   - เพิ่ม `gpio=6=op,dh` ใน `/boot/firmware/config.txt` (หรือ `/boot/config.txt`) เพื่อเปิดไฟเลี้ยงช่อง Mini PCIe อัตโนมัติทุกครั้งที่เปิดเครื่อง
   - ติดตั้ง udev rule `/etc/udev/rules.d/99-iriv-cellular-mm-ignore.rules` ป้องกัน `ModemManager` แย่งพอร์ต Serial ของ Quectel/SIMCom
   - สร้าง Python venv, ตั้งรหัสผ่าน Admin เริ่มต้น, และเปิด `systemd` service (`iriv-cellular-manager.service`)

3. เปิด Browser ไปที่ `http://<IRIV-IP>:8080`

---

## การรันและทดสอบบนเครื่องพัฒนา (Windows / macOS / Linux Mock Mode)

ระบบจะเข้าสู่ **Simulator Mode** อัตโนมัติบน Windows (หรือกำหนด `PICM_MODE=mock` บน Linux):

```powershell
# 1. ติดตั้ง Backend dependencies
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Build Frontend
cd ..\frontend
npm.cmd install
npm.cmd run build

# 3. รัน Backend (เสิร์ฟทั้ง API และ Web UI บนพอร์ต 8080)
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
