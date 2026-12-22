"""Base 3GPP TS 27.007 generic AT command modem driver."""

from __future__ import annotations

import re
from typing import Any

from app.modules.cellular.serial_transport import ATResponse, ATTransport

REG_STATUS_MAP = {
    0: "NOT_REGISTERED",
    1: "REGISTERED_HOME",
    2: "SEARCHING",
    3: "DENIED",
    4: "UNKNOWN",
    5: "REGISTERED_ROAMING",
}

AUTH_CODE_MAP = {
    "NONE": 0,
    "PAP": 1,
    "CHAP": 2,
}


def csq_to_rssi_dbm(csq: int | None) -> int | None:
    if csq is None or csq == 99 or csq < 0 or csq > 31:
        return None
    return -113 + (csq * 2)


def signal_quality_label(rssi_dbm: int | None, rsrp: int | None = None) -> str:
    if rsrp is not None:
        if rsrp >= -80:
            return "EXCELLENT"
        if rsrp >= -90:
            return "GOOD"
        if rsrp >= -105:
            return "FAIR"
        return "POOR"
    if rssi_dbm is None:
        return "NO_SIGNAL"
    if rssi_dbm >= -70:
        return "EXCELLENT"
    if rssi_dbm >= -85:
        return "GOOD"
    if rssi_dbm >= -100:
        return "FAIR"
    return "POOR"


class BaseModemDriver:
    """Generic 3GPP AT-command modem driver (fallback for standard LTE modems)."""

    driver_name: str = "generic"

    def __init__(self, transport: ATTransport) -> None:
        self.transport = transport

    async def send_raw(self, command: str, timeout: float = 5.0) -> ATResponse:
        return await self.transport.send_at(command, timeout=timeout)

    async def get_identity(self) -> dict[str, Any]:
        cgmi = await self.send_raw("AT+CGMI")
        cgmm = await self.send_raw("AT+CGMM")
        cgmr = await self.send_raw("AT+CGMR")
        cgsn = await self.send_raw("AT+CGSN")
        return {
            "driver": self.driver_name,
            "manufacturer": self._first_value(cgmi),
            "model": self._first_value(cgmm),
            "firmware": self._first_value(cgmr),
            "imei": self._extract_digits(cgsn, min_len=14),
            "port": self.transport.port_name,
            "baudrate": self.transport.baudrate,
        }

    async def get_sim_info(self) -> dict[str, Any]:
        cpin = await self.send_raw("AT+CPIN?")
        sim_state = self.parse_cpin(cpin)
        iccid = ""
        imsi = ""
        if sim_state == "READY":
            iccid = await self.get_iccid()
            cimi = await self.send_raw("AT+CIMI")
            imsi = self._extract_digits(cimi, min_len=10)
        return {
            "state": sim_state,
            "iccid": iccid,
            "imsi": imsi,
        }

    async def get_iccid(self) -> str:
        resp = await self.send_raw("AT+CCID")
        return self._extract_digits(resp, min_len=15)

    async def unlock_sim_pin(self, pin: str) -> ATResponse:
        return await self.send_raw(f'AT+CPIN="{pin}"', timeout=8.0)

    async def set_sim_pin_lock(self, enabled: bool, pin: str) -> ATResponse:
        mode = 1 if enabled else 0
        return await self.send_raw(f'AT+CLCK="SC",{mode},"{pin}"', timeout=8.0)

    async def change_sim_pin(self, old_pin: str, new_pin: str) -> ATResponse:
        return await self.send_raw(f'AT+CPWD="SC","{old_pin}","{new_pin}"', timeout=8.0)

    async def get_registration_and_operator(self) -> dict[str, Any]:
        cereg = await self.send_raw("AT+CEREG?")
        reg = self.parse_reg_status(cereg)
        if reg == "UNKNOWN":
            creg = await self.send_raw("AT+CREG?")
            reg = self.parse_reg_status(creg)
        cops = await self.send_raw("AT+COPS?")
        operator, rat_hint = self.parse_cops(cops)
        return {
            "registration": reg,
            "operator": operator,
            "rat_hint": rat_hint,
        }

    async def get_signal_metrics(self) -> dict[str, Any]:
        csq_resp = await self.send_raw("AT+CSQ")
        csq, ber = self.parse_csq(csq_resp)
        rssi_dbm = csq_to_rssi_dbm(csq)
        return {
            "csq": csq,
            "ber": ber,
            "rssi_dbm": rssi_dbm,
            "rsrp": None,
            "rsrq": None,
            "sinr": None,
            "rat": "UNKNOWN",
            "band": "",
            "earfcn": None,
            "cell_id": "",
            "pci": None,
            "quality": signal_quality_label(rssi_dbm),
        }

    async def get_pdp_address(self, cid: int = 1) -> str:
        resp = await self.send_raw(f"AT+CGPADDR={cid}")
        for line in resp.lines:
            # +CGPADDR: 1,"10.20.30.40" or +CGPADDR: 1,10.20.30.40
            m = re.search(r'\+CGPADDR:\s*\d+\s*,\s*"?([0-9a-fA-F.:]+)"?', line)
            if m and m.group(1) != "0.0.0.0":
                return m.group(1)
        return ""

    async def get_usb_mode(self) -> str:
        return "UNKNOWN"

    async def set_usb_mode(self, mode: str) -> ATResponse:
        return ATResponse(
            command="",
            lines=[],
            raw="",
            ok=False,
            error=f"USB mode switching is not supported by generic driver (requested {mode})",
        )

    async def configure_apn_profile(self, profile: dict[str, Any], cid: int = 1) -> list[dict[str, Any]]:
        """Apply APN, PDP Type, Auth, optional Static PDP IP, and activate PDP context."""
        steps: list[dict[str, Any]] = []
        pdp_type = profile.get("pdp_type", "IP")
        apn = profile["apn"]
        static_ip = (profile.get("static_pdp_ip") or "").strip()
        auth_type = profile.get("auth_type", "NONE")
        username = profile.get("username", "")
        password = profile.get("password", "")

        if static_ip:
            cgdcont_cmd = f'AT+CGDCONT={cid},"{pdp_type}","{apn}","{static_ip}"'
        else:
            cgdcont_cmd = f'AT+CGDCONT={cid},"{pdp_type}","{apn}"'

        r1 = await self.send_raw(cgdcont_cmd, timeout=6.0)
        steps.append(
            {
                "step": "Set PDP Context (APN / Fixed PDP IP)",
                "command": cgdcont_cmd,
                "ok": r1.ok,
                "detail": "OK" if r1.ok else (r1.error or "Failed"),
            }
        )

        auth_code = AUTH_CODE_MAP.get(auth_type, 0)
        if auth_code == 0:
            auth_cmd = f"AT+CGAUTH={cid},0"
        else:
            auth_cmd = f'AT+CGAUTH={cid},{auth_code},"{password}","{username}"'
        r2 = await self.send_raw(auth_cmd, timeout=6.0)
        steps.append(
            {
                "step": "Configure PDP Authentication",
                "command": f"AT+CGAUTH={cid},{auth_code}" + (" (credentials hidden)" if auth_code else ""),
                "ok": r2.ok,
                "detail": "OK" if r2.ok else (r2.error or "Failed"),
            }
        )

        r3 = await self.send_raw(f"AT+CGACT=1,{cid}", timeout=10.0)
        steps.append(
            {
                "step": "Activate PDP Context",
                "command": f"AT+CGACT=1,{cid}",
                "ok": r3.ok,
                "detail": "OK" if r3.ok else (r3.error or "Failed"),
            }
        )
        return steps

    async def reactivate_pdp(self, cid: int = 1) -> bool:
        await self.send_raw(f"AT+CGACT=0,{cid}", timeout=8.0)
        resp = await self.send_raw(f"AT+CGACT=1,{cid}", timeout=10.0)
        return resp.ok

    async def soft_reboot(self) -> ATResponse:
        return await self.send_raw("AT+CFUN=1,1", timeout=8.0)

    # ── SMS (3GPP TS 27.005) ──────────────────────────────────────────────
    async def send_sms(self, phone: str, body: str, timeout: float = 15.0) -> ATResponse:
        return await self.transport.send_sms_at(phone, body, timeout=timeout)

    @staticmethod
    def _decode_maybe_ucs2(raw: str) -> str:
        s = raw.strip()
        if len(s) >= 4 and len(s) % 4 == 0 and re.fullmatch(r"[0-9A-Fa-f]+", s):
            try:
                decoded = bytes.fromhex(s).decode("utf-16-be")
                if any(ord(c) >= 32 for c in decoded):
                    return decoded
            except Exception:
                pass
        return s

    async def list_sms(self, status_filter: str = "ALL") -> list[dict[str, Any]]:
        await self.send_raw("AT+CMGF=1", timeout=3.0)
        resp = await self.send_raw(f'AT+CMGL="{status_filter}"', timeout=8.0)
        if not resp.ok:
            return []
        messages: list[dict[str, Any]] = []
        i = 0
        lines = resp.lines
        while i < len(lines):
            line = lines[i]
            m = re.match(
                r'^\+CMGL:\s*(\d+)\s*,\s*"([^"]*)"\s*,\s*"([^"]*)"\s*,\s*"[^"]*"\s*,\s*"([^"]*)"',
                line,
            )
            if m:
                idx = int(m.group(1))
                stat = m.group(2)
                sender = self._decode_maybe_ucs2(m.group(3))
                ts = m.group(4)
                body_lines: list[str] = []
                j = i + 1
                while j < len(lines) and not lines[j].startswith("+CMGL:"):
                    body_lines.append(lines[j])
                    j += 1
                raw_body = "\n".join(body_lines).strip()
                messages.append(
                    {
                        "index": idx,
                        "status": stat,
                        "phone": sender,
                        "timestamp": ts,
                        "body": self._decode_maybe_ucs2(raw_body),
                    }
                )
                i = j
            else:
                i += 1
        return messages

    async def delete_sms(self, index: int) -> ATResponse:
        return await self.send_raw(f"AT+CMGD={int(index)}", timeout=5.0)

    # ── Static Parsers ────────────────────────────────────────────────────
    @staticmethod
    def _first_value(resp: ATResponse) -> str:
        for line in resp.lines:
            cleaned = line.strip()
            if cleaned and not cleaned.startswith("+"):
                return cleaned
            if ":" in cleaned:
                return cleaned.split(":", 1)[1].strip()
        return ""

    @staticmethod
    def _extract_digits(resp: ATResponse, min_len: int = 10) -> str:
        for line in resp.lines:
            m = re.search(rf"(\d{{{min_len},}})", line)
            if m:
                return m.group(1)
        return ""

    @staticmethod
    def parse_cpin(resp: ATResponse) -> str:
        if not resp.ok:
            err = (resp.error or "").upper()
            if "SIM NOT INSERTED" in err or re.search(r"CME ERROR:\s*10\b", err):
                return "NOT INSERTED"
            if "SIM PIN" in err or re.search(r"CME ERROR:\s*11\b", err):
                return "SIM PIN"
            if "SIM PUK" in err or re.search(r"CME ERROR:\s*12\b", err):
                return "SIM PUK"
            return "UNKNOWN"
        for line in resp.lines:
            m = re.search(r"\+CPIN:\s*(.+)", line, re.IGNORECASE)
            if m:
                return m.group(1).strip().upper()
        return "UNKNOWN"

    @staticmethod
    def parse_csq(resp: ATResponse) -> tuple[int | None, int | None]:
        for line in resp.lines:
            m = re.search(r"\+CSQ:\s*(\d+)\s*,\s*(\d+)", line)
            if m:
                return int(m.group(1)), int(m.group(2))
        return None, None

    @staticmethod
    def parse_reg_status(resp: ATResponse) -> str:
        for line in resp.lines:
            m = re.search(r"\+C[E]?REG:\s*\d+\s*,\s*(\d+)", line)
            if m:
                return REG_STATUS_MAP.get(int(m.group(1)), "UNKNOWN")
        return "UNKNOWN"

    @staticmethod
    def parse_cops(resp: ATResponse) -> tuple[str, str]:
        act_map = {
            0: "GSM",
            2: "WCDMA",
            3: "EDGE",
            4: "HSDPA",
            5: "HSUPA",
            6: "HSPA",
            7: "LTE",
            12: "5G NR",
        }
        for line in resp.lines:
            m = re.search(r'\+COPS:\s*\d+\s*,\s*\d+\s*,\s*"([^"]*)"(?:\s*,\s*(\d+))?', line)
            if m:
                op = m.group(1).strip()
                act = act_map.get(int(m.group(2)), "") if m.group(2) is not None else ""
                return op, act
        return "", ""
