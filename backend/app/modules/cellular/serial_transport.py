"""Async-safe AT command serial transport and USB modem port auto-detection."""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from typing import Protocol

try:
    import serial
    import serial.tools.list_ports as list_ports
except ImportError:  # pragma: no cover
    serial = None  # type: ignore[assignment]
    list_ports = None  # type: ignore[assignment]

KNOWN_MODEM_VIDS: dict[int, str] = {
    0x2C7C: "Quectel",
    0x1E0E: "SIMCom",
    0x12D1: "Huawei",
    0x1199: "Sierra Wireless",
    0x05C6: "Qualcomm",
    0x2DEE: "MeiG",
    0x19D2: "ZTE",
}

# USB-to-serial bridges (e.g. IRIV PiControl onboard RS485 Dual_Serial) that must NOT be auto-probed as modems
NON_MODEM_VIDS: set[int] = {
    0x1A86,  # QinHeng (CH340/CH341/USB Dual_Serial on IRIV PiControl)
    0x0403,  # FTDI
    0x10C4,  # Silicon Labs CP210x
    0x067B,  # Prolific PL2303
}

TERMINATORS = ("OK", "ERROR")
ERROR_PREFIXES = ("+CME ERROR:", "+CMS ERROR:", "NO CARRIER", "NO DIALTONE", "BUSY")


@dataclass
class ATResponse:
    command: str
    lines: list[str]
    raw: str
    ok: bool
    error: str | None = None
    duration_ms: int = 0


class ATTransport(Protocol):
    """Protocol implemented by both real serial and mock AT transports."""

    port_name: str
    baudrate: int

    async def send_at(self, command: str, timeout: float = 5.0) -> ATResponse: ...

    async def send_sms_at(self, phone: str, body: str, timeout: float = 15.0) -> ATResponse: ...

    async def close(self) -> None: ...

    def is_connected(self) -> bool: ...


def scan_serial_ports() -> list[dict[str, str | int | None]]:
    """Enumerate available serial ports, prioritizing known cellular modem VIDs."""
    if list_ports is None:
        return []
    discovered: list[dict[str, str | int | None]] = []
    for p in list_ports.comports():
        vid_int = p.vid or 0
        vendor = KNOWN_MODEM_VIDS.get(vid_int)
        is_known = 1 if vendor else 0
        dev_str = str(p.device or "")
        if is_known:
            port_kind = "cellular_modem"
        elif dev_str.startswith("/dev/ttyACM") or "ttyACM" in dev_str:
            port_kind = "onboard_serial"
        else:
            port_kind = "usb_serial"
        discovered.append(
            {
                "device": p.device,
                "description": p.description or "",
                "manufacturer": vendor or (p.manufacturer or ""),
                "vid": f"{p.vid:04x}" if p.vid else None,
                "pid": f"{p.pid:04x}" if p.pid else None,
                "interface": p.interface or "",
                "is_known_modem": is_known,
                "is_non_modem_bridge": 1 if vid_int in NON_MODEM_VIDS else 0,
                "port_kind": port_kind,
            }
        )

    def _sort_key(item: dict[str, str | int | None]) -> tuple[int, int, str]:
        dev = str(item["device"])
        known_rank = 0 if item["is_known_modem"] else 1
        # Prefer ttyUSB2 / ttyUSB3 for Quectel AT interface
        at_port_rank = 0 if dev.endswith(("ttyUSB2", "ttyUSB3")) else 1
        return (known_rank, at_port_rank, dev)

    discovered.sort(key=_sort_key)
    return discovered


class SerialATTransport:
    """Exclusive async-locked pyserial transport for sending AT commands safely."""

    def __init__(self, port: str = "auto", baudrate: int = 115200, probe_cooldown_s: float = 5.0) -> None:
        self._configured_port = port
        self.port_name: str = port
        self.baudrate: int = baudrate
        self._probe_cooldown_s = probe_cooldown_s
        self._last_probe_fail_at: float = 0.0
        self._last_probe_error: str = ""
        self._lock = asyncio.Lock()
        self._ser: serial.Serial | None = None  # type: ignore[name-defined]

    def is_connected(self) -> bool:
        return self._ser is not None and bool(self._ser.is_open)

    def _select_auto_candidates(self) -> list[str]:
        scanned = scan_serial_ports()
        candidates: list[str] = []

        # 1. Known cellular modem VIDs first (Quectel, SIMCom, Huawei, Sierra, Qualcomm)
        for p in scanned:
            if p.get("is_known_modem"):
                candidates.append(str(p["device"]))

        # 2. Fallback to scanned /dev/ttyUSB* ports that are NOT known USB-to-serial bridges
        #    (never blindly probe /dev/ttyUSB2 or /dev/ttyUSB3, which may be FTDI/CH340/CP210x RS485!)
        if not candidates:
            for p in scanned:
                dev = str(p["device"])
                if not p.get("is_non_modem_bridge") and "ttyUSB" in dev:
                    candidates.append(dev)

        return candidates

    def _open_sync(self) -> None:
        if serial is None:
            raise RuntimeError("pyserial is not installed")
        if self._ser is not None and self._ser.is_open:
            return

        # Fast-fail within probe cooldown so UI/status polls never hang when no modem is attached
        if self._last_probe_fail_at > 0 and (time.monotonic() - self._last_probe_fail_at) < self._probe_cooldown_s:
            raise RuntimeError(self._last_probe_error or "No cellular modem detected")

        if self._configured_port and self._configured_port.lower() != "auto":
            if not os.path.exists(self._configured_port) and self._configured_port.startswith("/dev/"):
                self._last_probe_fail_at = time.monotonic()
                self._last_probe_error = f"Configured serial port {self._configured_port} does not exist"
                raise RuntimeError(self._last_probe_error)
            candidates = [self._configured_port]
        else:
            candidates = self._select_auto_candidates()

        if not candidates:
            self._last_probe_fail_at = time.monotonic()
            self._last_probe_error = "No cellular modem USB serial port detected (/dev/ttyUSB*)"
            raise RuntimeError(self._last_probe_error)

        last_err: Exception | None = None
        for dev in candidates:
            ser = None
            try:
                ser = serial.Serial(
                    port=dev,
                    baudrate=self.baudrate,
                    timeout=0.2,
                    write_timeout=1.0,
                    rtscts=False,
                    dsrdtr=False,
                )
                ser.reset_input_buffer()
                ser.reset_output_buffer()
                ser.write(b"ATE0\r\n")
                ser.flush()
                if self._wait_probe_ok(ser, timeout=0.6):
                    self._ser = ser
                    self.port_name = dev
                    self._last_probe_fail_at = 0.0
                    self._last_probe_error = ""
                    return
                ser.close()
            except Exception as exc:
                last_err = exc
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        pass

        self._last_probe_fail_at = time.monotonic()
        self._last_probe_error = f"Unable to detect responding AT modem port ({last_err or 'no ports responded'})"
        raise RuntimeError(self._last_probe_error)

    @staticmethod
    def _wait_probe_ok(ser: serial.Serial, timeout: float = 0.6) -> bool:  # type: ignore[name-defined]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw = ser.readline()
            if not raw:
                continue
            line = raw.decode("utf-8", errors="ignore").strip()
            if line == "OK":
                return True
        return False

    def _send_sync(self, command: str, timeout: float) -> ATResponse:
        cmd = command.strip()
        if not cmd:
            return ATResponse(command="", lines=[], raw="", ok=False, error="Empty AT command")

        start = time.monotonic()
        try:
            self._open_sync()
        except Exception as exc:
            return ATResponse(
                command=cmd,
                lines=[],
                raw="",
                ok=False,
                error=str(exc),
                duration_ms=int((time.monotonic() - start) * 1000),
            )

        assert self._ser is not None
        try:
            self._ser.reset_input_buffer()
            self._ser.write((cmd + "\r\n").encode("ascii", errors="ignore"))
            self._ser.flush()

            lines: list[str] = []
            raw_chunks: list[str] = []
            ok = False
            error_msg: str | None = None
            deadline = time.monotonic() + timeout

            while time.monotonic() < deadline:
                raw_line = self._ser.readline()
                if not raw_line:
                    continue
                decoded = raw_line.decode("utf-8", errors="replace").strip()
                if not decoded:
                    continue
                raw_chunks.append(decoded)
                if decoded.upper() == cmd.upper():
                    continue
                if decoded == "OK":
                    ok = True
                    break
                if decoded == "ERROR" or any(decoded.startswith(p) for p in ERROR_PREFIXES):
                    ok = False
                    error_msg = decoded
                    break
                lines.append(decoded)
            else:
                error_msg = f"AT command timeout after {timeout:.1f}s"

            return ATResponse(
                command=cmd,
                lines=lines,
                raw="\n".join(raw_chunks),
                ok=ok,
                error=error_msg,
                duration_ms=int((time.monotonic() - start) * 1000),
            )
        except Exception as exc:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
            return ATResponse(
                command=cmd,
                lines=[],
                raw="",
                ok=False,
                error=str(exc),
                duration_ms=int((time.monotonic() - start) * 1000),
            )

    async def send_at(self, command: str, timeout: float = 5.0) -> ATResponse:
        async with self._lock:
            return await asyncio.to_thread(self._send_sync, command, timeout)

    @staticmethod
    def _encode_ucs2_hex(text: str) -> str:
        return text.encode("utf-16-be").hex().upper()

    def _send_sms_sync(self, phone: str, body: str, timeout: float) -> ATResponse:
        start = time.monotonic()
        clean_phone = "".join(ch for ch in phone.strip() if ch.isdigit() or ch == "+")
        if not clean_phone:
            return ATResponse(command="AT+CMGS", lines=[], raw="", ok=False, error="Invalid phone number")
        try:
            self._open_sync()
        except Exception as exc:
            return ATResponse(command="AT+CMGS", lines=[], raw="", ok=False, error=str(exc))

        assert self._ser is not None
        is_ascii = all(ord(ch) < 128 for ch in body)
        try:
            # Put modem in SMS text mode
            r_fmt = self._send_sync("AT+CMGF=1", timeout=3.0)
            if not r_fmt.ok:
                return r_fmt

            if is_ascii:
                self._send_sync('AT+CSCS="GSM"', timeout=3.0)
                self._send_sync("AT+CSMP=17,167,0,0", timeout=3.0)
                dest = clean_phone
                payload_bytes = body[:160].encode("ascii", errors="replace")
            else:
                self._send_sync('AT+CSCS="UCS2"', timeout=3.0)
                self._send_sync("AT+CSMP=17,167,0,8", timeout=3.0)
                dest = self._encode_ucs2_hex(clean_phone)
                payload_bytes = self._encode_ucs2_hex(body[:70]).encode("ascii")

            self._ser.reset_input_buffer()
            cmd = f'AT+CMGS="{dest}"'
            self._ser.write((cmd + "\r").encode("ascii"))
            self._ser.flush()

            # Wait up to 4s for '>' prompt
            prompt_deadline = time.monotonic() + 4.0
            prompt_buf = b""
            got_prompt = False
            while time.monotonic() < prompt_deadline:
                chunk = self._ser.read(32)
                if chunk:
                    prompt_buf += chunk
                    if b">" in prompt_buf:
                        got_prompt = True
                        break
                    if b"ERROR" in prompt_buf:
                        break

            if not got_prompt:
                self._ser.write(b"\x1b")  # ESC to abort SMS prompt safely
                self._ser.flush()
                return ATResponse(
                    command=cmd,
                    lines=[],
                    raw=prompt_buf.decode("utf-8", errors="replace"),
                    ok=False,
                    error="Modem did not return SMS '>' prompt",
                    duration_ms=int((time.monotonic() - start) * 1000),
                )

            self._ser.write(payload_bytes + b"\x1a")
            self._ser.flush()

            lines: list[str] = []
            raw_chunks: list[str] = []
            ok = False
            error_msg: str | None = None
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                raw_line = self._ser.readline()
                if not raw_line:
                    continue
                decoded = raw_line.decode("utf-8", errors="replace").strip()
                if not decoded:
                    continue
                raw_chunks.append(decoded)
                if decoded == "OK":
                    ok = True
                    break
                if decoded == "ERROR" or any(decoded.startswith(p) for p in ERROR_PREFIXES):
                    ok = False
                    error_msg = decoded
                    break
                lines.append(decoded)
            else:
                error_msg = f"SMS send timeout after {timeout:.1f}s"

            # Restore GSM charset so subsequent AT commands stay clean
            if not is_ascii:
                self._send_sync('AT+CSCS="GSM"', timeout=2.0)

            return ATResponse(
                command=cmd,
                lines=lines,
                raw="\n".join(raw_chunks),
                ok=ok,
                error=error_msg,
                duration_ms=int((time.monotonic() - start) * 1000),
            )
        except Exception as exc:
            return ATResponse(
                command="AT+CMGS",
                lines=[],
                raw="",
                ok=False,
                error=str(exc),
                duration_ms=int((time.monotonic() - start) * 1000),
            )

    async def send_sms_at(self, phone: str, body: str, timeout: float = 15.0) -> ATResponse:
        async with self._lock:
            return await asyncio.to_thread(self._send_sms_sync, phone, body, timeout)

    async def close(self) -> None:
        async with self._lock:
            self._last_probe_fail_at = 0.0
            self._last_probe_error = ""
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None

    async def reconfigure(self, port: str, baudrate: int) -> None:
        await self.close()
        self._configured_port = port
        self.port_name = port
        self.baudrate = baudrate
