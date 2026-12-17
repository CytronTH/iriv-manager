"""IRIV PiControl GPIO 6 hardware power-cycle controller for the Mini PCIe cellular slot."""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


def detect_gpio_chip(preferred: str = "auto", pin: int = 6) -> str:
    """Resolve the active Raspberry Pi GPIO chip (supports CM4 gpiochip0 and CM5 pinctrl-rp1)."""
    pref = (preferred or "").strip()
    if pref and pref.lower() != "auto" and Path(f"/dev/{pref}").exists():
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


@dataclass
class PowerCycleResult:
    ok: bool
    chip: str
    pin: int
    pulse_seconds: float
    message: str


class GpioPowerController:
    """Controls IRIV PiControl Mini PCIe slot power via GPIO 6 (libgpiod / gpioset)."""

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
        # Support both libgpiod v1 (gpioset gpiochip0 6=0) and v2 (gpioset -t0 -c gpiochip0 6=0)
        cmd_v1 = [gpioset, chip, f"{self.pin}={value}"]
        proc = subprocess.run(cmd_v1, capture_output=True, text=True, timeout=5)
        if proc.returncode != 0:
            # Try libgpiod v2 syntax (-t0 exits immediately after setting line)
            cmd_v2 = [gpioset, "-t0", "-c", chip, f"{self.pin}={value}"]
            proc2 = subprocess.run(cmd_v2, capture_output=True, text=True, timeout=5)
            if proc2.returncode != 0:
                raise RuntimeError(proc.stderr.strip() or proc2.stderr.strip() or "gpioset failed")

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
