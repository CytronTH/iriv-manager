"""High-level cellular modem service orchestrating drivers, GPIO reset, and network state."""

from __future__ import annotations

import time
from typing import Any

from app.database import Database
from app.modules.cellular.drivers.base import BaseModemDriver
from app.modules.cellular.drivers.mock_modem import MockATTransport
from app.modules.cellular.drivers.quectel import QuectelDriver
from app.modules.cellular.drivers.simcom import SimcomDriver
from app.modules.cellular.gpio_power import GpioPowerController
from app.modules.cellular.network_manager import NetworkManagerAdapter
from app.modules.cellular.serial_transport import ATResponse, SerialATTransport, scan_serial_ports


class ModemService:
    """Single source of truth for cellular modem operations and telemetry."""

    SOFT_REBOOT_COOLDOWN_SECONDS: int = 20

    def __init__(
        self,
        db: Database,
        network: NetworkManagerAdapter,
        gpio: GpioPowerController,
        mode: str = "mock",
    ) -> None:
        self.db = db
        self.network = network
        self.gpio = gpio
        self.mode = mode
        self._started_at = time.monotonic()
        self._last_soft_reboot_monotonic: float = 0.0

        hw = self.db.get_setting("hardware", {})
        if mode == "mock":
            self.transport: SerialATTransport | MockATTransport = MockATTransport()
            self.driver: BaseModemDriver = QuectelDriver(self.transport)
        else:
            self.transport = SerialATTransport(
                port=hw.get("serial_port", "auto"),
                baudrate=int(hw.get("serial_baudrate", 115200)),
            )
            self.driver = self._select_driver(hw.get("driver_override", "auto"), manufacturer_hint="quectel")

        self._driver_detected = mode == "mock"

    def _select_driver(self, override: str, manufacturer_hint: str = "") -> BaseModemDriver:
        ov = (override or "auto").lower()
        hint = (manufacturer_hint or "").lower()
        if ov == "quectel" or (ov == "auto" and "quectel" in hint):
            return QuectelDriver(self.transport)
        if ov == "simcom" or (ov == "auto" and "simcom" in hint):
            return SimcomDriver(self.transport)
        if ov == "generic":
            return BaseModemDriver(self.transport)
        return QuectelDriver(self.transport)

    async def ensure_driver_detected(self) -> None:
        if self._driver_detected:
            return
        hw = self.db.get_setting("hardware", {})
        override = hw.get("driver_override", "auto")
        if override != "auto":
            self.driver = self._select_driver(override)
            self._driver_detected = True
            return
        resp = await self.transport.send_at("AT+CGMI", timeout=3.0)
        if resp.ok:
            text = " ".join(resp.lines)
            self.driver = self._select_driver("auto", manufacturer_hint=text)
            self._driver_detected = True

    async def reconfigure_hardware(self, hw: dict[str, Any]) -> None:
        self.db.set_setting("hardware", hw)
        self.gpio.reconfigure(
            chip=hw["gpio_chip"],
            pin=int(hw["gpio_pin"]),
            pulse_seconds=float(hw["gpio_pulse_seconds"]),
        )
        await self.transport.reconfigure(hw["serial_port"], int(hw["serial_baudrate"]))
        self._driver_detected = False
        self.driver = self._select_driver(hw.get("driver_override", "auto"))
        self.db.add_log("INFO", "MODEM", "Updated hardware settings", hw)

    def sync_network_interface(
        self,
        usb_mode_hint: str | None = None,
        *,
        force_mode_sync: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Auto-sync saved cellular_interface with the actual detected Linux interface/USB mode."""
        net_cfg = dict(self.db.get_setting("network", {}))
        configured = net_cfg.get("cellular_interface", "usb0")
        detected = self.network.detect_cellular_device(
            preferred_iface=None if force_mode_sync else configured,
            usb_mode_hint=usb_mode_hint,
        )
        if detected:
            target_iface = detected["interface"]
            should_update = False
            if target_iface != configured:
                if force_mode_sync:
                    should_update = True
                elif self.mode == "hardware" and not self.network.interface_exists(configured):
                    should_update = True
            if should_update:
                net_cfg["cellular_interface"] = target_iface
                self.db.set_setting("network", net_cfg)
                self.network.sync_config(net_cfg)
                self.db.add_log(
                    "INFO",
                    "NETWORK",
                    f"Auto-synced cellular interface '{configured}' -> '{target_iface}' ({detected['mode']} via {detected['driver']})",
                    {"previous_interface": configured, **detected},
                )
        return net_cfg, detected

    async def ensure_data_connection(self, force_reconnect: bool = False) -> dict[str, Any]:
        """Bring up Linux cellular data interface using whichever USB mode (QMI/MBIM/ECM/RNDIS) is active."""
        usb_mode = "UNKNOWN"
        try:
            await self.ensure_driver_detected()
            usb_mode = await self.driver.get_usb_mode()
        except Exception:
            usb_mode = "UNKNOWN"

        hint = usb_mode if usb_mode not in ("", "UNKNOWN") else None
        net_cfg, detected = self.sync_network_interface(usb_mode_hint=hint)
        effective_mode = (detected["mode"] if detected else hint) or "ECM"
        active_profile = self.db.get_active_profile()

        res = await self.network.apply_network_config(
            net_cfg,
            profile=active_profile,
            usb_mode_hint=effective_mode,
            force_reconnect=force_reconnect,
        )
        if res.get("interface") and res["interface"] != net_cfg.get("cellular_interface"):
            net_cfg["cellular_interface"] = res["interface"]
            self.db.set_setting("network", net_cfg)
            self.network.sync_config(net_cfg)
        return res

    async def get_full_status(self) -> dict[str, Any]:
        net_cfg, detected = self.sync_network_interface()
        active_profile = self.db.get_active_profile()
        interfaces = await self.network.get_interfaces(net_cfg)
        routes = await self.network.get_routes(net_cfg)

        cell_iface_name = net_cfg.get("cellular_interface", "usb0")
        cell_iface = next((i for i in interfaces if i["name"] == cell_iface_name), None)
        if cell_iface is None:
            cell_iface = next((i for i in interfaces if i["role"] == "cellular"), None)

        # Fast-fail connectivity probe: if modem is offline/unplugged, return immediately
        # without executing 12+ sequential AT commands.
        probe = await self.transport.send_at("AT", timeout=1.5)
        if not probe.ok:
            return {
                "mode": self.mode,
                "connection_state": "MODEM_OFFLINE",
                "uptime_seconds": int(time.monotonic() - self._started_at),
                "modem": {
                    "driver": self.driver.driver_name,
                    "manufacturer": "",
                    "model": "",
                    "firmware": "",
                    "imei": "",
                    "port": self.transport.port_name,
                    "baudrate": self.transport.baudrate,
                    "usb_mode": "UNKNOWN",
                    "connected": False,
                    "error": probe.error or "No cellular modem detected",
                },
                "sim": {"state": "UNKNOWN", "iccid": "", "imsi": ""},
                "network_registration": {"registration": "UNKNOWN", "operator": "", "rat_hint": ""},
                "signal": {
                    "csq": None,
                    "ber": None,
                    "rssi_dbm": None,
                    "rsrp": None,
                    "rsrq": None,
                    "sinr": None,
                    "rat": "UNKNOWN",
                    "band": "",
                    "earfcn": None,
                    "cell_id": "",
                    "pci": None,
                    "quality": "NO_SIGNAL",
                },
                "cellular_ip": cell_iface.get("ipv4", "") if cell_iface else "",
                "pdp_ip": "",
                "active_profile": active_profile,
                "cellular_interface": cell_iface,
                "interfaces": interfaces,
                "routes": routes,
                "routing_mode": net_cfg.get("routing_mode", "eth_primary"),
                "soft_reboot_cooldown_remaining": self.get_soft_reboot_cooldown_remaining(),
            }

        await self.ensure_driver_detected()
        identity = await self.driver.get_identity()
        sim = await self.driver.get_sim_info()
        reg_op = await self.driver.get_registration_and_operator()
        signal = await self.driver.get_signal_metrics()
        pdp_ip = await self.driver.get_pdp_address()
        usb_mode = await self.driver.get_usb_mode()
        if (not usb_mode or usb_mode == "UNKNOWN") and detected and detected.get("mode"):
            usb_mode = detected["mode"]

        # Derive top-level connection state
        has_linux_ip = bool(cell_iface and cell_iface.get("ipv4"))
        if not identity.get("model") and self.mode == "hardware":
            conn_state = "MODEM_OFFLINE"
        elif sim["state"] == "NOT INSERTED":
            conn_state = "NO_SIM"
        elif sim["state"] in ("SIM PIN", "SIM PUK"):
            conn_state = "SIM_LOCKED"
        elif reg_op["registration"] in ("REGISTERED_HOME", "REGISTERED_ROAMING") and (
            has_linux_ip if (self.mode == "hardware" and cell_iface is not None) else (pdp_ip or has_linux_ip)
        ):
            conn_state = "CONNECTED"
        elif reg_op["registration"] == "SEARCHING":
            conn_state = "SEARCHING"
        else:
            conn_state = "DISCONNECTED"

        # If Mock outage is simulated, surface degraded/disconnected state if needed
        effective_ip = (cell_iface.get("ipv4") if cell_iface else "") or pdp_ip

        if signal["rat"] == "UNKNOWN" and reg_op.get("rat_hint"):
            signal["rat"] = reg_op["rat_hint"]

        return {
            "mode": self.mode,
            "connection_state": conn_state,
            "uptime_seconds": int(time.monotonic() - self._started_at),
            "modem": {
                **identity,
                "usb_mode": usb_mode,
                "connected": self.transport.is_connected(),
            },
            "sim": sim,
            "network_registration": reg_op,
            "signal": signal,
            "cellular_ip": effective_ip,
            "pdp_ip": pdp_ip,
            "active_profile": active_profile,
            "cellular_interface": cell_iface,
            "interfaces": interfaces,
            "routes": routes,
            "routing_mode": net_cfg.get("routing_mode", "eth_primary"),
            "soft_reboot_cooldown_remaining": self.get_soft_reboot_cooldown_remaining(),
        }

    async def apply_profile(self, profile_id: int) -> dict[str, Any]:
        profile = self.db.get_profile(profile_id)
        if profile is None:
            raise ValueError(f"Profile {profile_id} not found")

        await self.ensure_driver_detected()
        steps = await self.driver.configure_apn_profile(profile)
        all_ok = all(s["ok"] for s in steps)

        assigned_ip = await self.driver.get_pdp_address()
        if self.mode == "mock" and isinstance(self.transport, MockATTransport):
            self.network.set_mock_state(
                carrier_ip=assigned_ip or self.transport.assigned_ip,
                cellular_up=all_ok,
            )
        elif self.mode == "hardware" and all_ok:
            # Also bring up Linux cellular interface (QMI / MBIM / ECM / RNDIS) with this profile
            usb_mode = await self.driver.get_usb_mode()
            net_cfg, detected = self.sync_network_interface(
                usb_mode_hint=usb_mode if usb_mode not in ("", "UNKNOWN") else None
            )
            eff_mode = (detected["mode"] if detected else usb_mode) or "ECM"
            net_res = await self.network.apply_network_config(
                net_cfg,
                profile=profile,
                usb_mode_hint=eff_mode,
                force_reconnect=True,
            )
            steps.append(
                {
                    "step": f"Establish Linux Cellular Data ({eff_mode} / {net_res.get('interface', net_cfg.get('cellular_interface', 'usb0'))})",
                    "command": f"{net_res.get('backend', 'network')} ({eff_mode})",
                    "ok": bool(net_res.get("ok")),
                    "detail": net_res.get("message", "OK" if net_res.get("ok") else "Failed"),
                }
            )
            if net_res.get("ipv4"):
                assigned_ip = net_res["ipv4"]
            all_ok = all_ok and bool(net_res.get("ok"))

        updated_profile = self.db.set_active_profile(profile_id) if all_ok else profile
        self.db.add_log(
            "INFO" if all_ok else "ERROR",
            "MODEM",
            f"Applied APN profile '{profile['name']}' (APN={profile['apn']})",
            {
                "profile_id": profile_id,
                "apn": profile["apn"],
                "static_pdp_ip": profile.get("static_pdp_ip", ""),
                "assigned_ip": assigned_ip,
                "ok": all_ok,
            },
        )
        return {
            "ok": all_ok,
            "profile": updated_profile or profile,
            "steps": steps,
            "assigned_ip": assigned_ip or None,
        }

    async def unlock_sim(self, pin: str) -> ATResponse:
        resp = await self.driver.unlock_sim_pin(pin)
        if resp.ok and self.mode == "mock" and isinstance(self.transport, MockATTransport):
            self.network.set_mock_state(cellular_up=True)
        self.db.add_log(
            "INFO" if resp.ok else "WARN",
            "MODEM",
            "SIM PIN unlock succeeded" if resp.ok else f"SIM PIN unlock failed: {resp.error}",
        )
        return resp

    async def set_sim_pin_lock(self, enabled: bool, pin: str) -> ATResponse:
        resp = await self.driver.set_sim_pin_lock(enabled, pin)
        self.db.add_log(
            "INFO" if resp.ok else "WARN",
            "MODEM",
            f"SIM PIN lock {'enabled' if enabled else 'disabled'}" if resp.ok else f"SIM PIN lock change failed: {resp.error}",
        )
        return resp

    async def change_sim_pin(self, old_pin: str, new_pin: str) -> ATResponse:
        resp = await self.driver.change_sim_pin(old_pin, new_pin)
        self.db.add_log(
            "INFO" if resp.ok else "WARN",
            "MODEM",
            "SIM PIN changed" if resp.ok else f"SIM PIN change failed: {resp.error}",
        )
        return resp

    async def set_usb_mode(self, mode: str, reboot_now: bool = True) -> dict[str, Any]:
        target_mode = mode.upper()
        if self.mode == "hardware":
            await self.network.disconnect_cellular()

        resp = await self.driver.set_usb_mode(target_mode)
        rebooted = False
        expected_iface = self.network.default_interface_for_mode(target_mode)
        if resp.ok:
            if self.mode == "mock":
                self.network.set_mock_state(usb_mode=target_mode)
            net_cfg = dict(self.db.get_setting("network", {}))
            if net_cfg.get("cellular_interface") != expected_iface:
                net_cfg["cellular_interface"] = expected_iface
                self.db.set_setting("network", net_cfg)
                self.network.sync_config(net_cfg)

            if reboot_now:
                r_boot = await self.soft_reboot()
                rebooted = r_boot.ok

        self.db.add_log(
            "INFO" if resp.ok else "ERROR",
            "MODEM",
            f"Set USB network mode to {target_mode} (interface={expected_iface})"
            + (" and rebooted modem" if rebooted else ""),
            {"ok": resp.ok, "mode": target_mode, "expected_interface": expected_iface, "error": resp.error},
        )
        return {
            "ok": resp.ok,
            "mode": target_mode,
            "expected_interface": expected_iface,
            "rebooted": rebooted,
            "error": resp.error,
        }

    def get_soft_reboot_cooldown_remaining(self) -> int:
        if self._last_soft_reboot_monotonic <= 0:
            return 0
        elapsed = time.monotonic() - self._last_soft_reboot_monotonic
        remaining = self.SOFT_REBOOT_COOLDOWN_SECONDS - elapsed
        if remaining <= 0:
            return 0
        return int(remaining) + (1 if remaining % 1 > 0 else 0)

    async def soft_reboot(self) -> ATResponse:
        resp = await self.driver.soft_reboot()
        if resp.ok:
            self._last_soft_reboot_monotonic = time.monotonic()
            # Release serial port cleanly before the USB modem drops and re-enumerates
            if self.mode == "hardware":
                await self.transport.close()
        self.db.add_log(
            "WARN" if resp.ok else "ERROR",
            "MODEM",
            "Modem soft reboot triggered (AT+CFUN=1,1)" if resp.ok else f"Soft reboot failed: {resp.error}",
        )
        return resp

    async def hard_reset_gpio(self) -> dict[str, Any]:
        await self.transport.close()
        result = await self.gpio.power_cycle()
        if result.ok and self.mode == "mock" and isinstance(self.transport, MockATTransport):
            self.transport.apply_hardware_power_cycle()
            self.network.set_mock_state(outage=False, cellular_up=True)
        self.db.add_log(
            "WARN" if result.ok else "ERROR",
            "MODEM",
            result.message,
            {"chip": result.chip, "pin": result.pin, "pulse_seconds": result.pulse_seconds},
        )
        return {
            "ok": result.ok,
            "message": result.message,
            "chip": result.chip,
            "pin": result.pin,
        }

    async def send_console_at(self, command: str, timeout: float = 5.0) -> ATResponse:
        resp = await self.driver.send_raw(command, timeout=timeout)
        # Redact password if user ran QICSGP or CGAUTH manually
        logged_cmd = command.strip()
        upper = logged_cmd.upper()
        if upper.startswith(("AT+QICSGP=", "AT+CGAUTH=", "AT+CPIN=", "AT+CPWD=", "AT+CLCK=")):
            logged_cmd = logged_cmd.split("=", 1)[0] + "=<redacted>"
        self.db.add_log(
            "INFO" if resp.ok else "WARN",
            "AT",
            f"Console AT: {logged_cmd}",
            {"ok": resp.ok, "duration_ms": resp.duration_ms, "error": resp.error},
        )
        return resp

    def list_available_ports(self) -> list[dict[str, Any]]:
        if self.mode == "mock":
            return [
                {
                    "device": "/dev/ttyUSB2",
                    "description": "Quectel EC25-E AT Port (Simulated)",
                    "manufacturer": "Quectel",
                    "vid": "2c7c",
                    "pid": "0125",
                    "interface": "AT Command Interface",
                    "is_known_modem": 1,
                },
                {
                    "device": "/dev/ttyUSB3",
                    "description": "Quectel EC25-E Modem Port (Simulated)",
                    "manufacturer": "Quectel",
                    "vid": "2c7c",
                    "pid": "0125",
                    "interface": "Modem Interface",
                    "is_known_modem": 1,
                },
            ]
        return scan_serial_ports()

    def update_simulator(self, changes: dict[str, Any]) -> dict[str, Any]:
        if self.mode != "mock" or not isinstance(self.transport, MockATTransport):
            raise RuntimeError("Simulator API is only available in mock mode")

        if changes.get("sim_state") is not None:
            self.transport.sim_state = changes["sim_state"]
            if self.transport.sim_state != "READY":
                self.transport.pdp_active = False
                self.network.set_mock_state(cellular_up=False)
            else:
                self.transport.pdp_active = True
                self.network.set_mock_state(cellular_up=True)

        if changes.get("signal_preset") is not None:
            self.transport.signal_preset = changes["signal_preset"]
            if self.transport.signal_preset == "NO_SIGNAL":
                self.network.set_mock_state(cellular_up=False)
            elif self.transport.sim_state == "READY":
                self.network.set_mock_state(cellular_up=True)

        if changes.get("simulate_outage") is not None:
            self.transport.simulate_outage = bool(changes["simulate_outage"])
            self.network.set_mock_state(outage=bool(changes["simulate_outage"]))

        if changes.get("carrier") is not None:
            self.transport.carrier = str(changes["carrier"])

        if changes.get("assigned_ip") is not None:
            self.transport.assigned_ip = str(changes["assigned_ip"])
            self.network.set_mock_state(carrier_ip=str(changes["assigned_ip"]))

        if changes.get("eth_connected") is not None:
            self.network.set_mock_state(eth_connected=bool(changes["eth_connected"]))

        self.db.add_log("INFO", "MODEM", "Updated hardware simulator state", changes)
        return self.transport.get_simulator_state()

    # ── 4G SMS Operations (Shared Serial Lock) ────────────────────────────
    async def send_sms(self, phone: str, body: str) -> dict[str, Any]:
        await self.ensure_driver_detected()
        resp = await self.driver.send_sms(phone, body)
        self.db.add_sms_message(
            direction="out",
            phone=phone.strip(),
            body=body,
            status="sent" if resp.ok else "failed",
        )
        return {
            "ok": resp.ok,
            "message": "SMS sent" if resp.ok else (resp.error or "SMS send failed"),
            "raw": resp.raw,
        }

    async def list_modem_sms(self) -> list[dict[str, Any]]:
        await self.ensure_driver_detected()
        return await self.driver.list_sms()

    async def delete_modem_sms(self, index: int) -> bool:
        await self.ensure_driver_detected()
        resp = await self.driver.delete_sms(index)
        return resp.ok

    def inject_mock_inbound_sms(self, phone: str, body: str) -> dict[str, Any]:
        if self.mode != "mock" or not isinstance(self.transport, MockATTransport):
            raise RuntimeError("Simulated inbound SMS is only available in mock mode")
        return self.transport.inject_inbound_sms(phone, body)
