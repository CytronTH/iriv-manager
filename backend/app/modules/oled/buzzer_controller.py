"""Active piezo buzzer controller for Cytron IRIV Series (GPIO 19, Active-HIGH, libgpiod v1/v2)."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import subprocess
from typing import Any

from app.modules.cellular.gpio_power import _CLI_SYNTAX_ERR_RE, _detect_gpioset_version, detect_gpio_chip
from app.modules.oled.oled_button import _inspect_gpio_consumer

# Sequence of (on_ms, off_ms) pulses per named pattern
BUZZER_PATTERNS: dict[str, list[tuple[int, int]]] = {
    "none": [],
    "click": [(60, 0)],
    "long_click": [(160, 0)],
    "single": [(150, 0)],
    "double": [(100, 80), (100, 0)],
    "triple": [(100, 80), (100, 80), (100, 0)],
    "warning": [(220, 140), (220, 0)],
    "alarm": [(300, 150), (300, 150), (300, 0)],
    "sos": [
        (90, 70), (90, 70), (90, 150),
        (260, 80), (260, 80), (260, 150),
        (90, 70), (90, 70), (90, 0),
    ],
}


class BuzzerController:
    """Drives the onboard IRIV active buzzer on GPIO 19 (or simulates it in Mock Mode)."""

    def __init__(self, mock: bool = False) -> None:
        self._mock = mock
        self._play_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._gpioset_mode: str | None = None  # "v1" | "v2" cached after first success

        self.enabled: bool = True
        self.gpio_chip: str = "auto"
        self.active_chip: str = "gpiochip0" if mock else ""
        self.gpio_pin: int = 19
        self.active_high: bool = True
        self.beep_on_button: bool = True
        self.button_short_ms: int = 60
        self.button_long_ms: int = 160
        self.mute: bool = False

        self.is_sounding: bool = False
        self.beep_count: int = 0
        self.last_pattern: str = ""
        self.last_error: str = ""

    def configure(self, cfg: dict[str, Any]) -> None:
        self.enabled = bool(cfg.get("enabled", True))
        self.gpio_chip = str(cfg.get("gpio_chip", "auto") or "auto")
        self.gpio_pin = int(cfg.get("gpio_pin", 19))
        self.active_high = bool(cfg.get("active_high", True))
        self.beep_on_button = bool(cfg.get("beep_on_button", True))
        self.button_short_ms = max(15, min(1000, int(cfg.get("button_short_ms", 60))))
        self.button_long_ms = max(30, min(2000, int(cfg.get("button_long_ms", 160))))
        self.mute = bool(cfg.get("mute", False))
        self.active_chip = "gpiochip0" if self._mock else detect_gpio_chip(self.gpio_chip, self.gpio_pin)

    def _pin_level(self, on: bool) -> int:
        if self.active_high:
            return 1 if on else 0
        return 0 if on else 1

    def _set_gpio_sync(self, on: bool) -> None:
        if self._mock:
            return
        gpioset = shutil.which("gpioset")
        if not gpioset:
            raise RuntimeError("gpioset (gpiod) is not installed")

        chip = self.active_chip or detect_gpio_chip(self.gpio_chip, self.gpio_pin)
        self.active_chip = chip
        val = self._pin_level(on)

        def _try_v1() -> subprocess.CompletedProcess[str]:
            return subprocess.run([gpioset, chip, f"{self.gpio_pin}={val}"], capture_output=True, text=True, timeout=4)

        def _try_v2() -> subprocess.CompletedProcess[str]:
            return subprocess.run([gpioset, "-t0", "-c", chip, f"{self.gpio_pin}={val}"], capture_output=True, text=True, timeout=4)

        def _raise_with_consumer(err_txt: str) -> None:
            err = err_txt.strip() or "gpioset failed"
            if "busy" in err.lower():
                info = _inspect_gpio_consumer(chip, self.gpio_pin)
                if info:
                    err = f"{err} ({info})"
            raise RuntimeError(err)

        if self._gpioset_mode is None:
            self._gpioset_mode = _detect_gpioset_version(gpioset)

        if self._gpioset_mode == "v2":
            p2 = _try_v2()
            if p2.returncode == 0:
                return
            _raise_with_consumer(p2.stderr or p2.stdout)

        if self._gpioset_mode == "v1":
            p1 = _try_v1()
            if p1.returncode == 0:
                return
            _raise_with_consumer(p1.stderr or p1.stdout)

        # Unknown version fallback: try v2 then v1, surfacing real runtime errors (e.g. EBUSY) over syntax errors
        p2 = _try_v2()
        if p2.returncode == 0:
            self._gpioset_mode = "v2"
            return

        p1 = _try_v1()
        if p1.returncode == 0:
            self._gpioset_mode = "v1"
            return

        err2 = p2.stderr.strip()
        err1 = p1.stderr.strip()
        if err2 and not _CLI_SYNTAX_ERR_RE.search(err2):
            _raise_with_consumer(err2)
        if err1 and not _CLI_SYNTAX_ERR_RE.search(err1):
            _raise_with_consumer(err1)
        _raise_with_consumer(err2 or err1)

    async def _set_gpio(self, on: bool) -> None:
        try:
            await asyncio.to_thread(self._set_gpio_sync, on)
            if on:
                self.last_error = ""
        except Exception as exc:
            self.last_error = str(exc)
            raise

    async def silence(self) -> None:
        """Immediately stop any active buzzer pattern and guarantee GPIO is driven OFF."""
        self._stop_event.set()
        if self._play_task is not None and not self._play_task.done():
            self._play_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._play_task
        self._play_task = None
        self.is_sounding = False
        with contextlib.suppress(Exception):
            await self._set_gpio(False)

    async def play_button_feedback(self, press_type: str = "short") -> None:
        if not self.enabled or self.mute or not self.beep_on_button:
            return
        dur = self.button_long_ms if press_type == "long" else self.button_short_ms
        await self.play_custom(duration_ms=dur, repeat=1, gap_ms=50, label=f"button_{press_type}")

    async def play_pattern(self, pattern: str) -> dict[str, Any]:
        pat = (pattern or "none").strip().lower()
        if pat == "none":
            return {"ok": True, "message": "Buzzer pattern is none"}
        if not self.enabled:
            return {"ok": False, "message": "Buzzer is disabled in settings"}
        if self.mute:
            return {"ok": True, "message": "Buzzer is muted"}

        if pat == "continuous_pulse":
            return await self._start_playback([(350, 350)], label=pat, loop_continuous=True)

        seq = BUZZER_PATTERNS.get(pat)
        if seq is None:
            return {"ok": False, "message": f"Unknown buzzer pattern: {pat}"}
        return await self._start_playback(seq, label=pat, loop_continuous=False)

    async def play_custom(
        self,
        duration_ms: int = 120,
        repeat: int = 1,
        gap_ms: int = 100,
        label: str = "custom",
    ) -> dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "message": "Buzzer is disabled in settings"}
        if self.mute:
            return {"ok": True, "message": "Buzzer is muted"}
        dur = max(15, min(3000, int(duration_ms)))
        rep = max(1, min(10, int(repeat)))
        gap = max(20, min(2000, int(gap_ms)))
        seq = [(dur, gap if i < rep - 1 else 0) for i in range(rep)]
        return await self._start_playback(seq, label=label, loop_continuous=False)

    async def _start_playback(
        self,
        pulses: list[tuple[int, int]],
        label: str,
        loop_continuous: bool = False,
    ) -> dict[str, Any]:
        await self.silence()
        if not pulses:
            return {"ok": True, "message": "No pulses to play"}

        self._stop_event.clear()
        self.last_pattern = label
        self.beep_count += 1

        if self._mock:
            # In mock mode, run a lightweight async task without blocking tests
            self._play_task = asyncio.create_task(self._run_sequence(pulses, loop_continuous=loop_continuous, fast_mock=True))
            return {"ok": True, "message": f"[MOCK] Played buzzer pattern '{label}'"}

        self._play_task = asyncio.create_task(self._run_sequence(pulses, loop_continuous=loop_continuous, fast_mock=False))
        return {"ok": True, "message": f"Playing buzzer pattern '{label}'"}

    async def _run_sequence(
        self,
        pulses: list[tuple[int, int]],
        loop_continuous: bool = False,
        fast_mock: bool = False,
    ) -> None:
        self.is_sounding = True
        max_cycles = 400 if loop_continuous else 1  # Safety ceiling (~4.5 min max for continuous_pulse)
        try:
            for _ in range(max_cycles):
                if self._stop_event.is_set():
                    break
                for on_ms, off_ms in pulses:
                    if self._stop_event.is_set():
                        break
                    await self._set_gpio(True)
                    sleep_on = min(0.03, on_ms / 1000.0) if fast_mock else (on_ms / 1000.0)
                    try:
                        await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_on)
                        break
                    except asyncio.TimeoutError:
                        pass
                    await self._set_gpio(False)
                    if off_ms > 0 and not self._stop_event.is_set():
                        sleep_off = min(0.02, off_ms / 1000.0) if fast_mock else (off_ms / 1000.0)
                        try:
                            await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_off)
                            break
                        except asyncio.TimeoutError:
                            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.last_error = str(exc)
        finally:
            self.is_sounding = False
            with contextlib.suppress(Exception):
                await self._set_gpio(False)

    def get_status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "mute": self.mute,
            "gpio_chip": self.active_chip or self.gpio_chip,
            "gpio_pin": self.gpio_pin,
            "active_high": self.active_high,
            "beep_on_button": self.beep_on_button,
            "is_sounding": self.is_sounding,
            "beep_count": self.beep_count,
            "last_pattern": self.last_pattern,
            "last_error": self.last_error,
        }
