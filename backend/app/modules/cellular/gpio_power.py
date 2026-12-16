"""IRIV PiControl GPIO 6 hardware power-cycle controller for the Mini PCIe cellular slot."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from dataclasses import dataclass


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
        chip: str = "gpiochip0",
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

    def _set_gpio_sync(self, value: int) -> None:
        gpioset = shutil.which("gpioset")
        if not gpioset:
            raise RuntimeError("gpioset (libgpiod) is not installed on this host")
        # Support both libgpiod v1 (gpioset gpiochip0 6=0) and v2 (gpioset -c gpiochip0 6=0)
        cmd_v1 = [gpioset, self.chip, f"{self.pin}={value}"]
        proc = subprocess.run(cmd_v1, capture_output=True, text=True, timeout=5)
        if proc.returncode != 0:
            # Try libgpiod v2 syntax (-t0 exits immediately after setting line)
            cmd_v2 = [gpioset, "-t0", "-c", self.chip, f"{self.pin}={value}"]
            proc2 = subprocess.run(cmd_v2, capture_output=True, text=True, timeout=5)
            if proc2.returncode != 0:
                raise RuntimeError(proc.stderr.strip() or proc2.stderr.strip() or "gpioset failed")

    async def power_cycle(self) -> PowerCycleResult:
        if self.mock:
            await asyncio.sleep(min(0.4, self.pulse_seconds))
            return PowerCycleResult(
                ok=True,
                chip=self.chip,
                pin=self.pin,
                pulse_seconds=self.pulse_seconds,
                message=f"[MOCK] Power-cycled IRIV Mini PCIe via {self.chip} GPIO {self.pin} ({self.pulse_seconds:.1f}s)",
            )

        try:
            await asyncio.to_thread(self._set_gpio_sync, 0)
            await asyncio.sleep(self.pulse_seconds)
            await asyncio.to_thread(self._set_gpio_sync, 1)
            return PowerCycleResult(
                ok=True,
                chip=self.chip,
                pin=self.pin,
                pulse_seconds=self.pulse_seconds,
                message=f"Power-cycled IRIV Mini PCIe via {self.chip} GPIO {self.pin} ({self.pulse_seconds:.1f}s)",
            )
        except Exception as exc:
            return PowerCycleResult(
                ok=False,
                chip=self.chip,
                pin=self.pin,
                pulse_seconds=self.pulse_seconds,
                message=f"GPIO power-cycle failed: {exc}",
            )
