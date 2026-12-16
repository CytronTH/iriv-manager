"""Async-safe AT command serial transport and USB modem port auto-detection."""

from __future__ import annotations

import asyncio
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

    async def close(self) -> None: ...

    def is_connected(self) -> bool: ...


def scan_serial_ports() -> list[dict[str, str | int | None]]:
    """Enumerate available serial ports, prioritizing known cellular modem VIDs."""
    if list_ports is None:
        return []
    discovered: list[dict[str, str | int | None]] = []
    for p in list_ports.comports():
        vendor = KNOWN_MODEM_VIDS.get(p.vid or 0)
        discovered.append(
            {
                "device": p.device,
                "description": p.description or "",
                "manufacturer": vendor or (p.manufacturer or ""),
                "vid": f"{p.vid:04x}" if p.vid else None,
                "pid": f"{p.pid:04x}" if p.pid else None,
                "interface": p.interface or "",
                "is_known_modem": 1 if vendor else 0,
            }
        )

    # Prioritize known modem ports; on Quectel Linux ttyUSB2/ttyUSB3 are AT ports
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

    def __init__(self, port: str = "auto", baudrate: int = 115200) -> None:
        self._configured_port = port
        self.port_name: str = port
        self.baudrate: int = baudrate
        self._lock = asyncio.Lock()
        self._ser: serial.Serial | None = None  # type: ignore[name-defined]

    def is_connected(self) -> bool:
        return self._ser is not None and bool(self._ser.is_open)

    def _open_sync(self) -> None:
        if serial is None:
            raise RuntimeError("pyserial is not installed")
        if self._ser is not None and self._ser.is_open:
            return

        candidates: list[str]
        if self._configured_port and self._configured_port.lower() != "auto":
            candidates = [self._configured_port]
        else:
            scanned = scan_serial_ports()
            candidates = [str(p["device"]) for p in scanned]
            for fallback in ("/dev/ttyUSB2", "/dev/ttyUSB3", "/dev/ttyACM0"):
                if fallback not in candidates:
                    candidates.append(fallback)

        last_err: Exception | None = None
        for dev in candidates:
            ser = None
            try:
                ser = serial.Serial(
                    port=dev,
                    baudrate=self.baudrate,
                    timeout=0.3,
                    write_timeout=2.0,
                    rtscts=False,
                    dsrdtr=False,
                )
                ser.reset_input_buffer()
                ser.reset_output_buffer()
                # Quick AT probe
                ser.write(b"ATE0\r\n")
                ser.flush()
                ok = self._wait_probe_ok(ser, timeout=1.5)
                if ok:
                    self._ser = ser
                    self.port_name = dev
                    return
                ser.close()
            except Exception as exc:
                last_err = exc
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        pass

        raise RuntimeError(f"Unable to detect responding AT modem port ({last_err or 'no ports responded'})")

    @staticmethod
    def _wait_probe_ok(ser: serial.Serial, timeout: float = 1.5) -> bool:  # type: ignore[name-defined]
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
                # Ignore echoed command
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
            # Drop broken handle so next command reconnects cleanly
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

    async def close(self) -> None:
        async with self._lock:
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
