"""Cloudflare Tunnel management service (Quick Support Tunnel & Named Tunnel)."""

from __future__ import annotations

import asyncio
import hmac
import re
import secrets
import shutil
import subprocess
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from app.database import Database

TRYCLOUDFLARE_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
TOKEN_REDACT_RE = re.compile(r"(--token\s+)(\S+)")

DEFAULT_REMOTE_CONFIG: dict[str, Any] = {
    "default_duration_minutes": 60,
    "default_enable_support_passcode": True,
    "named_tunnel_token": "",
    "named_hostname_hint": "",
}

_PASSCODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _generate_support_passcode() -> str:
    p1 = "".join(secrets.choice(_PASSCODE_ALPHABET) for _ in range(4))
    p2 = "".join(secrets.choice(_PASSCODE_ALPHABET) for _ in range(4))
    return f"IRIV-{p1}-{p2}"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _find_cloudflared() -> str | None:
    found = shutil.which("cloudflared")
    if found:
        return found
    for candidate in ("/usr/local/bin/cloudflared", "/usr/bin/cloudflared"):
        if Path(candidate).is_file():
            return candidate
    return None


def _detect_cloudflared_version(binary_path: str | None) -> str:
    if not binary_path:
        return ""
    try:
        proc = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return out.splitlines()[0] if out else ""
    except Exception:
        return ""


class CloudflareTunnelService:
    """Manages on-demand Cloudflare Quick Tunnels and optional Named Tunnels."""

    def __init__(
        self,
        db: Database,
        target_port: int = 8080,
        mode: str = "mock",
        on_session_ended: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.db = db
        self.target_port = target_port
        self.mode = mode
        self._on_session_ended = on_session_ended
        self._lock = asyncio.Lock()

        # Binary inspection
        self._binary_path: str | None = _find_cloudflared()
        self._binary_version: str = _detect_cloudflared_version(self._binary_path)

        # Runtime tunnel state
        self._state: str = "stopped"  # stopped | starting | running | error
        self._tunnel_mode: str | None = None  # quick | named
        self._public_url: str = ""
        self._started_at: datetime | None = None
        self._expires_at: datetime | None = None
        self._duration_minutes: int = 60
        self._session_id: str | None = None
        self._support_access_enabled: bool = False
        self._support_passcode: str = ""
        self._error: str = ""
        self._logs: deque[str] = deque(maxlen=120)

        # Subprocess & background tasks
        self._proc: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._expiry_task: asyncio.Task[None] | None = None
        self._url_event: asyncio.Event | None = None
        self._named_ready_event: asyncio.Event | None = None

        # Ensure default config exists
        if self.db.get_setting("remote") is None:
            self.db.set_setting("remote", dict(DEFAULT_REMOTE_CONFIG))

    def set_on_session_ended(self, cb: Callable[[str], Awaitable[None]] | None) -> None:
        self._on_session_ended = cb

    def refresh_binary_info(self) -> None:
        self._binary_path = _find_cloudflared()
        self._binary_version = _detect_cloudflared_version(self._binary_path)

    def get_config(self) -> dict[str, Any]:
        saved = self.db.get_setting("remote", {}) or {}
        cfg = dict(DEFAULT_REMOTE_CONFIG)
        cfg.update(saved)
        return cfg

    def update_config(
        self,
        *,
        default_duration_minutes: int | None = None,
        default_enable_support_passcode: bool | None = None,
        named_tunnel_token: str | None = None,
        named_hostname_hint: str | None = None,
    ) -> dict[str, Any]:
        cfg = self.get_config()
        if default_duration_minutes is not None:
            cfg["default_duration_minutes"] = int(default_duration_minutes)
        if default_enable_support_passcode is not None:
            cfg["default_enable_support_passcode"] = bool(default_enable_support_passcode)
        if named_tunnel_token is not None:
            token = named_tunnel_token.strip()
            if token:
                cfg["named_tunnel_token"] = token
        if named_hostname_hint is not None:
            cfg["named_hostname_hint"] = named_hostname_hint.strip()
        self.db.set_setting("remote", cfg)
        self.db.add_log("INFO", "REMOTE", "Updated Remote Support configuration")
        return cfg

    def clear_named_token(self) -> None:
        cfg = self.get_config()
        cfg["named_tunnel_token"] = ""
        self.db.set_setting("remote", cfg)
        self.db.add_log("INFO", "REMOTE", "Cleared Cloudflare Named Tunnel token")

    @property
    def session_id(self) -> str | None:
        return self._session_id

    @property
    def is_running(self) -> bool:
        return self._state == "running"

    def verify_support_credentials(self, passcode: str) -> str | None:
        """Return active session_id if temporary support login is enabled and passcode matches."""
        if (
            self._state != "running"
            or not self._support_access_enabled
            or not self._support_passcode
            or not self._session_id
        ):
            return None
        if self._expires_at and _utc_now() >= self._expires_at:
            return None
        candidate = passcode.strip().upper()
        if hmac.compare_digest(candidate, self._support_passcode):
            return self._session_id
        return None

    def is_support_session_valid(self, session_id: str | None) -> bool:
        if not session_id or self._state != "running" or not self._support_access_enabled:
            return False
        if not self._session_id or not hmac.compare_digest(session_id, self._session_id):
            return False
        if self._expires_at and _utc_now() >= self._expires_at:
            return False
        return True

    def _append_log(self, line: str) -> None:
        sanitized = TOKEN_REDACT_RE.sub(r"\1[REDACTED]", line.rstrip("\r\n"))
        if sanitized:
            self._logs.append(sanitized)

    def get_status(self, include_passcode: bool = True) -> dict[str, Any]:
        cfg = self.get_config()
        remaining = 0
        if self._state == "running" and self._expires_at is not None:
            remaining = max(0, int((self._expires_at - _utc_now()).total_seconds()))

        installed = True if self.mode == "mock" else bool(self._binary_path)
        version = (
            self._binary_version
            if self._binary_version
            else ("cloudflared 2025.2.0 (mock simulator)" if self.mode == "mock" else "")
        )

        return {
            "state": self._state,
            "mode": self._tunnel_mode,
            "app_mode": self.mode,
            "public_url": self._public_url,
            "started_at": self._started_at.isoformat() if self._started_at else None,
            "expires_at": self._expires_at.isoformat() if self._expires_at else None,
            "remaining_seconds": remaining,
            "duration_minutes": self._duration_minutes,
            "support_access_enabled": self._support_access_enabled,
            "support_username": "support",
            "support_passcode": self._support_passcode if (include_passcode and self._support_access_enabled) else "",
            "cloudflared_installed": installed,
            "cloudflared_path": self._binary_path or ("/usr/local/bin/cloudflared (mock)" if self.mode == "mock" else ""),
            "cloudflared_version": version,
            "has_named_token": bool(cfg.get("named_tunnel_token")),
            "named_hostname_hint": str(cfg.get("named_hostname_hint", "")),
            "default_duration_minutes": int(cfg.get("default_duration_minutes", 60)),
            "default_enable_support_passcode": bool(cfg.get("default_enable_support_passcode", True)),
            "error": self._error,
            "logs": list(self._logs)[-60:],
        }

    async def start(
        self,
        *,
        tunnel_mode: str = "quick",
        duration_minutes: int = 60,
        enable_support_passcode: bool = True,
    ) -> dict[str, Any]:
        async with self._lock:
            if self._state in ("running", "starting"):
                await self._stop_locked(reason="Restarting tunnel")

            self._logs.clear()
            self._error = ""
            self._public_url = ""
            self._tunnel_mode = tunnel_mode
            self._duration_minutes = max(0, int(duration_minutes))
            self._support_access_enabled = bool(enable_support_passcode)
            self._support_passcode = _generate_support_passcode() if self._support_access_enabled else ""
            self._session_id = secrets.token_hex(12)

            cfg = self.get_config()
            if tunnel_mode == "named" and not cfg.get("named_tunnel_token"):
                self._state = "error"
                self._error = "Cloudflare Named Tunnel token is not configured."
                self._session_id = None
                self._support_passcode = ""
                raise RuntimeError(self._error)

            if self.mode == "mock":
                return await self._start_mock_locked(tunnel_mode, cfg)
            return await self._start_hardware_locked(tunnel_mode, cfg)

    async def _start_mock_locked(self, tunnel_mode: str, cfg: dict[str, Any]) -> dict[str, Any]:
        now = _utc_now()
        self._started_at = now
        self._state = "running"

        if tunnel_mode == "quick":
            slug = f"iriv-{secrets.token_hex(3)}-{secrets.token_hex(2)}"
            self._public_url = f"https://{slug}.trycloudflare.com"
            if self._duration_minutes > 0:
                self._expires_at = now + timedelta(minutes=self._duration_minutes)
            else:
                self._expires_at = None
            self._append_log(f"INF Starting Cloudflare Quick Tunnel -> http://127.0.0.1:{self.target_port}")
            self._append_log("INF Requesting new quick Tunnel on trycloudflare.com...")
            self._append_log(f"INF Your quick Tunnel has been created! Visit it at: {self._public_url}")
            self._append_log("INF Registered tunnel connection connIndex=0 location=sin01 protocol=quic")
        else:
            hint = str(cfg.get("named_hostname_hint", "")).strip()
            self._public_url = hint if hint else "https://iriv-named-tunnel.example.com"
            self._expires_at = now + timedelta(minutes=self._duration_minutes) if self._duration_minutes > 0 else None
            self._append_log("INF Starting Cloudflare Named Tunnel (token configured)")
            self._append_log("INF Registered tunnel connection connIndex=0 location=sin01 protocol=quic")

        if self._expires_at is not None:
            self._expiry_task = asyncio.create_task(self._expiry_watcher(self._session_id))

        self.db.add_log(
            "INFO",
            "REMOTE",
            f"Started Cloudflare {tunnel_mode} tunnel ({self._public_url})",
            {"mode": tunnel_mode, "duration_minutes": self._duration_minutes, "support_passcode": self._support_access_enabled},
        )
        return self.get_status(include_passcode=True)

    async def _start_hardware_locked(self, tunnel_mode: str, cfg: dict[str, Any]) -> dict[str, Any]:
        self.refresh_binary_info()
        if not self._binary_path:
            self._state = "error"
            self._error = "cloudflared is not installed on this Raspberry Pi. Re-run deploy/install.sh or install cloudflared."
            self._session_id = None
            self._support_passcode = ""
            raise RuntimeError(self._error)

        self._state = "starting"
        self._url_event = asyncio.Event()
        self._named_ready_event = asyncio.Event()

        if tunnel_mode == "quick":
            cmd = [
                self._binary_path,
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{self.target_port}",
            ]
        else:
            cmd = [
                self._binary_path,
                "tunnel",
                "--no-autoupdate",
                "run",
                "--token",
                str(cfg["named_tunnel_token"]).strip(),
            ]

        try:
            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except Exception as exc:
            self._state = "error"
            self._error = f"Failed to launch cloudflared: {exc}"
            self._session_id = None
            self._support_passcode = ""
            raise RuntimeError(self._error) from exc

        current_sid = self._session_id
        self._reader_task = asyncio.create_task(self._read_process_output(self._proc, current_sid))

        try:
            if tunnel_mode == "quick":
                await asyncio.wait_for(self._url_event.wait(), timeout=25.0)
                if not self._public_url:
                    raise RuntimeError(self._error or "cloudflared exited before returning a tunnel URL.")
            else:
                try:
                    await asyncio.wait_for(self._named_ready_event.wait(), timeout=12.0)
                except asyncio.TimeoutError:
                    # If still alive after 12s, treat as running (token may still be handshaking)
                    if self._proc.returncode is not None:
                        raise RuntimeError(self._error or f"cloudflared exited with code {self._proc.returncode}")
                if self._proc.returncode is not None:
                    raise RuntimeError(self._error or f"cloudflared exited with code {self._proc.returncode}")
                hint = str(cfg.get("named_hostname_hint", "")).strip()
                self._public_url = hint
        except Exception as exc:
            err_msg = str(exc) or "Timed out waiting for Cloudflare Tunnel to connect. Check internet connectivity."
            await self._stop_locked(reason="Startup failed", preserve_error=err_msg)
            raise RuntimeError(err_msg) from exc

        now = _utc_now()
        self._started_at = now
        self._state = "running"
        self._expires_at = now + timedelta(minutes=self._duration_minutes) if self._duration_minutes > 0 else None
        if self._expires_at is not None:
            self._expiry_task = asyncio.create_task(self._expiry_watcher(current_sid))

        self.db.add_log(
            "INFO",
            "REMOTE",
            f"Started Cloudflare {tunnel_mode} tunnel ({self._public_url or 'named'})",
            {"mode": tunnel_mode, "duration_minutes": self._duration_minutes, "support_passcode": self._support_access_enabled},
        )
        return self.get_status(include_passcode=True)

    async def _read_process_output(
        self,
        proc: asyncio.subprocess.Process,
        sid: str | None,
    ) -> None:
        assert proc.stdout is not None
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                self._append_log(line)

                if self._tunnel_mode == "quick" and not self._public_url:
                    match = TRYCLOUDFLARE_RE.search(line)
                    if match:
                        self._public_url = match.group(0)
                        if self._url_event:
                            self._url_event.set()
                elif self._tunnel_mode == "named":
                    if "Registered tunnel connection" in line and self._named_ready_event:
                        self._named_ready_event.set()
        except asyncio.CancelledError:
            return
        except Exception as exc:
            self._append_log(f"ERR log reader error: {exc}")

        rc = await proc.wait()
        if self._url_event and not self._url_event.is_set():
            self._error = f"cloudflared exited unexpectedly (code {rc}). Check internet connection."
            self._url_event.set()
        if self._named_ready_event and not self._named_ready_event.is_set():
            self._error = f"cloudflared named tunnel exited (code {rc}). Verify tunnel token and internet."
            self._named_ready_event.set()

        # If it died unexpectedly while running, clean up state and notify session end
        if self._session_id == sid and self._state == "running":
            ended_sid = self._session_id
            self._state = "error"
            self._error = f"Tunnel process exited unexpectedly (code {rc})"
            self._session_id = None
            self._support_passcode = ""
            self._expires_at = None
            self.db.add_log("WARN", "REMOTE", self._error)
            if ended_sid and self._on_session_ended:
                await self._on_session_ended(ended_sid)

    async def _expiry_watcher(self, sid: str | None) -> None:
        try:
            while True:
                await asyncio.sleep(1.0)
                if self._session_id != sid or self._state != "running":
                    return
                if self._expires_at is not None and _utc_now() >= self._expires_at:
                    await self.stop(reason="Auto-expired after timer limit")
                    return
        except asyncio.CancelledError:
            return

    async def extend(self, extra_minutes: int = 30) -> dict[str, Any]:
        async with self._lock:
            if self._state != "running":
                raise RuntimeError("No active tunnel session to extend.")
            extra = max(5, min(int(extra_minutes), 240))
            base = self._expires_at if (self._expires_at and self._expires_at > _utc_now()) else _utc_now()
            self._expires_at = base + timedelta(minutes=extra)
            self._duration_minutes += extra
            if self._expiry_task is None or self._expiry_task.done():
                self._expiry_task = asyncio.create_task(self._expiry_watcher(self._session_id))
            self._append_log(f"INF Extended remote support session by +{extra} minutes")
            self.db.add_log("INFO", "REMOTE", f"Extended remote support session by +{extra} minutes")
            return self.get_status(include_passcode=True)

    async def stop(self, reason: str = "Stopped by user") -> dict[str, Any]:
        async with self._lock:
            await self._stop_locked(reason=reason)
            return self.get_status(include_passcode=False)

    async def _stop_locked(self, reason: str = "Stopped", preserve_error: str | None = None) -> None:
        ended_sid = self._session_id
        was_active = self._state in ("running", "starting")

        if self._expiry_task and not self._expiry_task.done():
            self._expiry_task.cancel()
        self._expiry_task = None

        proc = self._proc
        self._proc = None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=4.0)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
            except ProcessLookupError:
                pass

        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
        self._reader_task = None

        self._state = "error" if preserve_error else "stopped"
        self._error = preserve_error or ""
        self._tunnel_mode = None
        self._public_url = ""
        self._started_at = None
        self._expires_at = None
        self._session_id = None
        self._support_access_enabled = False
        self._support_passcode = ""

        if was_active:
            self._append_log(f"INF Tunnel stopped ({reason})")
            self.db.add_log("INFO", "REMOTE", f"Cloudflare Tunnel stopped ({reason})")

        if ended_sid and self._on_session_ended:
            try:
                await self._on_session_ended(ended_sid)
            except Exception:
                pass
