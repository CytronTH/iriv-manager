"""Interactive Web Terminal manager (Linux PTY on Raspberry Pi + simulated shell in mock mode)."""

from __future__ import annotations

import asyncio
import os
import secrets
import signal
import struct
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from app.database import Database

IS_UNIX = sys.platform != "win32"
if IS_UNIX:
    import fcntl
    import pty
    import termios


@dataclass
class ActiveTerminalSession:
    session_id: str
    username: str
    role: str
    support_session_id: str | None
    websocket: WebSocket
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class _MockShellSession:
    """Interactive simulated Raspberry Pi / IRIV PiControl shell for Windows & Mock Mode."""

    PROMPT = "\x1b[1;32mroot@iriv-picontrol\x1b[0m:\x1b[1;34m~\x1b[0m# "

    def __init__(self) -> None:
        self._buffer = ""
        self._cwd = "/root"
        self._closed = False

    def banner(self) -> str:
        return (
            "\x1b[1;36mIRIV Manager Web Terminal (Simulator Mode)\x1b[0m\r\n"
            "Simulated Raspberry Pi OS shell for Cytron IRIV PiControl (CM4).\r\n"
            "Type \x1b[1;33mhelp\x1b[0m for available diagnostic commands, or \x1b[1;33mexit\x1b[0m to close.\r\n\r\n"
            + self.PROMPT
        )

    def feed(self, data: str) -> tuple[str, bool]:
        """Process incoming keystrokes and return (output_text, should_exit)."""
        out: list[str] = []
        for ch in data:
            if ch == "\x03":  # Ctrl+C
                self._buffer = ""
                out.append("^C\r\n" + self.PROMPT)
            elif ch == "\x0c":  # Ctrl+L
                out.append("\x1b[2J\x1b[H" + self.PROMPT + self._buffer)
            elif ch in ("\r", "\n"):
                cmd = self._buffer.strip()
                self._buffer = ""
                out.append("\r\n")
                resp, should_exit = self._exec_command(cmd)
                if resp:
                    out.append(resp)
                if should_exit:
                    self._closed = True
                    return "".join(out), True
                out.append(self.PROMPT)
            elif ch in ("\x7f", "\b"):  # Backspace
                if self._buffer:
                    self._buffer = self._buffer[:-1]
                    out.append("\b \b")
            elif ch >= " " or ch == "\t":
                self._buffer += ch
                out.append(ch)
        return "".join(out), False

    def _exec_command(self, cmd: str) -> tuple[str, bool]:
        if not cmd:
            return "", False
        if cmd in ("exit", "logout"):
            return "logout\r\n", True
        if cmd == "clear":
            return "\x1b[2J\x1b[H", False
        if cmd == "help":
            return (
                "Simulated IRIV PiControl commands:\r\n"
                "  uname -a | hostname | whoami | uptime | free -h | df -h\r\n"
                "  ip a | ip r | lsusb | nmcli dev status\r\n"
                "  systemctl status iriv-manager | journalctl -u iriv-manager -n 10\r\n"
                "  cat /etc/os-release | cat /boot/firmware/config.txt | ls | pwd | clear | exit\r\n"
            ), False
        if cmd == "whoami":
            return "root\r\n", False
        if cmd == "hostname":
            return "iriv-picontrol\r\n", False
        if cmd == "pwd":
            return f"{self._cwd}\r\n", False
        if cmd.startswith("uname"):
            return "Linux iriv-picontrol 6.6.51+rpt-rpi-v8 #1 SMP PREEMPT aarch64 GNU/Linux\r\n", False
        if cmd == "uptime":
            return " 08:48:12 up 3 days, 14:22,  1 user,  load average: 0.24, 0.19, 0.15\r\n", False
        if cmd.startswith("lsusb"):
            return (
                "Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub\r\n"
                "Bus 001 Device 003: ID 2c7c:0125 Quectel Wireless Solutions Co., Ltd. EC25 LTE modem\r\n"
                "Bus 001 Device 002: ID 2109:3431 VIA Labs, Inc. Hub\r\n"
                "Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub\r\n"
            ), False
        if cmd in ("ip a", "ip addr", "ip address"):
            return (
                "1: lo: <LOOPBACK,UP> mtu 65536 inet 127.0.0.1/8\r\n"
                "2: eth0: <BROADCAST,MULTICAST,UP> mtu 1500 inet 192.168.1.50/24 brd 192.168.1.255\r\n"
                "3: usb0: <BROADCAST,MULTICAST,UP> mtu 1500 inet 10.128.44.102/24 brd 10.128.44.255\r\n"
            ), False
        if cmd in ("ip r", "ip route"):
            return (
                "default via 192.168.1.1 dev eth0 proto dhcp metric 100\r\n"
                "default via 10.128.44.1 dev usb0 proto dhcp metric 400\r\n"
                "10.128.44.0/24 dev usb0 proto kernel scope link src 10.128.44.102 metric 400\r\n"
                "192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.50 metric 100\r\n"
            ), False
        if cmd.startswith("nmcli"):
            return (
                "DEVICE  TYPE      STATE      CONNECTION\r\n"
                "eth0    ethernet  connected  Wired connection 1\r\n"
                "usb0    ethernet  connected  iriv-cellular\r\n"
                "lo      loopback  unmanaged  --\r\n"
            ), False
        if cmd.startswith("free"):
            return (
                "               total        used        free      shared  buff/cache   available\r\n"
                "Mem:           3.7Gi       612Mi       2.1Gi        24Mi       1.0Gi       2.9Gi\r\n"
                "Swap:          100Mi          0B       100Mi\r\n"
            ), False
        if cmd.startswith("df"):
            return (
                "Filesystem      Size  Used Avail Use% Mounted on\r\n"
                "/dev/mmcblk0p2   29G  6.2G   21G  23% /\r\n"
                "/dev/mmcblk0p1  510M   64M  446M  13% /boot/firmware\r\n"
            ), False
        if cmd.startswith("systemctl status iriv-manager"):
            return (
                "\x1b[1;32m●\x1b[0m iriv-manager.service - IRIV Manager Web Service (Cytron IRIV PiControl)\r\n"
                "     Loaded: loaded (/etc/systemd/system/iriv-manager.service; enabled)\r\n"
                "     Active: \x1b[1;32mactive (running)\x1b[0m since Thu 2026-12-17 08:00:00 +07\r\n"
                "   Main PID: 742 (uvicorn)\r\n"
            ), False
        if cmd.startswith("journalctl"):
            return (
                "Dec 17 08:40:01 iriv-picontrol uvicorn[742]: INFO: IRIV Manager started (mode=mock)\r\n"
                "Dec 17 08:41:10 iriv-picontrol uvicorn[742]: INFO: Watchdog check OK (8.8.8.8 rtt=24.2ms)\r\n"
                "Dec 17 08:45:02 iriv-picontrol uvicorn[742]: INFO: Cellular EC25-E connected on LTE B3\r\n"
            ), False
        if cmd == "cat /etc/os-release":
            return (
                'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\r\n'
                'NAME="Debian GNU/Linux"\r\n'
                'VERSION_ID="12"\r\n'
            ), False
        if "config.txt" in cmd:
            return (
                "[all]\r\n"
                "# Enable IRIV PiControl Mini PCIe 4G LTE power on boot\r\n"
                "gpio=6=op,dh\r\n"
            ), False
        if cmd.startswith("ls"):
            return "iriv-manager  logs  scripts\r\n", False
        if cmd.startswith("echo "):
            return cmd[5:] + "\r\n", False
        return f"bash: {cmd.split()[0]}: command not found (simulator mode — type 'help')\r\n", False


class WebTerminalManager:
    """Manages authenticated interactive WebSocket terminal sessions."""

    MAX_SESSIONS = 4

    def __init__(self, db: Database, mode: str = "mock") -> None:
        self.db = db
        self.mode = mode
        self._sessions: dict[str, ActiveTerminalSession] = {}

    @property
    def active_count(self) -> int:
        return len(self._sessions)

    async def revoke_support_sessions(self, support_session_id: str | None = None) -> None:
        """Close all open Web Terminal WebSockets belonging to a revoked support session."""
        to_close: list[ActiveTerminalSession] = []
        for sess in list(self._sessions.values()):
            if sess.role == "support" and (
                support_session_id is None or sess.support_session_id == support_session_id
            ):
                to_close.append(sess)

        for sess in to_close:
            try:
                await sess.websocket.send_json(
                    {"type": "exit", "reason": "Remote support session ended"}
                )
            except Exception:
                pass
            try:
                await sess.websocket.close(code=4401, reason="Support session revoked")
            except Exception:
                pass
            self._sessions.pop(sess.session_id, None)

    async def close_all(self) -> None:
        for sess in list(self._sessions.values()):
            try:
                await sess.websocket.close(code=1001, reason="Server shutting down")
            except Exception:
                pass
        self._sessions.clear()

    async def handle_websocket(
        self,
        websocket: WebSocket,
        *,
        username: str,
        role: str,
        support_session_id: str | None = None,
    ) -> None:
        if len(self._sessions) >= self.MAX_SESSIONS:
            await websocket.close(code=4429, reason="Maximum concurrent terminal sessions reached")
            return

        await websocket.accept()
        term_id = secrets.token_hex(6)
        sess = ActiveTerminalSession(
            session_id=term_id,
            username=username,
            role=role,
            support_session_id=support_session_id,
            websocket=websocket,
        )
        self._sessions[term_id] = sess
        self.db.add_log(
            "INFO",
            "TERMINAL",
            f"Web terminal session {term_id} opened by {username} ({role})",
        )

        try:
            if self.mode == "hardware" and IS_UNIX:
                await self._run_unix_pty(websocket)
            else:
                await self._run_mock_shell(websocket)
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            try:
                await websocket.send_json({"type": "error", "message": str(exc)})
            except Exception:
                pass
        finally:
            self._sessions.pop(term_id, None)
            self.db.add_log(
                "INFO",
                "TERMINAL",
                f"Web terminal session {term_id} closed ({username})",
            )

    async def _run_mock_shell(self, websocket: WebSocket) -> None:
        shell = _MockShellSession()
        await websocket.send_json({"type": "status", "mode": "mock", "shell": "simulator"})
        await websocket.send_json({"type": "output", "data": shell.banner()})

        while True:
            msg = await websocket.receive_json()
            msg_type = msg.get("type")
            if msg_type == "input":
                data = str(msg.get("data", ""))
                out, should_exit = shell.feed(data)
                if out:
                    await websocket.send_json({"type": "output", "data": out})
                if should_exit:
                    await websocket.send_json({"type": "exit", "reason": "Shell exited"})
                    await websocket.close(code=1000)
                    return
            elif msg_type == "ping":
                await websocket.send_json({"type": "pong"})
            elif msg_type == "resize":
                # No-op for simulated shell
                pass

    async def _run_unix_pty(self, websocket: WebSocket) -> None:
        shell_bin = "/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh"
        master_fd, slave_fd = pty.openpty()

        def _set_winsize(fd: int, cols: int, rows: int) -> None:
            cols = max(20, min(int(cols), 400))
            rows = max(5, min(int(rows), 200))
            try:
                winsize = struct.pack("HHHH", rows, cols, 0, 0)
                fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)
            except OSError:
                pass

        _set_winsize(slave_fd, 100, 30)

        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        env["COLORTERM"] = "truecolor"
        env.setdefault("LANG", "C.UTF-8")
        home_dir = env.get("HOME", "/root")
        if not os.path.isdir(home_dir):
            home_dir = "/"

        def _preexec() -> None:
            os.setsid()
            try:
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
            except OSError:
                pass

        proc = await asyncio.create_subprocess_exec(
            shell_bin,
            "-l",
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            cwd=home_dir,
            env=env,
            preexec_fn=_preexec,
        )
        os.close(slave_fd)
        os.set_blocking(master_fd, False)

        loop = asyncio.get_running_loop()
        out_queue: asyncio.Queue[bytes | None] = asyncio.Queue()

        def _on_pty_readable() -> None:
            try:
                chunk = os.read(master_fd, 4096)
                if chunk:
                    out_queue.put_nowait(chunk)
                else:
                    out_queue.put_nowait(None)
            except BlockingIOError:
                return
            except OSError:
                out_queue.put_nowait(None)

        loop.add_reader(master_fd, _on_pty_readable)

        await websocket.send_json({"type": "status", "mode": "hardware", "shell": shell_bin})

        async def _pty_to_ws() -> None:
            while True:
                chunk = await out_queue.get()
                if chunk is None:
                    await websocket.send_json({"type": "exit", "reason": "Shell exited"})
                    break
                text = chunk.decode("utf-8", errors="replace")
                await websocket.send_json({"type": "output", "data": text})

        async def _ws_to_pty() -> None:
            while True:
                msg = await websocket.receive_json()
                msg_type = msg.get("type")
                if msg_type == "input":
                    raw = str(msg.get("data", "")).encode("utf-8", errors="ignore")
                    if raw:
                        os.write(master_fd, raw)
                elif msg_type == "resize":
                    _set_winsize(master_fd, int(msg.get("cols", 100)), int(msg.get("rows", 30)))
                elif msg_type == "ping":
                    await websocket.send_json({"type": "pong"})

        t_out = asyncio.create_task(_pty_to_ws())
        t_in = asyncio.create_task(_ws_to_pty())

        try:
            done, pending = await asyncio.wait(
                {t_out, t_in},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            for task in done:
                exc = task.exception()
                if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                    raise exc
        finally:
            try:
                loop.remove_reader(master_fd)
            except Exception:
                pass
            try:
                os.close(master_fd)
            except OSError:
                pass
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGHUP)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    try:
                        proc.kill()
                        await proc.wait()
                    except ProcessLookupError:
                        pass
