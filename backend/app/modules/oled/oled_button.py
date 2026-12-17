"""Async GPIO physical user button listener for IRIV PiControl OLED control (libgpiod v1/v2)."""

from __future__ import annotations

import asyncio
import contextlib
import math
import re
import shutil
import subprocess
import time
from typing import Awaitable, Callable, Literal

from app.modules.cellular.gpio_power import detect_gpio_chip

PressType = Literal["short", "long", "shutdown_hold"]
EdgeType = Literal["falling", "rising"]


def parse_gpiomon_edge(line: str) -> EdgeType | None:
    """Parse a stdout event line from libgpiod v1 or v2 gpiomon."""
    low = line.strip().lower()
    if not low:
        return None
    if "falling" in low:
        return "falling"
    if "rising" in low:
        return "rising"
    return None


def _inspect_gpio_consumer(chip: str, pin: int) -> str:
    """Return the kernel consumer name holding a GPIO line (if any) via gpioinfo (libgpiod v2 or v1)."""
    gpioinfo = shutil.which("gpioinfo")
    if not gpioinfo:
        return ""
    line_re = re.compile(rf"^\s*line\s+{pin}:\s+(.+)$")
    for cmd in ([gpioinfo, "-c", chip], [gpioinfo, chip]):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=4)
            if proc.returncode != 0:
                continue
            for ln in proc.stdout.splitlines():
                m = line_re.match(ln)
                if m:
                    return m.group(1).strip()
        except Exception:
            continue
    return ""


class OledButtonListener:
    """Monitors IRIV front-panel GPIO user button via line-buffered gpiomon for short and long presses."""

    def __init__(
        self,
        on_press: Callable[[PressType], Awaitable[None]],
        mock: bool = False,
        on_hold_progress: Callable[[int], Awaitable[None]] | None = None,
        on_hold_cancel: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._on_press = on_press
        self._on_hold_progress = on_hold_progress
        self._on_hold_cancel = on_hold_cancel
        self._mock = mock
        self._task: asyncio.Task[None] | None = None
        self._long_timer: asyncio.Task[None] | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._stop_event = asyncio.Event()

        self.enabled: bool = True
        self.gpio_chip: str = "auto"
        self.active_chip: str = ""
        self.gpio_pin: int = 4
        self.active_low: bool = True
        self.long_press_ms: int = 1500
        self.shutdown_hold_enabled: bool = True
        self.shutdown_hold_ms: int = 5000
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
        shutdown_hold_enabled: bool = True,
        shutdown_hold_ms: int = 5000,
    ) -> None:
        self.enabled = bool(enabled)
        self.gpio_chip = gpio_chip or "auto"
        self.gpio_pin = int(gpio_pin)
        self.active_low = bool(active_low)
        self.long_press_ms = max(400, min(5000, int(long_press_ms)))
        self.shutdown_hold_enabled = bool(shutdown_hold_enabled)
        self.shutdown_hold_ms = max(3000, min(10000, int(shutdown_hold_ms)))

    async def start(self) -> None:
        await self.stop()
        if not self.enabled or self._mock:
            self.running = False
            self.active_chip = "gpiochip0" if self._mock else ""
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
        self._cancel_long_timer()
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

    def _cancel_long_timer(self) -> None:
        if self._long_timer is not None and not self._long_timer.done():
            self._long_timer.cancel()
        self._long_timer = None

    async def trigger_simulated(self, press_type: PressType) -> None:
        self.press_count += 1
        self.last_press_type = press_type
        await self._on_press(press_type)

    async def _fire_press(self, press_type: PressType) -> None:
        self.press_count += 1
        self.last_press_type = press_type
        with contextlib.suppress(Exception):
            await self._on_press(press_type)

    async def _spawn_gpiomon(self, chip: str) -> tuple[asyncio.subprocess.Process | None, str]:
        gpiomon = shutil.which("gpiomon")
        if not gpiomon:
            return None, "gpiomon binary not found"

        stdbuf = shutil.which("stdbuf")
        # Force line-buffered stdout on pipes so glibc does not hold events in a 4KB buffer
        prefix = [stdbuf, "-oL"] if stdbuf else []
        bias = "pull-up" if self.active_low else "pull-down"

        candidates: list[list[str]] = [
            # libgpiod v2 (with unbuffered + debounce + bias)
            [*prefix, gpiomon, "--unbuffered", "-c", chip, "-b", bias, "-p", "30ms", str(self.gpio_pin)],
            # libgpiod v2 fallback without --unbuffered
            [*prefix, gpiomon, "-c", chip, "-b", bias, "-p", "30ms", str(self.gpio_pin)],
            # libgpiod v2 fallback without -p 30ms debounce (chips/kernels without debounce support)
            [*prefix, gpiomon, "--unbuffered", "-c", chip, "-b", bias, str(self.gpio_pin)],
            [*prefix, gpiomon, "-c", chip, "-b", bias, str(self.gpio_pin)],
            # libgpiod v2 bare fallback
            [*prefix, gpiomon, "-c", chip, str(self.gpio_pin)],
            # libgpiod v1 (Debian 11/12 Raspberry Pi OS standard: gpiod 1.6.x)
            [*prefix, gpiomon, "-B", bias, chip, str(self.gpio_pin)],
            # libgpiod v1 bare fallback (older kernels without bias support)
            [*prefix, gpiomon, chip, str(self.gpio_pin)],
        ]

        last_err = ""
        for cmd in candidates:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                # Wait briefly to detect immediate flag mismatch or EBUSY exit
                await asyncio.sleep(0.2)
                if proc.returncode is None:
                    return proc, ""
                err_bytes = b""
                if proc.stderr is not None:
                    with contextlib.suppress(Exception):
                        err_bytes = await asyncio.wait_for(proc.stderr.read(), timeout=0.5)
                err_txt = err_bytes.decode("utf-8", errors="ignore").strip()
                if err_txt:
                    last_err = err_txt
                    # If the line is busy, no other CLI syntax will succeed; stop trying immediately
                    if "busy" in err_txt.lower():
                        info = _inspect_gpio_consumer(chip, self.gpio_pin)
                        if info:
                            last_err = f"{err_txt} ({info})"
                        return None, last_err
            except Exception as exc:
                last_err = str(exc)
                continue

        return None, last_err or f"Unable to start gpiomon on {chip} GPIO {self.gpio_pin}"

    async def _monitor_loop(self) -> None:
        chip = detect_gpio_chip(self.gpio_chip, self.gpio_pin)
        self.active_chip = chip

        while not self._stop_event.is_set():
            proc, err = await self._spawn_gpiomon(chip)
            if proc is None or proc.stdout is None:
                self.running = False
                self.last_error = err
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=8.0)
                except asyncio.TimeoutError:
                    continue
                break

            self._proc = proc
            self.running = True
            self.last_error = ""
            pressed_at: float | None = None
            last_release_ts = 0.0
            long_fired = False
            shutdown_fired = False
            in_shutdown_countdown = False

            async def _hold_monitor(started_at: float) -> None:
                nonlocal long_fired, shutdown_fired, in_shutdown_countdown
                if not self.shutdown_hold_enabled:
                    await asyncio.sleep(self.long_press_ms / 1000.0)
                    if pressed_at == started_at and not long_fired:
                        long_fired = True
                        await self._fire_press("long")
                    return

                effective_shutdown_ms = max(self.long_press_ms + 1500, self.shutdown_hold_ms)
                countdown_start_ms = max(self.long_press_ms + 500, effective_shutdown_ms - 3000)
                await asyncio.sleep(countdown_start_ms / 1000.0)
                if pressed_at != started_at:
                    return

                in_shutdown_countdown = True
                deadline = started_at + (effective_shutdown_ms / 1000.0)
                last_rem: int | None = None
                while pressed_at == started_at and not self._stop_event.is_set():
                    rem_sec = deadline - time.monotonic()
                    if rem_sec <= 0.0:
                        shutdown_fired = True
                        await self._fire_press("shutdown_hold")
                        return
                    rem_int = max(1, int(math.ceil(rem_sec)))
                    if rem_int != last_rem:
                        last_rem = rem_int
                        if self._on_hold_progress is not None:
                            with contextlib.suppress(Exception):
                                await self._on_hold_progress(rem_int)
                    await asyncio.sleep(min(0.2, rem_sec))

            try:
                while not self._stop_event.is_set():
                    line_bytes = await proc.stdout.readline()
                    if not line_bytes:
                        break
                    edge = parse_gpiomon_edge(line_bytes.decode("utf-8", errors="ignore"))
                    if edge is None:
                        continue

                    now = time.monotonic()
                    is_press_edge = (edge == "falling") if self.active_low else (edge == "rising")
                    is_release_edge = (edge == "rising") if self.active_low else (edge == "falling")

                    if is_press_edge:
                        # Ignore contact bounce immediately after release or duplicate press while held
                        if pressed_at is not None or (now - last_release_ts) < 0.05:
                            continue
                        pressed_at = now
                        long_fired = False
                        shutdown_fired = False
                        in_shutdown_countdown = False
                        self._cancel_long_timer()
                        self._long_timer = asyncio.create_task(_hold_monitor(now))
                    elif is_release_edge:
                        if pressed_at is None:
                            continue
                        held_ms = (now - pressed_at) * 1000.0
                        was_countdown = in_shutdown_countdown
                        was_shutdown = shutdown_fired
                        was_long = long_fired
                        pressed_at = None
                        last_release_ts = now
                        long_fired = False
                        shutdown_fired = False
                        in_shutdown_countdown = False
                        self._cancel_long_timer()
                        if was_shutdown or was_long:
                            continue
                        if was_countdown:
                            if self._on_hold_cancel is not None:
                                with contextlib.suppress(Exception):
                                    await self._on_hold_cancel()
                            continue
                        press_type: PressType = "long" if held_ms >= self.long_press_ms else "short"
                        await self._fire_press(press_type)
            except asyncio.CancelledError:
                self._cancel_long_timer()
                raise
            except Exception as exc:
                self.last_error = str(exc)
            finally:
                self._cancel_long_timer()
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
