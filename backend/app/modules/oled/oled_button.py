"""Async GPIO physical user button listener for IRIV PiControl OLED control (libgpiod v1/v2)."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import time
from typing import Awaitable, Callable, Literal

from app.modules.cellular.gpio_power import detect_gpio_chip

PressType = Literal["short", "long"]


class OledButtonListener:
    """Monitors IRIV front-panel GPIO user button via gpiomon for short and long presses."""

    def __init__(
        self,
        on_press: Callable[[PressType], Awaitable[None]],
        mock: bool = False,
    ) -> None:
        self._on_press = on_press
        self._mock = mock
        self._task: asyncio.Task[None] | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._stop_event = asyncio.Event()

        self.enabled: bool = True
        self.gpio_chip: str = "auto"
        self.gpio_pin: int = 4
        self.active_low: bool = True
        self.long_press_ms: int = 1500
        self.running: bool = False
        self.last_error: str = ""
        self.press_count: int = 0
        self.last_press_type: str | None = None

    def configure(
        self,
        enabled: bool,
        gpio_chip: str,
        gpio_pin: int,
        active_low: bool,
        long_press_ms: int,
    ) -> None:
        self.enabled = bool(enabled)
        self.gpio_chip = gpio_chip or "auto"
        self.gpio_pin = int(gpio_pin)
        self.active_low = bool(active_low)
        self.long_press_ms = max(400, min(5000, int(long_press_ms)))

    async def start(self) -> None:
        await self.stop()
        if not self.enabled or self._mock:
            self.running = False
            self.last_error = ""
            return
        if not shutil.which("gpiomon"):
            self.running = False
            self.last_error = "gpiomon (gpiod) not installed"
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._monitor_loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._proc is not None and self._proc.returncode is None:
            with contextlib.suppress(Exception):
                self._proc.terminate()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._proc.wait(), timeout=2.0)
            if self._proc.returncode is None:
                with contextlib.suppress(Exception):
                    self._proc.kill()
        self._proc = None
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self.running = False

    async def trigger_simulated(self, press_type: PressType) -> None:
        self.press_count += 1
        self.last_press_type = press_type
        await self._on_press(press_type)

    async def _spawn_gpiomon(self, chip: str) -> asyncio.subprocess.Process | None:
        gpiomon = shutil.which("gpiomon")
        if not gpiomon:
            return None

        # Try libgpiod v2 syntax first (Debian 12 Bookworm / Raspberry Pi OS newer), fallback to v1
        candidates: list[list[str]] = []
        bias = "pull-up" if self.active_low else "pull-down"
        # libgpiod v2
        candidates.append([gpiomon, "-c", chip, "-b", bias, "-p", "50ms", str(self.gpio_pin)])
        # libgpiod v1
        v1_bias = "pull-up" if self.active_low else "pull-down"
        candidates.append([gpiomon, "-B", v1_bias, chip, str(self.gpio_pin)])
        # Bare fallback without bias flag
        candidates.append([gpiomon, chip, str(self.gpio_pin)])

        for cmd in candidates:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                # Give brief moment to detect immediate flag incompatibility exit
                await asyncio.sleep(0.15)
                if proc.returncode is None:
                    return proc
            except Exception:
                continue
        return None

    async def _monitor_loop(self) -> None:
        chip = detect_gpio_chip(self.gpio_chip, self.gpio_pin)
        while not self._stop_event.is_set():
            proc = await self._spawn_gpiomon(chip)
            if proc is None or proc.stdout is None:
                self.running = False
                self.last_error = f"Unable to start gpiomon on {chip} GPIO {self.gpio_pin}"
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=10.0)
                except asyncio.TimeoutError:
                    continue
                break

            self._proc = proc
            self.running = True
            self.last_error = ""
            pressed_at: float | None = None
            last_event_ts = 0.0

            try:
                while not self._stop_event.is_set():
                    line_bytes = await proc.stdout.readline()
                    if not line_bytes:
                        break
                    line = line_bytes.decode("utf-8", errors="ignore").strip().lower()
                    now = time.monotonic()
                    if now - last_event_ts < 0.04:
                        continue
                    last_event_ts = now

                    is_falling = "falling" in line
                    is_rising = "rising" in line
                    is_press_edge = is_falling if self.active_low else is_rising
                    is_release_edge = is_rising if self.active_low else is_falling

                    if is_press_edge:
                        pressed_at = now
                    elif is_release_edge and pressed_at is not None:
                        held_ms = (now - pressed_at) * 1000.0
                        pressed_at = None
                        press_type: PressType = "long" if held_ms >= self.long_press_ms else "short"
                        self.press_count += 1
                        self.last_press_type = press_type
                        with contextlib.suppress(Exception):
                            await self._on_press(press_type)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)
            finally:
                self.running = False
                if proc.returncode is None:
                    with contextlib.suppress(Exception):
                        proc.terminate()
                self._proc = None

            if not self._stop_event.is_set():
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    pass
