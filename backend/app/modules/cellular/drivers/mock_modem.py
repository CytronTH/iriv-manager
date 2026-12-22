"""Full stateful virtual Quectel EC25-E AT transport for development, testing, and demo mode."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

from app.modules.cellular.serial_transport import ATResponse

SIGNAL_PRESETS: dict[str, dict[str, int]] = {
    "EXCELLENT": {"csq": 28, "rsrp": -74, "rsrq": -7, "rssi": -57, "sinr": 24},
    "GOOD": {"csq": 22, "rsrp": -86, "rsrq": -10, "rssi": -69, "sinr": 16},
    "FAIR": {"csq": 15, "rsrp": -99, "rsrq": -13, "rssi": -83, "sinr": 8},
    "POOR": {"csq": 8, "rsrp": -112, "rsrq": -17, "rssi": -97, "sinr": 1},
    "NO_SIGNAL": {"csq": 99, "rsrp": -140, "rsrq": -20, "rssi": -115, "sinr": -5},
}


class MockATTransport:
    """Virtual Quectel EC25-E AT command engine implementing ATTransport."""

    def __init__(self) -> None:
        self.port_name: str = "/dev/ttyUSB2 (SIMULATOR)"
        self.baudrate: int = 115200
        self._lock = asyncio.Lock()

        # Stateful modem attributes
        self.manufacturer: str = "Quectel"
        self.model: str = "EC25-E"
        self.firmware: str = "EC25EFAR06A12M4G"
        self.imei: str = "864291045821903"
        self.imsi: str = "520030019283746"
        self.iccid: str = "89660319001234567890"
        self.sim_pin: str = "1234"
        self.pin_lock_enabled: bool = False
        self.sim_state: str = "READY"  # READY | SIM PIN | SIM PUK | NOT INSERTED
        self.carrier: str = "AIS 4G LTE"
        self.signal_preset: str = "GOOD"
        self.usbnet_mode: int = 1  # 1 = ECM
        self.nwscanmode: int = 0  # 0 = AUTO
        self.roamservice: int = 1  # 1 = home only
        self.pdp_active: bool = True
        self.pdp_type: str = "IP"
        self.apn: str = "internet"
        self.auth_type: int = 0
        self.auth_user: str = ""
        self.auth_pass: str = ""
        self.static_pdp_ip: str = ""
        self.assigned_ip: str = "100.84.215.42"
        self.simulate_outage: bool = False
        self.reboot_count: int = 0
        self._sms_inbox: list[dict[str, Any]] = []
        self._sms_outbox: list[dict[str, Any]] = []
        self._sms_next_index: int = 1
        self._sms_ref: int = 100

    def is_connected(self) -> bool:
        return True

    async def close(self) -> None:
        return None

    async def reconfigure(self, port: str, baudrate: int) -> None:
        self.baudrate = baudrate
        if port and port.lower() != "auto":
            self.port_name = f"{port} (SIMULATOR)"

    def get_simulator_state(self) -> dict[str, Any]:
        return {
            "sim_state": self.sim_state,
            "sim_pin_hint": self.sim_pin,
            "signal_preset": self.signal_preset,
            "simulate_outage": self.simulate_outage,
            "carrier": self.carrier,
            "assigned_ip": self.static_pdp_ip or self.assigned_ip,
            "usbnet_mode": self.usbnet_mode,
            "apn": self.apn,
            "pdp_active": self.pdp_active,
            "reboot_count": self.reboot_count,
        }

    def apply_hardware_power_cycle(self) -> None:
        """Called when IRIV GPIO 6 power-cycle fires in simulator mode."""
        self.reboot_count += 1
        self.simulate_outage = False
        if self.sim_state == "READY":
            self.pdp_active = True

    def _effective_ip(self) -> str:
        if not self.pdp_active or self.sim_state != "READY" or self.signal_preset == "NO_SIGNAL":
            return "0.0.0.0"
        return self.static_pdp_ip or self.assigned_ip

    async def send_at(self, command: str, timeout: float = 5.0) -> ATResponse:
        async with self._lock:
            start = time.monotonic()
            await asyncio.sleep(0.015)
            cmd = command.strip()
            lines, ok, err = self._process_command(cmd)
            raw_parts = list(lines)
            raw_parts.append("OK" if ok else (err or "ERROR"))
            return ATResponse(
                command=cmd,
                lines=lines,
                raw="\n".join(raw_parts),
                ok=ok,
                error=err,
                duration_ms=int((time.monotonic() - start) * 1000),
            )

    def inject_inbound_sms(self, phone: str, body: str) -> dict[str, Any]:
        idx = self._sms_next_index
        self._sms_next_index += 1
        entry = {
            "index": idx,
            "status": "REC UNREAD",
            "phone": phone.strip(),
            "timestamp": time.strftime("%y/%m/%d,%H:%M:%S+28"),
            "body": body,
        }
        self._sms_inbox.append(entry)
        return entry

    async def send_sms_at(self, phone: str, body: str, timeout: float = 15.0) -> ATResponse:
        async with self._lock:
            start = time.monotonic()
            await asyncio.sleep(0.02)
            if self.sim_state != "READY":
                return ATResponse(
                    command="AT+CMGS",
                    lines=[],
                    raw="+CMS ERROR: SIM not ready",
                    ok=False,
                    error="+CMS ERROR: SIM not ready",
                    duration_ms=int((time.monotonic() - start) * 1000),
                )
            self._sms_ref += 1
            self._sms_outbox.append({"ref": self._sms_ref, "phone": phone.strip(), "body": body})
            return ATResponse(
                command=f'AT+CMGS="{phone.strip()}"',
                lines=[f"+CMGS: {self._sms_ref}"],
                raw=f"+CMGS: {self._sms_ref}\nOK",
                ok=True,
                duration_ms=int((time.monotonic() - start) * 1000),
            )

    def _process_command(self, cmd: str) -> tuple[list[str], bool, str | None]:
        u = cmd.upper()

        if u in ("AT", "ATE0", "ATE1"):
            return [], True, None

        if u == "ATI":
            return [self.manufacturer, self.model, f"Revision: {self.firmware}"], True, None
        if u == "AT+CGMI":
            return [self.manufacturer], True, None
        if u == "AT+CGMM":
            return [self.model], True, None
        if u == "AT+CGMR":
            return [self.firmware], True, None
        if u == "AT+CGSN":
            return [self.imei], True, None

        # SIM status & PIN commands
        if u == "AT+CPIN?":
            if self.sim_state == "NOT INSERTED":
                return [], False, "+CME ERROR: SIM not inserted"
            return [f"+CPIN: {self.sim_state}"], True, None

        m_pin = re.match(r'^AT\+CPIN="(\d+)"$', cmd, re.IGNORECASE)
        if m_pin:
            if self.sim_state == "NOT INSERTED":
                return [], False, "+CME ERROR: SIM not inserted"
            if m_pin.group(1) == self.sim_pin:
                self.sim_state = "READY"
                self.pdp_active = True
                return [], True, None
            return [], False, "+CME ERROR: incorrect password"

        m_clck = re.match(r'^AT\+CLCK="SC",([01]),"(\d+)"$', cmd, re.IGNORECASE)
        if m_clck:
            if self.sim_state != "READY":
                return [], False, "+CME ERROR: SIM PIN required"
            if m_clck.group(2) != self.sim_pin:
                return [], False, "+CME ERROR: incorrect password"
            self.pin_lock_enabled = m_clck.group(1) == "1"
            return [], True, None

        m_cpwd = re.match(r'^AT\+CPWD="SC","(\d+)","(\d+)"$', cmd, re.IGNORECASE)
        if m_cpwd:
            if m_cpwd.group(1) != self.sim_pin:
                return [], False, "+CME ERROR: incorrect password"
            self.sim_pin = m_cpwd.group(2)
            return [], True, None

        if u in ("AT+QCCID", "AT+CCID", "AT+CICCID"):
            if self.sim_state == "NOT INSERTED":
                return [], False, "+CME ERROR: SIM not inserted"
            return [f"+QCCID: {self.iccid}"], True, None

        if u == "AT+CIMI":
            if self.sim_state != "READY":
                return [], False, "+CME ERROR: SIM failure"
            return [self.imsi], True, None

        # Signal & RF servingcell
        if u == "AT+CSQ":
            preset = SIGNAL_PRESETS.get(self.signal_preset, SIGNAL_PRESETS["GOOD"])
            return [f"+CSQ: {preset['csq']},99"], True, None

        if u == 'AT+QENG="SERVINGCELL"':
            if self.sim_state != "READY" or self.signal_preset == "NO_SIGNAL":
                return ['+QENG: "servingcell","SEARCH"'], True, None
            p = SIGNAL_PRESETS.get(self.signal_preset, SIGNAL_PRESETS["GOOD"])
            if self.nwscanmode == 2:
                return [
                    f'+QENG: "servingcell","NOCONN","WCDMA",520,03,1234,56789,10562,123,0,{p["rsrp"]},{p["rsrq"]}'
                ], True, None
            return [
                f'+QENG: "servingcell","NOCONN","LTE","FDD",520,03,1A2B3C4,125,1850,3,5,5,1234,'
                f'{p["rsrp"]},{p["rsrq"]},{p["rssi"]},{p["sinr"]},45'
            ], True, None

        # Registration & Operator
        if u in ("AT+CREG?", "AT+CEREG?"):
            prefix = "+CEREG" if "CEREG" in u else "+CREG"
            if self.sim_state != "READY" or self.signal_preset == "NO_SIGNAL":
                return [f"{prefix}: 0,2"], True, None
            return [f"{prefix}: 0,1"], True, None

        if u == "AT+COPS?":
            if self.sim_state != "READY" or self.signal_preset == "NO_SIGNAL":
                return ["+COPS: 0"], True, None
            act = 2 if self.nwscanmode == 2 else 7
            return [f'+COPS: 0,0,"{self.carrier}",{act}'], True, None

        # PDP Context & APN
        if u == "AT+CGDCONT?":
            ip_field = self.static_pdp_ip or "0.0.0.0"
            return [f'+CGDCONT: 1,"{self.pdp_type}","{self.apn}","{ip_field}",0,0,0,0'], True, None

        m_cgdcont = re.match(
            r'^AT\+CGDCONT=(\d+),"(IP|IPV6|IPV4V6)","([^"]*)"(?:,"([^"]*)")?$',
            cmd,
            re.IGNORECASE,
        )
        if m_cgdcont:
            self.pdp_type = m_cgdcont.group(2).upper()
            self.apn = m_cgdcont.group(3)
            self.static_pdp_ip = m_cgdcont.group(4) or ""
            return [], True, None

        if u == "AT+QICSGP=1":
            return [
                f'+QICSGP: 1,"{self.apn}","{self.auth_user}","{self.auth_pass}",{self.auth_type}'
            ], True, None

        m_qicsgp = re.match(
            r'^AT\+QICSGP=(\d+),(\d+),"([^"]*)","([^"]*)","([^"]*)",(\d+)$',
            cmd,
            re.IGNORECASE,
        )
        if m_qicsgp:
            self.apn = m_qicsgp.group(3)
            self.auth_user = m_qicsgp.group(4)
            self.auth_pass = m_qicsgp.group(5)
            self.auth_type = int(m_qicsgp.group(6))
            return [], True, None

        if u.startswith("AT+CGAUTH="):
            return [], True, None

        m_cgact = re.match(r"^AT\+CGACT=([01]),(\d+)$", u)
        if m_cgact:
            if self.sim_state != "READY":
                return [], False, "+CME ERROR: SIM PIN required"
            self.pdp_active = m_cgact.group(1) == "1"
            return [], True, None

        if u in ("AT+CGPADDR=1", "AT+CGPADDR"):
            return [f'+CGPADDR: 1,"{self._effective_ip()}"'], True, None

        # Quectel QCFG commands
        if u == 'AT+QCFG="USBNET"':
            return [f'+QCFG: "usbnet",{self.usbnet_mode}'], True, None

        m_usbnet = re.match(r'^AT\+QCFG="USBNET",(\d+)$', u)
        if m_usbnet:
            val = int(m_usbnet.group(1))
            if val in (0, 1, 2, 3):
                self.usbnet_mode = val
                return [], True, None
            return [], False, "ERROR"

        m_nw = re.match(r'^AT\+QCFG="NWSCANMODE",(\d+)(?:,[01])?$', u)
        if m_nw:
            self.nwscanmode = int(m_nw.group(1))
            return [], True, None

        m_roam = re.match(r'^AT\+QCFG="ROAMSERVICE",(\d+)(?:,[01])?$', u)
        if m_roam:
            self.roamservice = int(m_roam.group(1))
            return [], True, None

        if u in ("AT+CFUN=1,1", "AT+QPOWD=1"):
            self.reboot_count += 1
            if self.pin_lock_enabled:
                self.sim_state = "SIM PIN"
                self.pdp_active = False
            else:
                self.pdp_active = self.sim_state == "READY"
            return [], True, None

        if u == "AT+CFUN?":
            return ["+CFUN: 1"], True, None

        # SMS AT commands (3GPP TS 27.005)
        if u in ("AT+CMGF=1", "AT+CMGF=0") or u.startswith("AT+CSCS=") or u.startswith("AT+CSMP="):
            return [], True, None

        if u.startswith("AT+CMGL="):
            if self.sim_state != "READY":
                return [], False, "+CMS ERROR: SIM not ready"
            out_lines: list[str] = []
            for msg in self._sms_inbox:
                out_lines.append(
                    f'+CMGL: {msg["index"]},"{msg["status"]}","{msg["phone"]}","","{msg["timestamp"]}"'
                )
                out_lines.append(str(msg["body"]))
            return out_lines, True, None

        m_cmgd = re.match(r"^AT\+CMGD=(\d+)$", u)
        if m_cmgd:
            idx = int(m_cmgd.group(1))
            self._sms_inbox = [m for m in self._sms_inbox if m["index"] != idx]
            return [], True, None

        return [], False, "ERROR"
