"""SIMCom 4G/LTE modem driver (SIM7600 / SIM7600G-H fallback support)."""

from __future__ import annotations

import re
from typing import Any

from app.modules.cellular.drivers.base import BaseModemDriver, signal_quality_label
from app.modules.cellular.serial_transport import ATResponse

SIMCOM_CNMP = {
    "AUTO": 2,
    "GSM": 13,
    "WCDMA": 14,
    "LTE": 38,
}


class SimcomDriver(BaseModemDriver):
    """Driver for SIMCom SIM7600 series LTE modems."""

    driver_name: str = "simcom"

    async def get_iccid(self) -> str:
        resp = await self.send_raw("AT+CICCID")
        val = self._extract_digits(resp, min_len=15)
        if val:
            return val
        return await super().get_iccid()

    async def get_signal_metrics(self) -> dict[str, Any]:
        base = await super().get_signal_metrics()
        cpsi = await self.send_raw("AT+CPSI?")
        parsed = self.parse_cpsi(cpsi)
        if parsed:
            base.update(parsed)
            base["quality"] = signal_quality_label(base["rssi_dbm"], base["rsrp"])
        return base

    async def configure_apn_profile(self, profile: dict[str, Any], cid: int = 1) -> list[dict[str, Any]]:
        steps = await super().configure_apn_profile(profile, cid=cid)
        nw_mode = profile.get("network_mode", "AUTO")
        cnmp = SIMCOM_CNMP.get(nw_mode, 2)
        cmd = f"AT+CNMP={cnmp}"
        resp = await self.send_raw(cmd, timeout=6.0)
        steps.append(
            {
                "step": f"Set SIMCom Network Mode ({nw_mode})",
                "command": cmd,
                "ok": resp.ok,
                "detail": "OK" if resp.ok else (resp.error or "Failed"),
            }
        )
        return steps

    @staticmethod
    def parse_cpsi(resp: ATResponse) -> dict[str, Any] | None:
        if not resp.ok:
            return None
        for line in resp.lines:
            if not line.upper().startswith("+CPSI:"):
                continue
            payload = line.split(":", 1)[1].strip()
            parts = [p.strip() for p in payload.split(",")]
            if not parts:
                continue
            sys_mode = parts[0].upper()
            if sys_mode == "NO SERVICE":
                return {"rat": "NO SERVICE", "band": "", "quality": "NO_SIGNAL"}
            if sys_mode == "LTE" and len(parts) >= 13:
                # +CPSI: LTE,Online,520-03,0x1234,123456,125,EUTRAN-BAND3,1850,5,5,-10,-88,-58,18
                band_raw = parts[6]
                m_band = re.search(r"BAND(\d+)", band_raw, re.IGNORECASE)
                band = f"B{m_band.group(1)}" if m_band else band_raw
                try:
                    rsrq = int(parts[10])
                    rsrp = int(parts[11])
                    rssi = int(parts[12])
                    sinr = int(parts[13]) if len(parts) > 13 else None
                except ValueError:
                    rsrq = rsrp = rssi = sinr = None
                return {
                    "rat": "4G LTE",
                    "band": band,
                    "cell_id": parts[4],
                    "pci": int(parts[5]) if parts[5].isdigit() else None,
                    "earfcn": int(parts[7]) if parts[7].isdigit() else None,
                    "rsrq": rsrq,
                    "rsrp": rsrp,
                    "rssi_dbm": rssi,
                    "sinr": sinr,
                }
        return None
