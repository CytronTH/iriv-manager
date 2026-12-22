"""Bounded SQLite Telemetry Ring Buffer (24h/7d/30d) & Monthly SIM Data Quota Service."""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from datetime import datetime, timezone
from typing import Any

from app.database import DEFAULT_TELEMETRY_CONFIG, Database
from app.modules.cellular.modem_service import ModemService
from app.modules.cellular.network_manager import NetworkManagerAdapter
from app.modules.cellular.watchdog_service import WatchdogService
from app.modules.system.system_service import SystemService

BYTES_PER_GB = 1024.0 * 1024.0 * 1024.0


def compute_billing_cycle(now: datetime | None = None, reset_day: int = 1) -> str:
    """Return YYYY-MM cycle key anchored to the configured monthly billing reset day."""
    dt = now or datetime.now(timezone.utc)
    rd = max(1, min(28, int(reset_day)))
    year = dt.year
    month = dt.month
    if dt.day < rd:
        month -= 1
        if month < 1:
            month = 12
            year -= 1
    return f"{year:04d}-{month:02d}"


class TelemetryService:
    """Samples system/cellular health into a bounded SQLite ring buffer and tracks monthly SIM data quota."""

    def __init__(
        self,
        db: Database,
        system: SystemService,
        modem: ModemService,
        network: NetworkManagerAdapter,
        watchdog: WatchdogService,
        mode: str = "mock",
    ) -> None:
        self.db = db
        self.system = system
        self.modem = modem
        self.network = network
        self.watchdog = watchdog
        self.mode = mode

        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._mock_seeded = False

    def get_config(self) -> dict[str, Any]:
        saved = self.db.get_setting("telemetry", {})
        merged = dict(DEFAULT_TELEMETRY_CONFIG)
        if isinstance(saved, dict):
            merged.update(saved)
        return merged

    def update_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        merged = self.get_config()
        merged.update(cfg)
        self.db.set_setting("telemetry", merged)
        return merged

    def start(self) -> None:
        if self.mode == "mock" and not self._mock_seeded:
            self.seed_mock_history_if_empty()
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="telemetry-sampler")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def seed_mock_history_if_empty(self) -> None:
        """Populate realistic synthetic 24h/7d/30d telemetry in Simulator Mode so charts render immediately."""
        self._mock_seeded = True
        if self.db.count_telemetry_samples("1m") > 0:
            return
        now = int(time.time())
        base_rx = 3_200_000_000
        base_tx = 640_000_000

        # Seed 24h (every 10 minutes = 144 points at 1m bucket), 7d (15m), 30d (1h)
        for i in range(144, 0, -1):
            ts = now - i * 600
            phase = i / 12.0
            self.db.insert_telemetry_sample(
                resolution="1m",
                ts_epoch=ts,
                cpu_pct=round(18.0 + 10.0 * math.sin(phase) + (i % 5) * 1.1, 1),
                mem_pct=round(27.0 + 4.0 * math.cos(phase * 0.5), 1),
                disk_pct=20.4,
                temp_c=round(45.5 + 4.2 * math.sin(phase * 0.7), 1),
                rsrp=round(-85.0 + 4.0 * math.cos(phase * 0.6), 1),
                sinr=round(15.5 + 3.0 * math.sin(phase * 0.6), 1),
                cellular_up=True,
                wan_up=True,
                cell_rx_bytes=base_rx + (144 - i) * 1_800_000,
                cell_tx_bytes=base_tx + (144 - i) * 350_000,
            )

        for i in range(168, 0, -1):
            ts = now - i * 3600
            phase = i / 24.0
            self.db.insert_telemetry_sample(
                resolution="15m",
                ts_epoch=ts,
                cpu_pct=round(20.0 + 9.0 * math.sin(phase), 1),
                mem_pct=round(28.0 + 3.5 * math.cos(phase), 1),
                disk_pct=20.2,
                temp_c=round(46.0 + 3.8 * math.sin(phase * 0.8), 1),
                rsrp=round(-86.0 + 5.0 * math.cos(phase), 1),
                sinr=round(14.5 + 3.5 * math.sin(phase), 1),
                cellular_up=True,
                wan_up=True,
                cell_rx_bytes=base_rx + (168 - i) * 5_000_000,
                cell_tx_bytes=base_tx + (168 - i) * 900_000,
            )

        for i in range(180, 0, -1):
            ts = now - i * 14400
            phase = i / 18.0
            self.db.insert_telemetry_sample(
                resolution="1h",
                ts_epoch=ts,
                cpu_pct=round(21.0 + 8.0 * math.sin(phase), 1),
                mem_pct=round(28.5 + 3.0 * math.cos(phase), 1),
                disk_pct=20.0,
                temp_c=round(46.5 + 3.5 * math.sin(phase), 1),
                rsrp=round(-87.0 + 4.5 * math.cos(phase), 1),
                sinr=round(14.0 + 3.0 * math.sin(phase), 1),
                cellular_up=True,
                wan_up=True,
                cell_rx_bytes=base_rx + (180 - i) * 14_000_000,
                cell_tx_bytes=base_tx + (180 - i) * 2_400_000,
            )

        cycle = compute_billing_cycle(reset_day=int(self.get_config().get("reset_day", 1)))
        if self.db.get_sim_data_usage(cycle) is None:
            self.db.upsert_sim_data_usage(
                cycle,
                rx_bytes=4_820_000_000,
                tx_bytes=910_000_000,
                last_iface_rx=4_820_000_000,
                last_iface_tx=910_000_000,
            )

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            cfg = self.get_config()
            interval = max(15, int(cfg.get("sample_interval_seconds", 60)))
            if cfg.get("enabled", True):
                with contextlib.suppress(Exception):
                    await self.sample_once()
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue

    def _update_sim_quota_bytes(self, iface_rx: int, iface_tx: int, now_dt: datetime | None = None) -> dict[str, Any]:
        cfg = self.get_config()
        cycle = compute_billing_cycle(now=now_dt, reset_day=int(cfg.get("reset_day", 1)))
        row = self.db.get_sim_data_usage(cycle)
        cur_rx = max(0, int(iface_rx))
        cur_tx = max(0, int(iface_tx))

        if row is None:
            return self.db.upsert_sim_data_usage(
                cycle,
                rx_bytes=0,
                tx_bytes=0,
                last_iface_rx=cur_rx,
                last_iface_tx=cur_tx,
            )

        prev_rx = int(row["last_iface_rx"])
        prev_tx = int(row["last_iface_tx"])
        # Handle interface counter wrap / reboot reset gracefully
        delta_rx = (cur_rx - prev_rx) if cur_rx >= prev_rx else cur_rx
        delta_tx = (cur_tx - prev_tx) if cur_tx >= prev_tx else cur_tx

        return self.db.upsert_sim_data_usage(
            cycle,
            rx_bytes=int(row["rx_bytes"]) + delta_rx,
            tx_bytes=int(row["tx_bytes"]) + delta_tx,
            last_iface_rx=cur_rx,
            last_iface_tx=cur_tx,
        )

    async def sample_once(self, now_epoch: int | None = None) -> dict[str, Any]:
        ts = int(now_epoch if now_epoch is not None else time.time())
        sys_info = self.system.get_system_info()
        net_cfg = self.db.get_setting("network", {})
        interfaces = await self.network.get_interfaces(net_cfg)

        cell_iface_name = str(net_cfg.get("cellular_interface") or "usb0")
        cell_iface = next((i for i in interfaces if i.get("name") == cell_iface_name), None)
        if cell_iface is None:
            cell_iface = next((i for i in interfaces if i.get("role") == "cellular"), None)

        rx_bytes = int((cell_iface or {}).get("rx_bytes") or 0)
        tx_bytes = int((cell_iface or {}).get("tx_bytes") or 0)

        rsrp: float | None = None
        sinr: float | None = None
        cellular_up = bool(cell_iface and cell_iface.get("ipv4"))

        try:
            cell_status = await self.modem.get_full_status()
            cellular_up = cell_status.get("connection_state") == "CONNECTED"
            sig = cell_status.get("signal") or {}
            if sig.get("rsrp") is not None:
                rsrp = float(sig["rsrp"])
            if sig.get("sinr") is not None:
                sinr = float(sig["sinr"])
        except Exception:
            pass

        wan_up = bool(self.watchdog.last_check_ok) if self.watchdog.last_check_ok is not None else cellular_up

        sample = {
            "ts_epoch": ts,
            "cpu_pct": float(sys_info["cpu_percent"]) if sys_info.get("cpu_percent") is not None else None,
            "mem_pct": float(sys_info["memory_percent"]) if sys_info.get("memory_percent") is not None else None,
            "disk_pct": float(sys_info["disk_percent"]) if sys_info.get("disk_percent") is not None else None,
            "temp_c": float(sys_info["temperature_c"]) if sys_info.get("temperature_c") is not None else None,
            "rsrp": rsrp,
            "sinr": sinr,
            "cellular_up": cellular_up,
            "wan_up": wan_up,
            "cell_rx_bytes": rx_bytes,
            "cell_tx_bytes": tx_bytes,
        }

        # Write 1m raw sample and aligned 15m / 1h ring-buffer buckets
        self.db.insert_telemetry_sample(resolution="1m", **sample)
        bucket_15m = ts - (ts % 900)
        bucket_1h = ts - (ts % 3600)
        self.db.insert_telemetry_sample(resolution="15m", **{**sample, "ts_epoch": bucket_15m})
        self.db.insert_telemetry_sample(resolution="1h", **{**sample, "ts_epoch": bucket_1h})

        # Enforce bounded ring-buffer retention
        self.db.prune_telemetry_samples("1m", ts - 86400)
        self.db.prune_telemetry_samples("15m", ts - 7 * 86400)
        self.db.prune_telemetry_samples("1h", ts - 30 * 86400)

        # Update monthly SIM data quota usage
        self._update_sim_quota_bytes(rx_bytes, tx_bytes, now_dt=datetime.fromtimestamp(ts, tz=timezone.utc))
        return sample

    def get_history(self, range_key: str = "24h") -> dict[str, Any]:
        if self.mode == "mock" and not self._mock_seeded:
            self.seed_mock_history_if_empty()

        now = int(time.time())
        if range_key == "30d":
            res, window = "1h", 30 * 86400
        elif range_key == "7d":
            res, window = "15m", 7 * 86400
        else:
            range_key = "24h"
            res, window = "1m", 86400

        samples = self.db.list_telemetry_samples(res, now - window, limit=1500)
        cpus = [s["cpu_pct"] for s in samples if s["cpu_pct"] is not None]
        temps = [s["temp_c"] for s in samples if s["temp_c"] is not None]
        rsrps = [s["rsrp"] for s in samples if s["rsrp"] is not None]
        cell_ups = [1 if s["cellular_up"] else 0 for s in samples]
        wan_ups = [1 if s["wan_up"] else 0 for s in samples]

        summary = {
            "count": len(samples),
            "avg_cpu_pct": round(sum(cpus) / len(cpus), 1) if cpus else None,
            "max_temp_c": round(max(temps), 1) if temps else None,
            "avg_rsrp": round(sum(rsrps) / len(rsrps), 1) if rsrps else None,
            "cellular_uptime_pct": round((sum(cell_ups) / len(cell_ups)) * 100.0, 1) if cell_ups else None,
            "wan_uptime_pct": round((sum(wan_ups) / len(wan_ups)) * 100.0, 1) if wan_ups else None,
        }
        return {
            "range": range_key,
            "resolution": res,
            "summary": summary,
            "samples": samples,
        }

    def get_quota_status(self) -> dict[str, Any]:
        if self.mode == "mock" and not self._mock_seeded:
            self.seed_mock_history_if_empty()

        cfg = self.get_config()
        cycle = compute_billing_cycle(reset_day=int(cfg.get("reset_day", 1)))
        row = self.db.get_sim_data_usage(cycle) or {
            "billing_cycle": cycle,
            "rx_bytes": 0,
            "tx_bytes": 0,
            "updated_at": None,
        }
        rx = int(row["rx_bytes"])
        tx = int(row["tx_bytes"])
        total = rx + tx
        used_gb = round(total / BYTES_PER_GB, 3)
        quota_gb = max(0.1, float(cfg.get("quota_gb", 20.0)))
        used_pct = round((total / (quota_gb * BYTES_PER_GB)) * 100.0, 1)

        if not cfg.get("quota_enabled", False):
            state = "disabled"
        elif used_pct >= float(cfg.get("crit_percent", 95)):
            state = "critical"
        elif used_pct >= float(cfg.get("warn_percent", 80)):
            state = "warning"
        else:
            state = "ok"

        return {
            "config": cfg,
            "billing_cycle": cycle,
            "rx_bytes": rx,
            "tx_bytes": tx,
            "total_bytes": total,
            "used_gb": used_gb,
            "quota_gb": quota_gb,
            "used_percent": used_pct,
            "status": state,
            "updated_at": row.get("updated_at"),
        }

    def reset_current_quota(self) -> dict[str, Any]:
        cfg = self.get_config()
        cycle = compute_billing_cycle(reset_day=int(cfg.get("reset_day", 1)))
        existing = self.db.get_sim_data_usage(cycle)
        last_rx = int(existing["last_iface_rx"]) if existing else 0
        last_tx = int(existing["last_iface_tx"]) if existing else 0
        self.db.reset_sim_data_usage(cycle, last_iface_rx=last_rx, last_iface_tx=last_tx)
        return self.get_quota_status()
