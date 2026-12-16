"""Quectel 4G/LTE modem driver (EC25 / EG25-G / EC200U — standard for IRIV PiControl)."""

from __future__ import annotations

import re
from typing import Any

from app.modules.cellular.drivers.base import (
    AUTH_CODE_MAP,
    BaseModemDriver,
    csq_to_rssi_dbm,
    signal_quality_label,
)
from app.modules.cellular.serial_transport import ATResponse

QUECTEL_USBNET_TO_NAME = {
    0: "QMI",
    1: "ECM",
    2: "MBIM",
    3: "RNDIS",
}
NAME_TO_QUECTEL_USBNET = {v: k for k, v in QUECTEL_USBNET_TO_NAME.items()}

QUECTEL_CONTEXT_TYPE = {
    "IP": 1,
    "IPV6": 2,
    "IPV4V6": 3,
}

QUECTEL_NWSCANMODE = {
    "AUTO": 0,
    "GSM": 1,
    "WCDMA": 2,
    "LTE": 3,
}


class QuectelDriver(BaseModemDriver):
    """Driver tailored for Quectel EC25 / EG25-G / EC200U modules on IRIV PiControl."""

    driver_name: str = "quectel"

    async def get_iccid(self) -> str:
        resp = await self.send_raw("AT+QCCID")
        val = self._extract_digits(resp, min_len=15)
        if val:
            return val
        return await super().get_iccid()

    async def get_signal_metrics(self) -> dict[str, Any]:
        base = await super().get_signal_metrics()
        qeng = await self.send_raw('AT+QENG="servingcell"')
        parsed = self.parse_qeng_servingcell(qeng)
        if parsed:
            base.update(parsed)
            if base["rssi_dbm"] is None and base["csq"] is not None:
                base["rssi_dbm"] = csq_to_rssi_dbm(base["csq"])
            base["quality"] = signal_quality_label(base["rssi_dbm"], base["rsrp"])
        return base

    async def get_usb_mode(self) -> str:
        resp = await self.send_raw('AT+QCFG="usbnet"')
        return self.parse_usbnet(resp)

    async def set_usb_mode(self, mode: str) -> ATResponse:
        code = NAME_TO_QUECTEL_USBNET.get(mode.upper())
        if code is None:
            return ATResponse(
                command="",
                lines=[],
                raw="",
                ok=False,
                error=f"Unsupported Quectel USB mode: {mode}",
            )
        return await self.send_raw(f'AT+QCFG="usbnet",{code}', timeout=6.0)

    async def configure_apn_profile(self, profile: dict[str, Any], cid: int = 1) -> list[dict[str, Any]]:
        steps: list[dict[str, Any]] = []
        pdp_type = profile.get("pdp_type", "IP")
        apn = profile["apn"]
        static_ip = (profile.get("static_pdp_ip") or "").strip()
        auth_type = profile.get("auth_type", "NONE")
        username = profile.get("username", "")
        password = profile.get("password", "")
        network_mode = profile.get("network_mode", "AUTO")
        roaming = bool(profile.get("roaming_enabled", False))

        # 1. Configure PDP Context (with optional Static PDP IP for enterprise Fixed IP SIMs)
        if static_ip:
            cgdcont_cmd = f'AT+CGDCONT={cid},"{pdp_type}","{apn}","{static_ip}"'
        else:
            cgdcont_cmd = f'AT+CGDCONT={cid},"{pdp_type}","{apn}"'
        r1 = await self.send_raw(cgdcont_cmd, timeout=6.0)
        steps.append(
            {
                "step": "Configure PDP Context (AT+CGDCONT)",
                "command": cgdcont_cmd,
                "ok": r1.ok,
                "detail": "OK" if r1.ok else (r1.error or "Failed"),
            }
        )

        # 2. Configure Quectel APN + Auth (AT+QICSGP)
        ctx_type = QUECTEL_CONTEXT_TYPE.get(pdp_type, 1)
        auth_code = AUTH_CODE_MAP.get(auth_type, 0)
        qicsgp_cmd = f'AT+QICSGP={cid},{ctx_type},"{apn}","{username}","{password}",{auth_code}'
        safe_cmd = f'AT+QICSGP={cid},{ctx_type},"{apn}","{username}","{"***" if password else ""}",{auth_code}'
        r2 = await self.send_raw(qicsgp_cmd, timeout=6.0)
        steps.append(
            {
                "step": "Configure Quectel APN & Authentication (AT+QICSGP)",
                "command": safe_cmd,
                "ok": r2.ok,
                "detail": "OK" if r2.ok else (r2.error or "Failed"),
            }
        )

        # 3. Network Scan Mode (AUTO / LTE / WCDMA)
        scan_code = QUECTEL_NWSCANMODE.get(network_mode, 0)
        nw_cmd = f'AT+QCFG="nwscanmode",{scan_code},1'
        r3 = await self.send_raw(nw_cmd, timeout=6.0)
        steps.append(
            {
                "step": f"Set Network Scan Mode ({network_mode})",
                "command": nw_cmd,
                "ok": r3.ok,
                "detail": "OK" if r3.ok else (r3.error or "Failed"),
            }
        )

        # 4. Data Roaming Policy
        roam_val = 2 if roaming else 1  # Quectel: 1=home only, 2=roam enabled
        roam_cmd = f'AT+QCFG="roamservice",{roam_val},1'
        r4 = await self.send_raw(roam_cmd, timeout=6.0)
        steps.append(
            {
                "step": f"Set Roaming Policy ({'Enabled' if roaming else 'Home Only'})",
                "command": roam_cmd,
                "ok": r4.ok,
                "detail": "OK" if r4.ok else (r4.error or "Failed"),
            }
        )

        # 5. Re-activate PDP Context
        await self.send_raw(f"AT+CGACT=0,{cid}", timeout=8.0)
        r5 = await self.send_raw(f"AT+CGACT=1,{cid}", timeout=12.0)
        steps.append(
            {
                "step": "Activate Cellular PDP Context (AT+CGACT)",
                "command": f"AT+CGACT=1,{cid}",
                "ok": r5.ok,
                "detail": "OK" if r5.ok else (r5.error or "Failed"),
            }
        )
        return steps

    # ── Quectel Parsers ───────────────────────────────────────────────────
    @staticmethod
    def _to_int(token: str) -> int | None:
        token = token.strip().strip('"')
        if not token or token == "-":
            return None
        try:
            return int(token)
        except ValueError:
            return None

    @classmethod
    def parse_qeng_servingcell(cls, resp: ATResponse) -> dict[str, Any] | None:
        if not resp.ok:
            return None
        for line in resp.lines:
            if not line.upper().startswith("+QENG:"):
                continue
            payload = line.split(":", 1)[1].strip()
            parts = [p.strip().strip('"') for p in payload.split(",")]
            if len(parts) < 3 or parts[0].lower() != "servingcell":
                continue

            # When SEARCH / LIMSRV, parts[1] is state and parts[2] may be missing
            rat = parts[2].upper() if len(parts) > 2 else "UNKNOWN"
            if rat == "LTE" and len(parts) >= 17:
                # +QENG: "servingcell","NOCONN","LTE","FDD",MCC,MNC,cellid,PCID,earfcn,band,ul_bw,dl_bw,tac,RSRP,RSRQ,RSSI,SINR,...
                band_num = parts[9]
                duplex = parts[3]
                return {
                    "rat": "4G LTE",
                    "band": f"B{band_num} ({duplex})" if band_num else "",
                    "cell_id": parts[6],
                    "pci": cls._to_int(parts[7]),
                    "earfcn": cls._to_int(parts[8]),
                    "rsrp": cls._to_int(parts[13]),
                    "rsrq": cls._to_int(parts[14]),
                    "rssi_dbm": cls._to_int(parts[15]),
                    "sinr": cls._to_int(parts[16]),
                }
            if rat == "WCDMA" and len(parts) >= 12:
                # +QENG: "servingcell","NOCONN","WCDMA",MCC,MNC,lac,cellid,uarfcn,psc,rac,rscp,ecio,...
                return {
                    "rat": "3G WCDMA",
                    "band": "WCDMA",
                    "cell_id": parts[6],
                    "pci": cls._to_int(parts[8]),
                    "earfcn": cls._to_int(parts[7]),
                    "rsrp": cls._to_int(parts[10]),
                    "rsrq": cls._to_int(parts[11]),
                    "sinr": None,
                }
            if rat == "GSM":
                return {
                    "rat": "2G GSM",
                    "band": "GSM",
                }
            if parts[1].upper() in ("SEARCH", "LIMSRV"):
                return {
                    "rat": parts[1].upper(),
                    "band": "",
                }
        return None

    @staticmethod
    def parse_usbnet(resp: ATResponse) -> str:
        for line in resp.lines:
            m = re.search(r'\+QCFG:\s*"usbnet"\s*,\s*(\d+)', line, re.IGNORECASE)
            if m:
                return QUECTEL_USBNET_TO_NAME.get(int(m.group(1)), f"MODE_{m.group(1)}")
        return "UNKNOWN"
