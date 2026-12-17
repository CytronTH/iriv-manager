"""IRIV GPIO 6 hardware power-cycle controller for the Mini PCIe cellular slot."""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

_CLI_SYNTAX_ERR_RE = re.compile(r"(invalid option|unrecognized option|unknown option|usage:|must specify)", re.IGNORECASE)


def detect_gpio_chip(preferred: str = "auto", pin: int = 6) -> str:
    """Resolve the active Raspberry Pi GPIO chip (supports CM4 gpiochip0 and CM5 pinctrl-rp1)."""
    pref = (preferred or "").strip()
    # Respect explicit non-default chip overrides (e.g. "gpiochip4"), but allow "auto", "",
    # and legacy "gpiochip0" to resolve pinctrl-rp1 cleanly on CM5 so gpiochip0 never shadows RP1.
    if pref and pref.lower() not in ("auto", "gpiochip0") and Path(f"/dev/{pref}").exists():
        return pref

    gpiodetect = shutil.which("gpiodetect")
    if gpiodetect:
        try:
            proc = subprocess.run([gpiodetect], capture_output=True, text=True, timeout=5)
            if proc.returncode == 0:
                chips: list[tuple[str, str]] = []
                for line in proc.stdout.splitlines():
                    m = re.match(r"^(gpiochip\d+)\s+\[([^\]]+)\]", line.strip())
                    if m:
                        chips.append((m.group(1), m.group(2).lower()))
                # Priority: Pi 5/CM5 RP1 -> Pi 4/CM4 BCM2711 -> Pi 3/Zero BCM2835
                for hint in ("pinctrl-rp1", "pinctrl-bcm2711", "pinctrl-bcm2835"):
                    for chip_name, label in chips:
                        if hint in label and Path(f"/dev/{chip_name}").exists():
                            return chip_name
        except Exception:
            pass

    gpioinfo = shutil.which("gpioinfo")
    if gpioinfo:
        try:
            proc = subprocess.run([gpioinfo], capture_output=True, text=True, timeout=5)
            if proc.returncode == 0:
                current_chip = ""
                pin_re = re.compile(rf'line\s+{pin}:\s+"GPIO{pin}"', re.IGNORECASE)
                for line in proc.stdout.splitlines():
                    m_chip = re.match(r"^(gpiochip\d+)\s+-", line.strip())
                    if m_chip:
                        current_chip = m_chip.group(1)
                    elif current_chip and pin_re.search(line):
                        if Path(f"/dev/{current_chip}").exists():
                            return current_chip
        except Exception:
            pass

    return pref if pref and pref.lower() != "auto" else "gpiochip0"


def _detect_gpioset_version(gpioset_bin: str) -> str | None:
    """Detect whether gpioset is libgpiod 'v2' or 'v1' via --version."""
    try:
        proc = subprocess.run([gpioset_bin, "--version"], capture_output=True, text=True, timeout=3)
        if proc.returncode == 0:
            txt = f"{proc.stdout}\n{proc.stderr}"
            if re.search(r"\bv?2\.\d+", txt):
                return "v2"
            if re.search(r"\bv?1\.\d+", txt):
                return "v1"
    except Exception:
        pass
    return None


@dataclass
class PowerCycleResult:
    ok: bool
    chip: str
    pin: int
    pulse_seconds: float
    message: str


class GpioPowerController:
    """Controls IRIV Mini PCIe slot power via GPIO 6 (libgpiod / gpioset v1 & v2)."""

    def __init__(
        self,
        chip: str = "auto",
        pin: int = 6,
        pulse_seconds: float = 3.0,
        mock: bool = False,
    ) -> None:
        self.chip = chip
        self.pin = pin
        self.pulse_seconds = pulse_seconds
        self.mock = mock
        self._gpioset_mode: str | None = None

    def reconfigure(self, chip: str, pin: int, pulse_seconds: float) -> None:
        self.chip = chip
        self.pin = pin
        self.pulse_seconds = pulse_seconds

    def resolve_chip(self) -> str:
        if self.mock:
            return self.chip if self.chip and self.chip.lower() != "auto" else "gpiochip0"
        return detect_gpio_chip(self.chip, self.pin)

    def _set_gpio_sync(self, chip: str, value: int) -> None:
        gpioset = shutil.which("gpioset")
        if not gpioset:
            raise RuntimeError("gpioset (libgpiod) is not installed on this host")

        if self._gpioset_mode is None:
            self._gpioset_mode = _detect_gpioset_version(gpioset)

        cmd_v1 = [gpioset, chip, f"{self.pin}={value}"]
        cmd_v2 = [gpioset, "-t0", "-c", chip, f"{self.pin}={value}"]

        if self._gpioset_mode == "v2":
            proc2 = subprocess.run(cmd_v2, capture_output=True, text=True, timeout=5)
            if proc2.returncode == 0:
                return
            raise RuntimeError(proc2.stderr.strip() or proc2.stdout.strip() or "gpioset failed")

        if self._gpioset_mode == "v1":
            proc1 = subprocess.run(cmd_v1, capture_output=True, text=True, timeout=5)
            if proc1.returncode == 0:
                return
            raise RuntimeError(proc1.stderr.strip() or proc1.stdout.strip() or "gpioset failed")

        # Unknown version fallback: try v2 first so real v2 errors (e.g. Device or resource busy)
        # are never masked by libgpiod v1 syntax errors.
        proc2 = subprocess.run(cmd_v2, capture_output=True, text=True, timeout=5)
        if proc2.returncode == 0:
            self._gpioset_mode = "v2"
            return

        proc1 = subprocess.run(cmd_v1, capture_output=True, text=True, timeout=5)
        if proc1.returncode == 0:
            self._gpioset_mode = "v1"
            return

        err2 = proc2.stderr.strip()
        err1 = proc1.stderr.strip()
        if err2 and not _CLI_SYNTAX_ERR_RE.search(err2):
            raise RuntimeError(err2)
        if err1 and not _CLI_SYNTAX_ERR_RE.search(err1):
            raise RuntimeError(err1)
        raise RuntimeError(err2 or err1 or "gpioset failed")

    async def power_cycle(self) -> PowerCycleResult:
        effective_chip = self.resolve_chip()
        if self.mock:
            await asyncio.sleep(min(0.4, self.pulse_seconds))
            return PowerCycleResult(
                ok=True,
                chip=effective_chip,
                pin=self.pin,
                pulse_seconds=self.pulse_seconds,
                message=f"[MOCK] Power-cycled IRIV Mini PCIe via {effective_chip} GPIO {self.pin} ({self.pulse_seconds:.1f}s)",
            )

        try:
            await asyncio.to_thread(self._set_gpio_sync, effective_chip, 0)
            await asyncio.sleep(self.pulse_seconds)
            await asyncio.to_thread(self._set_gpio_sync, effective_chip, 1)
            return PowerCycleResult(
                ok=True,
                chip=effective_chip,
                pin=self.pin,
                pulse_seconds=self.pulse_seconds,
                message=f"Power-cycled IRIV Mini PCIe via {effective_chip} GPIO {self.pin} ({self.pulse_seconds:.1f}s)",
            )
        except Exception as exc:
            return PowerCycleResult(
                ok=False,
                chip=effective_chip,
                pin=self.pin,
                pulse_seconds=self.pulse_seconds,
                message=f"GPIO power-cycle failed: {exc}",
            )
