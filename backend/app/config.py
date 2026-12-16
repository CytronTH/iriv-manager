"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _default_mode() -> str:
    env_mode = os.getenv("PICM_MODE", "").strip().lower()
    if env_mode in ("hardware", "mock"):
        return env_mode
    # Default to mock simulator on non-Linux hosts (Windows/macOS) for local dev/demo.
    return "mock" if platform.system().lower() != "linux" else "hardware"


@dataclass(frozen=True)
class AppConfig:
    host: str = os.getenv("PICM_HOST", "0.0.0.0")
    port: int = int(os.getenv("PICM_PORT", "8080"))
    mode: str = _default_mode()
    db_path: Path = Path(os.getenv("PICM_DB_PATH", str(BASE_DIR / "data" / "cellular_manager.db")))
    static_dir: Path = Path(os.getenv("PICM_STATIC_DIR", str(BASE_DIR / "static")))
    default_admin_user: str = os.getenv("PICM_ADMIN_USER", "admin")
    default_admin_password: str = os.getenv("PICM_ADMIN_PASSWORD", "irivadmin")
    session_ttl_hours: int = int(os.getenv("PICM_SESSION_TTL_HOURS", "24"))
    cookie_secure: bool = os.getenv("PICM_COOKIE_SECURE", "false").lower() == "true"
    serial_port: str = os.getenv("PICM_SERIAL_PORT", "auto")
    serial_baudrate: int = int(os.getenv("PICM_SERIAL_BAUD", "115200"))
    gpio_chip: str = os.getenv("PICM_GPIO_CHIP", "gpiochip0")
    gpio_pin: int = int(os.getenv("PICM_GPIO_PIN", "6"))
    gpio_pulse_seconds: float = float(os.getenv("PICM_GPIO_PULSE_SEC", "3.0"))


def load_config() -> AppConfig:
    return AppConfig(
        host=os.getenv("PICM_HOST", "0.0.0.0"),
        port=int(os.getenv("PICM_PORT", "8080")),
        mode=_default_mode(),
        db_path=Path(os.getenv("PICM_DB_PATH", str(BASE_DIR / "data" / "cellular_manager.db"))),
        static_dir=Path(os.getenv("PICM_STATIC_DIR", str(BASE_DIR / "static"))),
        default_admin_user=os.getenv("PICM_ADMIN_USER", "admin"),
        default_admin_password=os.getenv("PICM_ADMIN_PASSWORD", "irivadmin"),
        session_ttl_hours=int(os.getenv("PICM_SESSION_TTL_HOURS", "24")),
        cookie_secure=os.getenv("PICM_COOKIE_SECURE", "false").lower() == "true",
        serial_port=os.getenv("PICM_SERIAL_PORT", "auto"),
        serial_baudrate=int(os.getenv("PICM_SERIAL_BAUD", "115200")),
        gpio_chip=os.getenv("PICM_GPIO_CHIP", "gpiochip0"),
        gpio_pin=int(os.getenv("PICM_GPIO_PIN", "6")),
        gpio_pulse_seconds=float(os.getenv("PICM_GPIO_PULSE_SEC", "3.0")),
    )
