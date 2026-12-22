"""High-level OLED Display Service orchestrating I2C driver, renderer, carousel, burn-in, button, and Node-RED takeover."""

from __future__ import annotations

import asyncio
import contextlib
import copy
import secrets
import shutil
import subprocess
import time
from typing import Any, Callable

from PIL import Image

from app.database import DEFAULT_OLED_CONFIG, Database
from app.modules.cellular.board_network_service import BoardNetworkService
from app.modules.cellular.modem_service import ModemService
from app.modules.cellular.network_manager import NetworkManagerAdapter
from app.modules.cellular.watchdog_service import WatchdogService
from app.modules.oled.alarm_service import AlarmManager
from app.modules.oled.buzzer_controller import BuzzerController
from app.modules.oled.nodered_oled import NodeRedOledManager
from app.modules.oled.oled_button import OledButtonListener, PressType
from app.modules.oled.oled_driver import (
    BaseOledDriver,
    I2cOledDriver,
    MockOledDriver,
    parse_i2c_address,
    scan_i2c_buses,
)
from app.modules.oled.oled_renderer import (
    OledRenderer,
    apply_pixel_shift,
    convert_image_to_1bit_png,
    image_to_data_url,
    image_to_png_bytes,
)
from app.modules.remote.terminal_service import WebTerminalManager
from app.modules.remote.tunnel_service import CloudflareTunnelService
from app.modules.system.system_service import SystemService

_PIXEL_SHIFT_OFFSETS = [(0, 0), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1)]


def _deep_merge(default: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
    result = copy.deepcopy(default)
    if not isinstance(saved, dict):
        return result
    for k, v in saved.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


class OledService:
    """Manages Cytron IRIV OLED display rendering, hardware I2C push, power/burn-in, GPIO button, and Push API."""

    def __init__(
        self,
        db: Database,
        system: SystemService,
        network: NetworkManagerAdapter,
        board_network: BoardNetworkService,
        modem: ModemService,
        watchdog: WatchdogService,
        tunnel: CloudflareTunnelService,
        terminal: WebTerminalManager,
        web_port: int = 8080,
        mode: str = "mock",
        nodered_search_globs: list[str] | None = None,
        mock_nodered_active_provider: Callable[[], bool] | None = None,
        quota_percent_provider: Callable[[], float | None] | None = None,
    ) -> None:
        self.db = db
        self.system = system
        self.network = network
        self.board_network = board_network
        self.modem = modem
        self.watchdog = watchdog
        self.tunnel = tunnel
        self.terminal = terminal
        self.web_port = web_port
        self.mode = mode
        self._mock = mode == "mock"
        self._quota_percent_provider = quota_percent_provider

        self.renderer = OledRenderer()
        self.nodered = NodeRedOledManager(
            db=db,
            mode=mode,
            nodered_search_globs=nodered_search_globs,
            mock_nodered_active_provider=mock_nodered_active_provider,
        )
        self.button = OledButtonListener(
            on_press=self.handle_button_press,
            mock=self._mock,
            on_hold_progress=self.handle_shutdown_countdown,
            on_hold_cancel=self.handle_shutdown_cancelled,
        )
        self.buzzer = BuzzerController(mock=self._mock)
        self.alarms = AlarmManager(db=db, buzzer=self.buzzer, on_oled_wake=self._on_alarm_oled_wake)

        self._io_lock = asyncio.Lock()
        self._loop_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

        self._driver: BaseOledDriver = self._build_driver(self.get_config()["hardware"])
        self._screen_state: str = "ACTIVE"  # "ACTIVE" | "DIMMED" | "SLEEPING" | "OFF" | "RELEASED"
        self._current_page: str = "system"
        self._page_index: int = 0
        self._last_page_switch: float = time.monotonic()
        self._last_activity: float = time.monotonic()
        self._splash_until: float = 0.0
        self._test_pattern_until: float = 0.0
        self._active_override: dict[str, Any] | None = None
        self._last_rendered_image: Image.Image = Image.new("1", (128, 64), 0)
        self._last_render_at: float = 0.0
        self._shift_idx: int = 0
        self._last_shift_at: float = time.monotonic()
        self._last_alarm_eval_at: float = 0.0

        # Short telemetry cache for cellular status so AT serial isn't polled every 1s
        self._cached_cell_status: dict[str, Any] | None = None
        self._cached_cell_at: float = 0.0
        # Short cache for live NetworkManager Wi-Fi AP SSID/PSK (10s TTL)
        self._cached_live_ap: dict[str, Any] | None = None
        self._cached_live_ap_at: float = 0.0

    # ── Config Persistence ────────────────────────────────────────────────
    def get_config(self) -> dict[str, Any]:
        saved = self.db.get_setting("oled", {})
        cfg = _deep_merge(DEFAULT_OLED_CONFIG, saved)
        dirty = False
        # Auto-migrate existing saved OLED configs to include the dedicated wifi_ap page before qr_code
        pages = cfg.get("display", {}).get("pages")
        if isinstance(pages, list) and not any(isinstance(p, dict) and p.get("id") == "wifi_ap" for p in pages):
            qr_idx = next((i for i, p in enumerate(pages) if isinstance(p, dict) and p.get("id") == "qr_code"), len(pages))
            pages.insert(qr_idx, {"id": "wifi_ap", "enabled": True})
            dirty = True
        if not cfg["push_api"].get("api_key"):
            cfg["push_api"]["api_key"] = f"iriv_oled_{secrets.token_urlsafe(24)}"
            dirty = True
        if dirty:
            self.db.set_setting("oled", cfg)
        return cfg

    def save_config(self, cfg: dict[str, Any]) -> None:
        self.db.set_setting("oled", cfg)

    def _build_driver(self, hw: dict[str, Any]) -> BaseOledDriver:
        bus = int(hw.get("i2c_bus", 1))
        addr = parse_i2c_address(hw.get("i2c_address", "0x3c"))
        drv = str(hw.get("driver", "ssd1306")).lower()
        width = int(hw.get("width", 128))
        height = int(hw.get("height", 64))
        rotation = int(hw.get("rotation", 0))
        if self._mock:
            return MockOledDriver(bus=bus, address=addr, driver=drv, width=width, height=height, rotation=rotation)
        return I2cOledDriver(bus=bus, address=addr, driver=drv, width=width, height=height, rotation=rotation)

    def _enabled_pages(self, cfg: dict[str, Any]) -> list[str]:
        board_cfg = self.board_network.get_config()
        wifi_avail = self._is_wifi_available(board_cfg)
        wifi_cfg = board_cfg.get("wifi") or {}
        live_ap_active = bool((self._cached_live_ap or {}).get("active"))
        ap_is_active = wifi_avail and (live_ap_active or str(wifi_cfg.get("mode") or "").lower() == "ap")

        pages: list[str] = []
        for p in cfg["display"].get("pages", []):
            if not p.get("enabled"):
                continue
            pid = p["id"]
            # Auto-skip Wi-Fi AP slide in carousel when board has no Wi-Fi or AP mode is off
            if pid == "wifi_ap" and not ap_is_active:
                continue
            pages.append(pid)
        return pages if pages else ["system"]

    def _is_released_to_nodered(self, cfg: dict[str, Any]) -> bool:
        return bool(cfg.get("nodered_takeover", {}).get("released_to_nodered", False))

    # ── Lifecycle ─────────────────────────────────────────────────────────
    async def start(self, start_loop: bool = True) -> None:
        cfg = self.get_config()
        nr_cfg = cfg.get("nodered_takeover", {})

        # Auto-Takeover from Node-RED on startup unless user explicitly released control back to Node-RED
        if nr_cfg.get("auto_takeover", True) and not nr_cfg.get("released_to_nodered", False):
            nr_status = await asyncio.to_thread(self.nodered.inspect)
            if nr_status.get("active_conflict"):
                await asyncio.to_thread(self.nodered.takeover_sync, True)
                cfg = self.get_config()

        self._apply_button_config(cfg)
        self.buzzer.configure(cfg.get("buzzer", {}))

        if self._is_released_to_nodered(cfg) or not cfg.get("enabled", True):
            self._screen_state = "RELEASED" if self._is_released_to_nodered(cfg) else "OFF"
            self._last_rendered_image = Image.new("1", (self._driver.width, self._driver.height), 0)
        else:
            await self._init_driver_async(cfg)
            await self.button.start()
            now = time.monotonic()
            self._last_activity = now
            self._last_page_switch = now
            if cfg["display"].get("splash_enabled", True) and start_loop:
                self._splash_until = now + float(cfg["display"].get("splash_seconds", 4))
            else:
                self._splash_until = 0.0
            await self.render_once()

        if start_loop:
            self._stop_event.clear()
            if self._loop_task is None or self._loop_task.done():
                self._loop_task = asyncio.create_task(self._render_loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._loop_task is not None:
            self._loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop_task
            self._loop_task = None
        await self.button.stop()
        await self.buzzer.silence()
        async with self._io_lock:
            await asyncio.to_thread(self._driver.close)

    def _apply_button_config(self, cfg: dict[str, Any]) -> None:
        b = cfg.get("button", {})
        self.button.configure(
            enabled=bool(b.get("enabled", True)),
            gpio_chip=str(b.get("gpio_chip", "auto")),
            gpio_pin=int(b.get("gpio_pin", 4)),
            active_low=bool(b.get("active_low", True)),
            long_press_ms=int(b.get("long_press_ms", 1500)),
            shutdown_hold_enabled=bool(b.get("shutdown_hold_enabled", True)),
            shutdown_hold_ms=int(b.get("shutdown_hold_ms", 5000)),
        )

    async def _init_driver_async(self, cfg: dict[str, Any]) -> None:
        async with self._io_lock:
            hw = cfg["hardware"]
            disp = cfg["display"]
            power = bool(cfg.get("power_on", True))

            def _init_sync() -> None:
                self._driver.close()
                self._driver = self._build_driver(hw)
                self._driver.power_on = power
                self._driver.contrast = int(disp.get("contrast", 200))
                self._driver.inverted = bool(disp.get("invert", False))
                with contextlib.suppress(Exception):
                    self._driver.initialize()

            await asyncio.to_thread(_init_sync)

    # ── Telemetry Gathering ───────────────────────────────────────────────
    def _is_wifi_available(self, board_cfg: dict[str, Any] | None = None) -> bool:
        bcfg = board_cfg if board_cfg is not None else self.board_network.get_config()
        w_if = str((bcfg.get("wifi") or {}).get("interface") or "wlan0")
        return bool(self.board_network.has_wifi_hardware(w_if))

    def _build_webui_ip_map(
        self,
        interfaces: list[dict[str, Any]],
        board_cfg: dict[str, Any],
        cell_ip: str = "",
        wifi_available: bool | None = None,
    ) -> dict[str, str]:
        by_name = {str(i.get("name")): i for i in interfaces}
        wifi_cfg = board_cfg.get("wifi") or {}
        ifaces_cfg = board_cfg.get("interfaces") or {}
        wifi_avail = self._is_wifi_available(board_cfg) if wifi_available is None else bool(wifi_available)

        # wlan0: live IP, or AP DHCP gateway_ip ONLY when wlan0 hardware actually exists
        wlan_ip = ""
        if wifi_avail:
            wlan_ip = str((by_name.get("wlan0") or {}).get("ipv4") or "")
            if not wlan_ip and wifi_cfg.get("mode") == "ap" and ("wlan0" in by_name or self._mock):
                wlan_ip = str((wifi_cfg.get("ap_dhcp") or {}).get("gateway_ip") or "")

        def _eth_ip(name: str) -> str:
            live = str((by_name.get(name) or {}).get("ipv4") or "")
            if live:
                return live
            ic = ifaces_cfg.get(name) or {}
            if ic.get("mode") == "router":
                return str((ic.get("dhcp") or {}).get("gateway_ip") or "")
            if ic.get("mode") == "static":
                return str(ic.get("static_ip") or "")
            return ""

        cell_iface = str((self.db.get_setting("network", {}) or {}).get("cellular_interface") or "usb0")
        resolved_cell_ip = str(cell_ip or (by_name.get(cell_iface) or {}).get("ipv4") or "")
        if not resolved_cell_ip:
            for cand in ("usb0", "wwan0", "eth2"):
                if (by_name.get(cand) or {}).get("role") == "cellular" and (by_name.get(cand) or {}).get("ipv4"):
                    resolved_cell_ip = str(by_name[cand]["ipv4"])
                    break

        return {
            "wlan0": wlan_ip,
            "eth0": _eth_ip("eth0"),
            "eth1": _eth_ip("eth1"),
            "cellular": resolved_cell_ip,
        }

    def _resolve_webui_qr_info(
        self,
        webui_interface: str,
        webui_ips: dict[str, str],
        wifi_available: bool | None = None,
    ) -> dict[str, Any]:
        sel = webui_interface or "auto"
        wifi_avail = self._is_wifi_available() if wifi_available is None else bool(wifi_available)
        chosen_iface = sel
        chosen_ip = ""
        if sel == "auto" or (sel == "wlan0" and not wifi_avail):
            order = ("wlan0", "eth0", "eth1", "cellular") if wifi_avail else ("eth0", "eth1", "cellular")
            for cand in order:
                if webui_ips.get(cand):
                    chosen_iface = cand
                    chosen_ip = webui_ips[cand]
                    break
        else:
            chosen_ip = webui_ips.get(sel, "")

        url = f"http://{chosen_ip}:{self.web_port}" if chosen_ip else ""
        return {
            "selected_interface": sel,
            "resolved_interface": chosen_iface if chosen_ip else "",
            "resolved_ip": chosen_ip,
            "resolved_url": url,
            "port": self.web_port,
            "ips": webui_ips,
        }

    @staticmethod
    def _read_live_nm_wifi_ap_sync(iface: str = "wlan0") -> dict[str, Any] | None:
        """Read currently broadcasting Wi-Fi AP SSID and PSK from NetworkManager (handles stock Hotspot too)."""
        nmcli = shutil.which("nmcli")
        if not nmcli:
            return None
        try:
            proc = subprocess.run(
                [nmcli, "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if proc.returncode != 0:
                return None
            conn_name = ""
            for line in proc.stdout.splitlines():
                parts = line.rsplit(":", 2)
                if len(parts) == 3 and parts[1].strip() == "802-11-wireless" and parts[2].strip() == iface:
                    conn_name = parts[0].strip()
                    break
            if not conn_name:
                return {"active": False, "ssid": "", "password": "", "connection": ""}

            det = subprocess.run(
                [
                    nmcli,
                    "-s",
                    "-g",
                    "802-11-wireless.mode,802-11-wireless.ssid,802-11-wireless-security.psk",
                    "connection",
                    "show",
                    conn_name,
                ],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if det.returncode != 0:
                return None
            lines = det.stdout.splitlines()
            mode = lines[0].strip().lower() if len(lines) > 0 else ""
            ssid = lines[1].strip() if len(lines) > 1 else ""
            psk = lines[2].strip() if len(lines) > 2 else ""
            return {
                "active": mode == "ap" and bool(ssid),
                "ssid": ssid,
                "password": psk,
                "connection": conn_name,
            }
        except Exception:
            return None

    async def _get_live_wifi_ap(
        self,
        board_cfg: dict[str, Any],
        wifi_available: bool,
        wlan_ip: str,
    ) -> dict[str, Any]:
        wifi_cfg = board_cfg.get("wifi") or {}
        if not wifi_available:
            return {"active": False, "ssid": "", "password": "", "ip": "", "source": "none"}

        fallback_active = str(wifi_cfg.get("mode") or "").lower() == "ap"
        fallback = {
            "active": fallback_active,
            "ssid": str(wifi_cfg.get("ap_ssid") or "iriv"),
            "password": str(wifi_cfg.get("ap_password") or ""),
            "ip": wlan_ip or str((wifi_cfg.get("ap_dhcp") or {}).get("gateway_ip") or "10.42.0.1"),
            "source": "config",
        }
        if self._mock:
            return fallback

        now = time.monotonic()
        if self._cached_live_ap is None or (now - self._cached_live_ap_at) >= 10.0:
            w_if = str(wifi_cfg.get("interface") or "wlan0")
            live = await asyncio.to_thread(self._read_live_nm_wifi_ap_sync, w_if)
            self._cached_live_ap = live
            self._cached_live_ap_at = now

        live = self._cached_live_ap
        if live and live.get("active"):
            return {
                "active": True,
                "ssid": str(live.get("ssid") or fallback["ssid"]),
                "password": str(live.get("password") or ""),
                "ip": wlan_ip or fallback["ip"],
                "source": "live_nm",
                "connection": str(live.get("connection") or ""),
            }
        return fallback

    async def _collect_telemetry(self, page_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
        now = time.monotonic()
        sys_info = self.system.get_system_info()
        net_cfg = self.db.get_setting("network", {})
        board_cfg = self.board_network.get_config()
        interfaces = await self.network.get_interfaces(net_cfg)
        routes = await self.network.get_routes(net_cfg)

        active_wan = ""
        for r in routes:
            if r.get("dst") == "default" and r.get("dev"):
                active_wan = str(r["dev"])
                break

        cell_status: dict[str, Any] = self._cached_cell_status or {}
        if page_id in ("cellular", "network", "qr_code") and (now - self._cached_cell_at >= 3.0 or not cell_status):
            try:
                cell_status = await self.modem.get_full_status()
                self._cached_cell_status = cell_status
                self._cached_cell_at = now
            except Exception:
                pass

        wifi_avail = self._is_wifi_available(board_cfg)
        webui_ips = self._build_webui_ip_map(
            interfaces, board_cfg, str(cell_status.get("cellular_ip") or ""), wifi_available=wifi_avail
        )
        live_wifi_ap = await self._get_live_wifi_ap(board_cfg, wifi_avail, webui_ips.get("wlan0", ""))
        primary_ip = (
            webui_ips.get("wlan0")
            or webui_ips.get("eth0")
            or webui_ips.get("eth1")
            or webui_ips.get("cellular")
            or "127.0.0.1"
        )

        wd_status = self.watchdog.get_status()
        remote_status = self.tunnel.get_status(include_passcode=False)
        remote_status["active_terminals"] = self.terminal.active_count

        active_profile = cell_status.get("active_profile") or {}
        return {
            "system": sys_info,
            "network": {
                "interfaces": interfaces,
                "active_wan": active_wan,
                "wifi": board_cfg.get("wifi", {}),
                "wifi_available": wifi_avail,
                "cellular_ip": cell_status.get("cellular_ip", ""),
            },
            "cellular": {
                **cell_status,
                "active_apn": active_profile.get("apn", ""),
                "watchdog_enabled": wd_status.get("enabled", False),
            },
            "remote": remote_status,
            "primary_ip": primary_ip,
            "webui_ips": webui_ips,
            "wifi_available": wifi_avail,
            "live_wifi_ap": live_wifi_ap,
            "port": self.web_port,
            "wifi": board_cfg.get("wifi", {}),
        }

    # ── State Machine & Rendering ─────────────────────────────────────────
    def _clear_expired_override(self, now: float) -> None:
        if self._active_override and now >= float(self._active_override["expires_at"]):
            self._active_override = None

    def evaluate_power_state(self, now: float | None = None) -> str:
        """Compute current screen power/burn-in state (pure helper for loop & unit tests)."""
        ts = time.monotonic() if now is None else now
        cfg = self.get_config()
        if self._is_released_to_nodered(cfg):
            self._screen_state = "RELEASED"
            return self._screen_state
        if not cfg.get("enabled", True) or not cfg.get("power_on", True):
            self._screen_state = "OFF"
            return self._screen_state

        idle = max(0.0, ts - self._last_activity)
        sleep_after = int(cfg["display"].get("sleep_after_seconds", 300))
        dim_after = int(cfg["display"].get("dim_after_seconds", 60))

        # Keep screen awake while an alert override or active OLED alarm is present
        self._clear_expired_override(ts)
        if self.alarms.get_top_oled_alarm(ts) is not None:
            self._screen_state = "ACTIVE"
            return self._screen_state
        if self._active_override and self._active_override.get("priority") == "alert":
            self._screen_state = "ACTIVE"
            return self._screen_state

        if sleep_after > 0 and idle >= sleep_after:
            self._screen_state = "SLEEPING"
        elif dim_after > 0 and idle >= dim_after:
            self._screen_state = "DIMMED"
        else:
            self._screen_state = "ACTIVE"
        return self._screen_state

    async def render_once(self) -> None:
        now = time.monotonic()
        cfg = self.get_config()
        prev_state = self._screen_state
        state = self.evaluate_power_state(now)

        if state == "RELEASED":
            return

        if state in ("OFF", "SLEEPING"):
            async with self._io_lock:
                if prev_state not in ("OFF", "SLEEPING") or self._driver.power_on:
                    await asyncio.to_thread(self._driver.set_power, False)
            return

        # Screen is ACTIVE or DIMMED
        target_contrast = (
            int(cfg["display"].get("dim_contrast", 20))
            if state == "DIMMED"
            else int(cfg["display"].get("contrast", 200))
        )
        width = int(cfg["hardware"].get("width", 128))
        height = int(cfg["hardware"].get("height", 64))

        self._clear_expired_override(now)

        # Decide which view to render
        page_to_render = self._current_page
        img: Image.Image
        allow_pixel_shift = bool(cfg["display"].get("pixel_shift", True))
        top_alarm = self.alarms.get_top_oled_alarm(now)

        if now < self._test_pattern_until:
            page_to_render = "test_pattern"
            img = self.renderer.render_test_pattern(
                width,
                height,
                driver=str(cfg["hardware"].get("driver", "ssd1306")),
                bus=int(cfg["hardware"].get("i2c_bus", 1)),
                addr=str(cfg["hardware"].get("i2c_address", "0x3c")),
            )
            allow_pixel_shift = False
        elif top_alarm is not None:
            page_to_render = "alarm"
            exp = top_alarm.get("expires_at")
            rem = None if exp is None else max(0, int(float(exp) - now + 0.9))
            alarm_overlay = {
                "title": top_alarm["title"],
                "lines": top_alarm["lines"],
                "priority": "alert",
                "ack_hint": True,
            }
            img = self.renderer.render_override(width, height, alarm_overlay, rem)
        elif self._active_override is not None:
            page_to_render = "override"
            rem = max(0, int(self._active_override["expires_at"] - now + 0.9))
            img = self.renderer.render_override(width, height, self._active_override, rem)
        elif now < self._splash_until:
            page_to_render = "splash"
            img = self.renderer.render_splash(width, height, cfg.get("logo"))
            allow_pixel_shift = False
        else:
            pages = self._enabled_pages(cfg)
            cycle_sec = max(2, int(cfg["display"].get("cycle_seconds", 5)))
            if len(pages) > 1 and (now - self._last_page_switch) >= cycle_sec:
                self._page_index = (self._page_index + 1) % len(pages)
                self._last_page_switch = now
            self._page_index = self._page_index % len(pages)
            page_to_render = pages[self._page_index]
            self._current_page = page_to_render

            ctx = await self._collect_telemetry(page_to_render, cfg)
            if page_to_render == "system":
                img = self.renderer.render_system(width, height, ctx["system"])
            elif page_to_render == "network":
                img = self.renderer.render_network(width, height, ctx["network"])
            elif page_to_render == "cellular":
                img = self.renderer.render_cellular(width, height, ctx["cellular"])
            elif page_to_render == "remote":
                img = self.renderer.render_remote(width, height, ctx["remote"])
            elif page_to_render == "custom_text":
                img = self.renderer.render_custom_text(width, height, cfg.get("custom_text", {}))
            elif page_to_render == "wifi_ap":
                img = self.renderer.render_wifi_ap(width, height, cfg.get("qr_code", {}), ctx)
                allow_pixel_shift = False
            elif page_to_render == "qr_code":
                img = self.renderer.render_qr(width, height, cfg.get("qr_code", {}), ctx)
                allow_pixel_shift = False
            elif page_to_render == "logo":
                img = self.renderer.render_logo(width, height, cfg.get("logo"))
            else:
                img = self.renderer.render_system(width, height, ctx["system"])

        # Subtle burn-in pixel shift every 30s
        if allow_pixel_shift:
            if now - self._last_shift_at >= 30.0:
                self._shift_idx = (self._shift_idx + 1) % len(_PIXEL_SHIFT_OFFSETS)
                self._last_shift_at = now
            dx, dy = _PIXEL_SHIFT_OFFSETS[self._shift_idx]
            img = apply_pixel_shift(img, dx, dy)

        self._last_rendered_image = img
        self._last_render_at = now

        async with self._io_lock:
            def _push_sync() -> None:
                if not self._driver.power_on:
                    self._driver.set_power(True)
                if self._driver.contrast != target_contrast:
                    self._driver.set_contrast(target_contrast)
                want_invert = bool(cfg["display"].get("invert", False))
                if self._driver.inverted != want_invert:
                    self._driver.set_invert(want_invert)
                self._driver.display_image(img)

            await asyncio.to_thread(_push_sync)

    async def _on_alarm_oled_wake(self) -> None:
        cfg = self.get_config()
        if self._is_released_to_nodered(cfg):
            return
        self._last_activity = time.monotonic()
        self._splash_until = 0.0
        if not cfg.get("power_on", True):
            cfg["power_on"] = True
            self.save_config(cfg)
        await self.render_once()

    async def collect_alarm_metrics(self) -> dict[str, float | None]:
        """Collect normalized numeric telemetry snapshot for Alarm Rule evaluation."""
        sys_info = self.system.get_system_info()
        net_cfg = self.db.get_setting("network", {})
        interfaces = await self.network.get_interfaces(net_cfg)
        eth0 = next((i for i in interfaces if i.get("name") == "eth0"), None)
        eth0_up = 1.0 if (eth0 and str(eth0.get("state", "")).upper() == "UP") else 0.0

        now = time.monotonic()
        cell = self._cached_cell_status or {}
        if not cell or (now - self._cached_cell_at) >= 5.0:
            with contextlib.suppress(Exception):
                cell = await self.modem.get_full_status()
                self._cached_cell_status = cell
                self._cached_cell_at = now

        cell_state = str(cell.get("connection_state") or "").upper()
        cell_connected = 1.0 if cell_state == "CONNECTED" else 0.0
        rsrp_raw = (cell.get("signal") or {}).get("rsrp")
        rsrp_val = float(rsrp_raw) if rsrp_raw is not None else None

        wd = self.watchdog.get_status()
        wd_fails = float(wd.get("consecutive_failures") or 0)

        temp_raw = sys_info.get("temperature_c")
        sim_quota_pct: float | None = None
        if callable(self._quota_percent_provider):
            with contextlib.suppress(Exception):
                sim_quota_pct = self._quota_percent_provider()
        return {
            "temperature_c": float(temp_raw) if temp_raw is not None else None,
            "cpu_percent": float(sys_info.get("cpu_percent") or 0.0),
            "memory_percent": float(sys_info.get("memory_percent") or 0.0),
            "disk_percent": float(sys_info.get("disk_percent") or 0.0),
            "cellular_connected": cell_connected,
            "cellular_rsrp": rsrp_val,
            "watchdog_failures": wd_fails,
            "eth0_up": eth0_up,
            "sim_data_used_percent": sim_quota_pct,
        }

    async def _render_loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.monotonic()
            if (now - self._last_alarm_eval_at) >= 2.0:
                self._last_alarm_eval_at = now
                with contextlib.suppress(Exception):
                    metrics = await self.collect_alarm_metrics()
                    await self.alarms.evaluate_rules(metrics, now=now)
            with contextlib.suppress(Exception):
                await self.render_once()
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

    # ── Power Transition & Shutdown Countdown Helpers ─────────────────────
    async def handle_shutdown_countdown(self, remaining_seconds: int) -> None:
        cfg = self.get_config()
        if self._is_released_to_nodered(cfg):
            return
        now = time.monotonic()
        self._last_activity = now
        if not cfg.get("power_on", True):
            cfg["power_on"] = True
            self.save_config(cfg)
        self._active_override = {
            "title": "HOLD TO SHUTDOWN",
            "lines": [
                f"Powering off in {remaining_seconds}s",
                "Release button to",
                "cancel shutdown",
            ],
            "priority": "alert",
            "ttl_seconds": 3,
            "expires_at": now + 3.0,
            "source": "gpio_button",
        }
        await self.render_once()

    async def handle_shutdown_cancelled(self) -> None:
        cfg = self.get_config()
        if self._is_released_to_nodered(cfg):
            return
        now = time.monotonic()
        self._last_activity = now
        self._active_override = {
            "title": "CANCELLED",
            "lines": ["Shutdown cancelled", "System still running"],
            "priority": "normal",
            "ttl_seconds": 2,
            "expires_at": now + 1.8,
            "source": "gpio_button",
        }
        await self.render_once()

    async def notify_power_action(self, action: str) -> None:
        """Display shutdown/reboot status on OLED and sound a tactile 200ms beep."""
        cfg = self.get_config()
        if not self._is_released_to_nodered(cfg):
            await self.buzzer.play_custom(duration_ms=220, repeat=1, gap_ms=50, label=f"power_{action}")
            now = time.monotonic()
            self._last_activity = now
            if not cfg.get("power_on", True):
                cfg["power_on"] = True
                self.save_config(cfg)
            is_reboot = action == "reboot"
            board_label = str(self.system.get_system_info().get("board_sku") or "Cytron IRIV")
            self._active_override = {
                "title": "REBOOTING..." if is_reboot else "SHUTTING DOWN...",
                "lines": [
                    board_label,
                    "Restarting system" if is_reboot else "Safe power off...",
                    "Please wait",
                ],
                "priority": "alert",
                "ttl_seconds": 60,
                "expires_at": now + 60.0,
                "source": "power_control",
            }
            with contextlib.suppress(Exception):
                await self.render_once()

    async def clear_for_shutdown(self) -> None:
        """Blank the OLED screen immediately before poweroff so no frozen image remains."""
        cfg = self.get_config()
        if self._is_released_to_nodered(cfg):
            return
        blank = Image.new("1", (self._driver.width, self._driver.height), 0)
        self._last_rendered_image = blank
        self._screen_state = "OFF"
        async with self._io_lock:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self._driver.display_image, blank)
                await asyncio.to_thread(self._driver.set_power, False)

    # ── Controls & Button Handling ────────────────────────────────────────
    async def handle_button_press(self, press_type: PressType) -> dict[str, Any]:
        cfg = self.get_config()
        if self._is_released_to_nodered(cfg):
            return {"ok": False, "message": "OLED control is currently released to Node-RED"}

        bcfg = cfg.get("button", {})
        if press_type == "shutdown_hold":
            if not bcfg.get("shutdown_hold_enabled", True):
                return {"ok": False, "message": "Physical button hold-to-shutdown is disabled"}
            self.db.add_log(
                "WARNING",
                "SYSTEM",
                "System shutdown initiated via physical User Button hold (GPIO)",
                {"actor": "gpio_button", "gpio_pin": bcfg.get("gpio_pin", 4)},
            )
            await self.notify_power_action("shutdown")
            res = await self.system.request_power_action(
                action="shutdown",
                actor="gpio_button",
                source="user_button",
                delay_seconds=1.5,
                on_before_execute=self.clear_for_shutdown,
            )
            return {"ok": res["ok"], "message": res["message"]}

        # If an alarm is active or a non-button buzzer pattern is sounding, pressing the physical button immediately silences & acknowledges it!
        is_non_button_buzz = self.buzzer.is_sounding and not self.buzzer.last_pattern.startswith("button_")
        if self.alarms.has_active_alarms or is_non_button_buzz:
            ack_res = await self.alarms.acknowledge(by="gpio_button")
            await self.buzzer.play_button_feedback("short")
            now = time.monotonic()
            self._last_activity = now
            # Show brief 2s confirmation banner on OLED so the operator gets unmistakable ACK feedback
            if ack_res.get("cleared_count", 0) > 0:
                self._active_override = {
                    "title": "ALARM ACK OK",
                    "lines": ["Acknowledged via BTN", "Buzzer Silenced"],
                    "priority": "normal",
                    "ttl_seconds": 2,
                    "expires_at": now + 2.0,
                    "source": "gpio_button",
                }
            await self.render_once()
            return {"ok": True, "message": "Silenced buzzer and acknowledged active alarm(s)"}

        # Play tactile buzzer beep on button press
        await self.buzzer.play_button_feedback(press_type)

        bcfg = cfg.get("button", {})
        if press_type == "short":
            # If sleeping, off, or dimmed -> wake first
            if self._screen_state in ("SLEEPING", "OFF", "DIMMED"):
                if not cfg.get("power_on", True):
                    cfg["power_on"] = True
                    self.save_config(cfg)
                self._last_activity = time.monotonic()
                await self.render_once()
                return {"ok": True, "message": "Woke OLED display (short press)"}

            # If override active, dismiss it
            if self._active_override is not None:
                self._active_override = None
                self._last_activity = time.monotonic()
                await self.render_once()
                return {"ok": True, "message": "Dismissed active message (short press)"}

            action = bcfg.get("short_press_action", "next_page")
            if action == "next_page":
                return await self.control("next_page")
            self._last_activity = time.monotonic()
            await self.render_once()
            return {"ok": True, "message": "Reset OLED idle timer (short press)"}

        # Long press
        l_action = bcfg.get("long_press_action", "toggle_power")
        if l_action == "toggle_power":
            if self._screen_state in ("OFF", "SLEEPING"):
                return await self.control("power_on")
            return await self.control("power_off")
        if l_action == "show_qr":
            return await self.control("goto_page", page_id="qr_code")
        if l_action == "show_network":
            return await self.control("goto_page", page_id="network")
        return await self.control("power_on")

    async def control(
        self,
        action: str,
        page_id: str | None = None,
        press_type: PressType | None = None,
    ) -> dict[str, Any]:
        cfg = self.get_config()
        now = time.monotonic()

        if action == "simulate_button":
            pt: PressType = press_type or "short"
            await self.button.trigger_simulated(pt)
            return {"ok": True, "message": f"Simulated {pt} button press", "state": self._screen_state}

        if self._is_released_to_nodered(cfg):
            return {"ok": False, "message": "OLED control is released to Node-RED. Click 'Take Over' first."}

        if action == "power_on":
            cfg["power_on"] = True
            cfg["enabled"] = True
            self.save_config(cfg)
            self._last_activity = now
            self._splash_until = 0.0
            await self.render_once()
            return {"ok": True, "message": "OLED display powered ON"}

        if action == "power_off":
            cfg["power_on"] = False
            self.save_config(cfg)
            await self.render_once()
            return {"ok": True, "message": "OLED display powered OFF"}

        if action == "wake":
            cfg["power_on"] = True
            self.save_config(cfg)
            self._last_activity = now
            await self.render_once()
            return {"ok": True, "message": "OLED display woken up"}

        if action == "sleep":
            sleep_sec = max(1, int(cfg["display"].get("sleep_after_seconds", 300)))
            self._last_activity = now - sleep_sec - 5
            self._active_override = None
            await self.render_once()
            return {"ok": True, "message": "OLED display put to sleep"}

        pages = self._enabled_pages(cfg)
        if action == "next_page":
            self._page_index = (self._page_index + 1) % len(pages)
            self._current_page = pages[self._page_index]
            self._last_page_switch = now
            self._last_activity = now
            self._splash_until = 0.0
            self._active_override = None
            await self.render_once()
            return {"ok": True, "message": f"Switched to page '{self._current_page}'", "page": self._current_page}

        if action == "prev_page":
            self._page_index = (self._page_index - 1) % len(pages)
            self._current_page = pages[self._page_index]
            self._last_page_switch = now
            self._last_activity = now
            self._splash_until = 0.0
            self._active_override = None
            await self.render_once()
            return {"ok": True, "message": f"Switched to page '{self._current_page}'", "page": self._current_page}

        if action == "goto_page" and page_id:
            if page_id in pages:
                self._page_index = pages.index(page_id)
            self._current_page = page_id
            self._last_page_switch = now
            self._last_activity = now
            self._splash_until = 0.0
            self._active_override = None
            # Render the requested page directly even if disabled in carousel
            ctx = await self._collect_telemetry(page_id, cfg)
            w, h = int(cfg["hardware"]["width"]), int(cfg["hardware"]["height"])
            img_map = {
                "system": lambda: self.renderer.render_system(w, h, ctx["system"]),
                "network": lambda: self.renderer.render_network(w, h, ctx["network"]),
                "cellular": lambda: self.renderer.render_cellular(w, h, ctx["cellular"]),
                "remote": lambda: self.renderer.render_remote(w, h, ctx["remote"]),
                "custom_text": lambda: self.renderer.render_custom_text(w, h, cfg.get("custom_text", {})),
                "wifi_ap": lambda: self.renderer.render_wifi_ap(w, h, cfg.get("qr_code", {}), ctx),
                "qr_code": lambda: self.renderer.render_qr(w, h, cfg.get("qr_code", {}), ctx),
                "logo": lambda: self.renderer.render_logo(w, h, cfg.get("logo")),
            }
            img = img_map.get(page_id, img_map["system"])()
            self._last_rendered_image = img
            async with self._io_lock:
                await asyncio.to_thread(self._driver.set_power, True)
                await asyncio.to_thread(self._driver.display_image, img)
            self._screen_state = "ACTIVE"
            return {"ok": True, "message": f"Displayed page '{page_id}'", "page": page_id}

        if action == "test_pattern":
            self._last_activity = now
            self._test_pattern_until = now + 5.0
            cfg["power_on"] = True
            self.save_config(cfg)
            await self.render_once()
            return {"ok": True, "message": "Showing 5-second OLED test pattern"}

        return {"ok": False, "message": f"Unknown control action: {action}"}

    # ── Configuration Updates ─────────────────────────────────────────────
    async def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        cfg = self.get_config()
        if patch.get("enabled") is not None:
            cfg["enabled"] = bool(patch["enabled"])
        if patch.get("power_on") is not None:
            cfg["power_on"] = bool(patch["power_on"])
        if patch.get("display") is not None:
            cfg["display"] = _deep_merge(cfg["display"], patch["display"])
        if patch.get("custom_text") is not None:
            cfg["custom_text"] = _deep_merge(cfg["custom_text"], patch["custom_text"])
        if patch.get("qr_code") is not None:
            cfg["qr_code"] = _deep_merge(cfg["qr_code"], patch["qr_code"])
        if patch.get("button") is not None:
            cfg["button"] = _deep_merge(cfg["button"], patch["button"])
        if patch.get("buzzer") is not None:
            cfg["buzzer"] = _deep_merge(cfg["buzzer"], patch["buzzer"])
        if patch.get("push_api") is not None:
            # Preserve existing api_key when updating other push_api settings
            existing_key = cfg["push_api"].get("api_key", "")
            cfg["push_api"] = _deep_merge(cfg["push_api"], patch["push_api"])
            cfg["push_api"]["api_key"] = existing_key
        if patch.get("auto_takeover") is not None:
            cfg["nodered_takeover"]["auto_takeover"] = bool(patch["auto_takeover"])

        self.save_config(cfg)
        self._apply_button_config(cfg)
        self.buzzer.configure(cfg.get("buzzer", {}))
        if self.buzzer.mute or not self.buzzer.enabled:
            await self.buzzer.silence()
        if not self._is_released_to_nodered(cfg) and cfg.get("enabled", True):
            await self.button.start()
        else:
            await self.button.stop()

        self._last_activity = time.monotonic()
        await self.render_once()
        self.db.add_log("INFO", "OLED", "Updated OLED display configuration")
        return cfg

    async def update_hardware(self, hw_data: dict[str, Any]) -> dict[str, Any]:
        cfg = self.get_config()
        cfg["hardware"] = _deep_merge(cfg["hardware"], hw_data)
        self.save_config(cfg)
        if not self._is_released_to_nodered(cfg):
            await self._init_driver_async(cfg)
            self._last_activity = time.monotonic()
            await self.render_once()
        self.db.add_log("INFO", "OLED", "Updated OLED hardware settings", cfg["hardware"])
        return cfg["hardware"]

    async def scan_i2c(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(scan_i2c_buses, self._mock)

    # ── Custom Logo Management ────────────────────────────────────────────
    async def upload_logo(
        self,
        image_b64: str,
        threshold: int = 128,
        dither: bool = False,
        invert: bool = False,
    ) -> dict[str, Any]:
        cfg = self.get_config()
        w = int(cfg["hardware"].get("width", 128))
        h = int(cfg["hardware"].get("height", 64))
        converted_b64, meta = await asyncio.to_thread(
            convert_image_to_1bit_png, image_b64, w, h, threshold, dither, invert
        )
        cfg["logo"] = {
            "has_custom_logo": True,
            "threshold": int(threshold),
            "dither": bool(dither),
            "invert": bool(invert),
            "image_b64": converted_b64,
        }
        self.save_config(cfg)
        self.db.add_log("INFO", "OLED", "Uploaded custom 1-bit OLED logo", meta)
        if self._current_page == "logo":
            await self.render_once()
        return {
            "ok": True,
            "message": "Custom logo saved",
            "logo": cfg["logo"],
            "meta": meta,
        }

    async def delete_logo(self) -> dict[str, Any]:
        cfg = self.get_config()
        cfg["logo"] = copy.deepcopy(DEFAULT_OLED_CONFIG["logo"])
        self.save_config(cfg)
        self.db.add_log("INFO", "OLED", "Reset OLED logo to default")
        if self._current_page == "logo":
            await self.render_once()
        return {"ok": True, "message": "Reset OLED logo to built-in default"}

    # ── Push Message Override (Web UI / Node-RED / External Scripts) ──────
    async def push_message(
        self,
        title: str,
        message: str = "",
        lines: list[str] | None = None,
        ttl_seconds: int | None = None,
        priority: str = "normal",
        wake_screen: bool = True,
        buzzer_pattern: str = "none",
        source: str = "api",
    ) -> dict[str, Any]:
        cfg = self.get_config()
        if self._is_released_to_nodered(cfg):
            return {"ok": False, "message": "OLED control is released to Node-RED"}

        final_lines: list[str] = []
        if lines:
            final_lines = [str(x) for x in lines]
        elif message:
            final_lines = str(message).splitlines()

        ttl = int(ttl_seconds) if ttl_seconds is not None else int(cfg["push_api"].get("default_ttl_seconds", 15))
        ttl = max(1, min(3600, ttl))
        now = time.monotonic()

        self._active_override = {
            "title": str(title or ("ALERT" if priority == "alert" else "MESSAGE"))[:32],
            "lines": final_lines[:6],
            "priority": "alert" if priority == "alert" else "normal",
            "ttl_seconds": ttl,
            "expires_at": now + ttl,
            "source": source,
        }
        if wake_screen or priority == "alert":
            self._last_activity = now
            if not cfg.get("power_on", True):
                cfg["power_on"] = True
                self.save_config(cfg)

        self._splash_until = 0.0
        if buzzer_pattern and buzzer_pattern != "none":
            await self.buzzer.play_pattern(buzzer_pattern)
        await self.render_once()
        self.db.add_log(
            "WARN" if priority == "alert" else "INFO",
            "OLED",
            f"Push OLED {priority} message: {self._active_override['title']} ({ttl}s)",
            {"source": source, "lines": final_lines[:3]},
        )
        return {
            "ok": True,
            "message": f"Displayed {priority} message for {ttl}s",
            "override": {
                "title": self._active_override["title"],
                "lines": self._active_override["lines"],
                "priority": self._active_override["priority"],
                "remaining_seconds": ttl,
                "source": source,
            },
        }

    async def clear_push_message(self) -> dict[str, Any]:
        self._active_override = None
        self._last_activity = time.monotonic()
        await self.render_once()
        return {"ok": True, "message": "Cleared active OLED override message"}

    def regenerate_api_key(self) -> str:
        cfg = self.get_config()
        new_key = f"iriv_oled_{secrets.token_urlsafe(24)}"
        cfg["push_api"]["api_key"] = new_key
        self.save_config(cfg)
        self.db.add_log("INFO", "OLED", "Regenerated OLED Push API key")
        return new_key

    # ── Node-RED Ownership Takeover & Restore ─────────────────────────────
    async def get_nodered_status(self) -> dict[str, Any]:
        return await asyncio.to_thread(self.nodered.inspect)

    async def takeover_nodered(self) -> dict[str, Any]:
        res = await asyncio.to_thread(self.nodered.takeover_sync, False)
        if res.get("ok"):
            cfg = self.get_config()
            cfg["enabled"] = True
            cfg["power_on"] = True
            self.save_config(cfg)
            await self._init_driver_async(cfg)
            await self.button.start()
            self._last_activity = time.monotonic()
            self._splash_until = 0.0
            await self.render_once()
        return res

    async def restore_nodered(self) -> dict[str, Any]:
        # Stop driving I2C, GPIO button & buzzer first so Node-RED gets clean lines
        await self.button.stop()
        await self.buzzer.silence()
        async with self._io_lock:
            await asyncio.to_thread(self._driver.close)
        self._screen_state = "RELEASED"
        res = await asyncio.to_thread(self.nodered.restore_sync)
        return res

    # ── Status & Preview Snapshot ─────────────────────────────────────────
    def get_preview_png(self) -> bytes:
        if self._screen_state in ("OFF", "SLEEPING", "RELEASED"):
            blank = Image.new("1", (self._driver.width, self._driver.height), 0)
            return image_to_png_bytes(blank)
        return image_to_png_bytes(self._last_rendered_image)

    async def get_status(self, include_api_key: bool = True) -> dict[str, Any]:
        now = time.monotonic()
        self._clear_expired_override(now)
        state = self.evaluate_power_state(now)
        cfg = self.get_config()
        if not include_api_key:
            cfg = copy.deepcopy(cfg)
            cfg["push_api"]["api_key"] = ""

        nr_status = await self.get_nodered_status()

        net_cfg = self.db.get_setting("network", {})
        board_cfg = self.board_network.get_config()
        wifi_avail = self._is_wifi_available(board_cfg)
        interfaces = await self.network.get_interfaces(net_cfg)
        cell_ip = str((self._cached_cell_status or {}).get("cellular_ip") or "")
        webui_ips = self._build_webui_ip_map(interfaces, board_cfg, cell_ip, wifi_available=wifi_avail)
        live_wifi_ap = await self._get_live_wifi_ap(board_cfg, wifi_avail, webui_ips.get("wlan0", ""))
        live_ap_out = {
            "active": bool(live_wifi_ap.get("active")),
            "ssid": str(live_wifi_ap.get("ssid") or ""),
            "password": str(live_wifi_ap.get("password") or "") if include_api_key else "",
            "password_set": bool(live_wifi_ap.get("password")),
            "ip": str(live_wifi_ap.get("ip") or ""),
            "source": str(live_wifi_ap.get("source") or ""),
        }
        webui_qr_targets = self._resolve_webui_qr_info(
            str(cfg.get("qr_code", {}).get("webui_interface") or "auto"),
            webui_ips,
            wifi_available=wifi_avail,
        )

        override_out: dict[str, Any] | None = None
        if self._active_override is not None:
            override_out = {
                "title": self._active_override["title"],
                "lines": self._active_override["lines"],
                "priority": self._active_override["priority"],
                "remaining_seconds": max(0, int(self._active_override["expires_at"] - now + 0.9)),
                "ttl_seconds": self._active_override["ttl_seconds"],
                "source": self._active_override["source"],
            }

        preview_img = (
            Image.new("1", (self._driver.width, self._driver.height), 0)
            if state in ("OFF", "SLEEPING", "RELEASED")
            else self._last_rendered_image
        )

        top_alarm = self.alarms.get_top_oled_alarm(now)
        active_page_label = (
            "test_pattern"
            if now < self._test_pattern_until
            else (
                "alarm"
                if top_alarm is not None
                else ("override" if override_out else ("splash" if now < self._splash_until else self._current_page))
            )
        )

        return {
            "mode": self.mode,
            "state": state,
            "current_page": active_page_label,
            "driver_ready": self._driver.is_ready,
            "driver_name": self._driver.driver_name,
            "frames_pushed": self._driver.frames_pushed,
            "last_error": self._driver.last_error,
            "button_running": self.button.running,
            "button_chip": self.button.active_chip,
            "button_press_count": self.button.press_count,
            "button_last_error": self.button.last_error,
            "buzzer": self.buzzer.get_status(),
            "active_alarms": self.alarms.list_active_alarms(),
            "active_override": override_out,
            "wifi_available": wifi_avail,
            "live_wifi_ap": live_ap_out,
            "webui_qr_targets": webui_qr_targets,
            "nodered": nr_status,
            "config": cfg,
            "preview_data_url": image_to_data_url(preview_img),
        }
