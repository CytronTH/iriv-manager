"""FastAPI application factory, lifecycle management, and static SPA serving."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import auth, console, network, profiles, settings, sim, simulator, status, watchdog
from app.api.deps import AppContainer
from app.config import AppConfig, load_config
from app.core.gpio_power import GpioPowerController
from app.core.network_manager import NetworkManagerAdapter
from app.core.security import LoginRateLimiter
from app.database import Database
from app.services.modem_service import ModemService
from app.services.watchdog_service import WatchdogService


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
    network_mgr = NetworkManagerAdapter(mock=is_mock)
    network_mgr.sync_config(net_cfg)

    gpio_ctrl = GpioPowerController(
        chip=hw.get("gpio_chip", cfg.gpio_chip),
        pin=int(hw.get("gpio_pin", cfg.gpio_pin)),
        pulse_seconds=float(hw.get("gpio_pulse_seconds", cfg.gpio_pulse_seconds)),
        mock=is_mock,
    )
    modem_svc = ModemService(db=db, network=network_mgr, gpio=gpio_ctrl, mode=cfg.mode)
    watchdog_svc = WatchdogService(db=db, modem=modem_svc, network=network_mgr)
    rate_limiter = LoginRateLimiter(max_attempts=5, window_seconds=300)

    container = AppContainer(
        config=cfg,
        db=db,
        network=network_mgr,
        gpio=gpio_ctrl,
        modem=modem_svc,
        watchdog=watchdog_svc,
        rate_limiter=rate_limiter,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.add_log("INFO", "MODEM", f"IRIV Pi Cellular Manager started (mode={cfg.mode})")
        if start_watchdog:
            watchdog_svc.start()
        try:
            yield
        finally:
            await watchdog_svc.stop()
            await modem_svc.transport.close()
            db.close()

    app = FastAPI(
        title="IRIV Pi Cellular Manager",
        version="1.0.0",
        description="Industrial Cellular & Fixed IP Connection Manager for Cytron IRIV PiControl",
        lifespan=lifespan,
    )
    app.state.container = container

    # Allow local Vite dev server during frontend development
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register API routers
    app.include_router(auth.router)
    app.include_router(status.router)
    app.include_router(sim.router)
    app.include_router(profiles.router)
    app.include_router(network.router)
    app.include_router(watchdog.router)
    app.include_router(console.router)
    app.include_router(settings.router)
    app.include_router(simulator.router)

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
            "app": "IRIV Pi Cellular Manager",
            "mode": cfg.mode,
            "message": "Frontend static bundle not built yet. Run `npm run build` in frontend/.",
        }

    return app


app = create_app()
