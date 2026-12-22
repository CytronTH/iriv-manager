"""FastAPI application factory, modular router registration, and static SPA serving."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import auth
from app.api.deps import AppContainer, get_container
from app.config import AppConfig, load_config
from app.core.security import LoginRateLimiter
from app.database import Database
from app.modules.backup import router as backup_router
from app.modules.backup.backup_service import BackupService
from app.modules.cellular.board_network_service import BoardNetworkService
from app.modules.cellular.gpio_power import GpioPowerController
from app.modules.cellular.modem_service import ModemService
from app.modules.cellular.network_manager import NetworkManagerAdapter
from app.modules.cellular.routers import (
    console as cellular_console,
    network as cellular_network,
    profiles as cellular_profiles,
    sim as cellular_sim,
    simulator as cellular_simulator,
    status as cellular_status,
    watchdog as cellular_watchdog,
)
from app.modules.cellular.watchdog_service import WatchdogService
from app.modules.notifications import router as notifications_router
from app.modules.notifications.notification_service import NotificationService
from app.modules.oled import router as oled_router
from app.modules.oled.oled_service import OledService
from app.modules.remote import router as remote_router
from app.modules.remote.terminal_service import WebTerminalManager
from app.modules.remote.tunnel_service import CloudflareTunnelService
from app.modules.services import router as services_router
from app.modules.services.docker_manager import DockerManager
from app.modules.services.service_manager import SystemdServiceManager
from app.modules.system import router as system_router
from app.modules.system.nodered_service import NodeRedServiceManager
from app.modules.system.system_service import SystemService
from app.modules.telemetry import router as telemetry_router
from app.modules.telemetry.telemetry_service import TelemetryService
from app.modules.updater import router as updater_router
from app.modules.updater.updater_service import UpdaterService
from app.version import APP_VERSION


def create_app(config: AppConfig | None = None, start_watchdog: bool = True) -> FastAPI:
    cfg = config or load_config()
    is_mock = cfg.mode == "mock"

    db = Database(cfg.db_path)
    db.init_schema(
        default_admin_user=cfg.default_admin_user,
        default_admin_password=cfg.default_admin_password,
        serial_port=cfg.serial_port,
        serial_baudrate=cfg.serial_baudrate,
        gpio_chip=cfg.gpio_chip,
        gpio_pin=cfg.gpio_pin,
        gpio_pulse_seconds=cfg.gpio_pulse_seconds,
    )

    hw = db.get_setting("hardware", {})
    net_cfg = db.get_setting("network", {})
    system_svc = SystemService(mode=cfg.mode)
    nodered_svc = NodeRedServiceManager(db=db, mode=cfg.mode)
    network_mgr = NetworkManagerAdapter(mock=is_mock)
    network_mgr.sync_config(net_cfg)
    board_network_svc = BoardNetworkService(
        db=db,
        network=network_mgr,
        mode=cfg.mode,
        mock_nodered_active_provider=nodered_svc.is_mock_active,
    )

    gpio_ctrl = GpioPowerController(
        chip=hw.get("gpio_chip", cfg.gpio_chip),
        pin=int(hw.get("gpio_pin", cfg.gpio_pin)),
        pulse_seconds=float(hw.get("gpio_pulse_seconds", cfg.gpio_pulse_seconds)),
        mock=is_mock,
    )
    modem_svc = ModemService(db=db, network=network_mgr, gpio=gpio_ctrl, mode=cfg.mode)
    watchdog_svc = WatchdogService(db=db, modem=modem_svc, network=network_mgr)
    terminal_mgr = WebTerminalManager(db=db, mode=cfg.mode)
    tunnel_svc = CloudflareTunnelService(
        db=db,
        target_port=cfg.port,
        mode=cfg.mode,
        on_session_ended=terminal_mgr.revoke_support_sessions,
    )
    updater_svc = UpdaterService(db=db, mode=cfg.mode)
    telemetry_svc = TelemetryService(
        db=db,
        system=system_svc,
        modem=modem_svc,
        network=network_mgr,
        watchdog=watchdog_svc,
        mode=cfg.mode,
    )
    notifications_svc = NotificationService(
        db=db,
        system=system_svc,
        modem=modem_svc,
        tunnel=tunnel_svc,
        mode=cfg.mode,
    )
    backup_svc = BackupService(db=db, system=system_svc)
    services_mgr = SystemdServiceManager(db=db, mode=cfg.mode)
    docker_mgr = DockerManager(mode=cfg.mode)

    def _get_sim_quota_pct() -> float | None:
        q = telemetry_svc.get_quota_status()
        if not (q.get("config") or {}).get("quota_enabled"):
            return None
        return float(q.get("used_percent") or 0.0)

    oled_svc = OledService(
        db=db,
        system=system_svc,
        network=network_mgr,
        board_network=board_network_svc,
        modem=modem_svc,
        watchdog=watchdog_svc,
        tunnel=tunnel_svc,
        terminal=terminal_mgr,
        web_port=cfg.port,
        mode=cfg.mode,
        mock_nodered_active_provider=nodered_svc.is_mock_active,
        quota_percent_provider=_get_sim_quota_pct,
    )
    oled_svc.alarms._on_alarm_triggered = notifications_svc.handle_alarm_triggered
    watchdog_svc._on_event = notifications_svc.handle_watchdog_event
    rate_limiter = LoginRateLimiter(max_attempts=5, window_seconds=300)

    container = AppContainer(
        config=cfg,
        db=db,
        system=system_svc,
        nodered=nodered_svc,
        network=network_mgr,
        board_network=board_network_svc,
        gpio=gpio_ctrl,
        modem=modem_svc,
        watchdog=watchdog_svc,
        tunnel=tunnel_svc,
        terminal=terminal_mgr,
        updater=updater_svc,
        oled=oled_svc,
        telemetry=telemetry_svc,
        notifications=notifications_svc,
        backup=backup_svc,
        services=services_mgr,
        docker=docker_mgr,
        rate_limiter=rate_limiter,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.add_log("INFO", "SYSTEM", f"IRIV Manager v{APP_VERSION} started (mode={cfg.mode})")
        await board_network_svc.restore_saved_state()
        await oled_svc.start(start_loop=start_watchdog)
        if start_watchdog:
            watchdog_svc.start()
            updater_svc.start()
            telemetry_svc.start()
            notifications_svc.start()
        try:
            yield
        finally:
            await notifications_svc.stop()
            await telemetry_svc.stop()
            await oled_svc.stop()
            await updater_svc.stop()
            await tunnel_svc.stop(reason="IRIV Manager shutting down")
            await terminal_mgr.close_all()
            await watchdog_svc.stop()
            await board_network_svc.shutdown()
            await modem_svc.transport.close()
            db.close()

    app = FastAPI(
        title="IRIV Manager",
        version=APP_VERSION,
        description="Industrial Management Platform for Cytron IRIV PiControl (with Cellular Manager module)",
        lifespan=lifespan,
    )
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["platform"])
    async def health(c: AppContainer = Depends(get_container)) -> dict[str, Any]:
        cur = c.updater.get_current_info()
        return {
            "app": "IRIV Manager",
            "status": "ok",
            "version": cur["version"],
            "commit": cur["commit_short"],
            "mode": c.config.mode,
        }

    # Platform & System routers
    app.include_router(auth.router)
    app.include_router(system_router.router)
    app.include_router(updater_router.router)

    # Feature Module: Cellular Manager routers (/api/cellular/*)
    app.include_router(cellular_status.router)
    app.include_router(cellular_sim.router)
    app.include_router(cellular_profiles.router)
    app.include_router(cellular_network.router)
    app.include_router(cellular_watchdog.router)
    app.include_router(cellular_console.router)
    app.include_router(cellular_simulator.router)

    # Feature Module: Remote Support & Web Terminal (/api/remote/*)
    app.include_router(remote_router.router)

    # Feature Module: OLED Display Controller (/api/oled/*)
    app.include_router(oled_router.router)

    # Feature Modules (v1.2): Telemetry, Unified Notifications/SMS, Backup/Clone, Services/Docker
    app.include_router(telemetry_router.router)
    app.include_router(notifications_router.router)
    app.include_router(backup_router.router)
    app.include_router(services_router.router)

    # Serve bundled React SPA if built
    static_dir: Path = cfg.static_dir
    assets_dir = static_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if static_dir.is_dir():
            candidate = (static_dir / full_path).resolve()
            try:
                candidate.relative_to(static_dir.resolve())
                if full_path and candidate.is_file():
                    return FileResponse(str(candidate))
            except ValueError:
                pass
            index_file = static_dir / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
        return {
            "app": "IRIV Manager",
            "mode": cfg.mode,
            "message": "Frontend static bundle not built yet. Run `npm run build` in frontend/.",
        }

    return app


app = create_app()
