"""Application configuration loaded from environment variables (IRIVM_* with PICM_* fallback)."""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env(primary: str, legacy: str, default: str) -> str:
    val = os.getenv(primary)
    if val is not None and val != "":
        return val
    old = os.getenv(legacy)
    if old is not None and old != "":
        return old
    return default


def _default_mode() -> str:
    env_mode = _env("IRIVM_MODE", "PICM_MODE", "").strip().lower()
    if env_mode in ("hardware", "mock"):
        return env_mode
    return "mock" if platform.system().lower() != "linux" else "hardware"


@dataclass(frozen=True)
class AppConfig:
    host: str = "0.0.0.0"
    port: int = 8080
    mode: str = "mock"
    db_path: Path = BASE_DIR / "data" / "iriv_manager.db"
    static_dir: Path = BASE_DIR / "static"
    default_admin_user: str = "admin"
    default_admin_password: str = "irivadmin"
    session_ttl_hours: int = 24
    cookie_secure: bool = False
    serial_port: str = "auto"
    serial_baudrate: int = 115200
    gpio_chip: str = "gpiochip0"
    gpio_pin: int = 6
    gpio_pulse_seconds: float = 3.0
    oled_i2c_bus: int = 1
    oled_i2c_address: str = "0x3c"
    oled_driver: str = "ssd1306"
    oled_button_pin: int = 4


def load_config() -> AppConfig:
    return AppConfig(
        host=_env("IRIVM_HOST", "PICM_HOST", "0.0.0.0"),
        port=int(_env("IRIVM_PORT", "PICM_PORT", "8080")),
        mode=_default_mode(),
        db_path=Path(_env("IRIVM_DB_PATH", "PICM_DB_PATH", str(BASE_DIR / "data" / "iriv_manager.db"))),
        static_dir=Path(_env("IRIVM_STATIC_DIR", "PICM_STATIC_DIR", str(BASE_DIR / "static"))),
        default_admin_user=_env("IRIVM_ADMIN_USER", "PICM_ADMIN_USER", "admin"),
        default_admin_password=_env("IRIVM_ADMIN_PASSWORD", "PICM_ADMIN_PASSWORD", "irivadmin"),
        session_ttl_hours=int(_env("IRIVM_SESSION_TTL_HOURS", "PICM_SESSION_TTL_HOURS", "24")),
        cookie_secure=_env("IRIVM_COOKIE_SECURE", "PICM_COOKIE_SECURE", "false").lower() == "true",
        serial_port=_env("IRIVM_SERIAL_PORT", "PICM_SERIAL_PORT", "auto"),
        serial_baudrate=int(_env("IRIVM_SERIAL_BAUD", "PICM_SERIAL_BAUD", "115200")),
        gpio_chip=_env("IRIVM_GPIO_CHIP", "PICM_GPIO_CHIP", "gpiochip0"),
        gpio_pin=int(_env("IRIVM_GPIO_PIN", "PICM_GPIO_PIN", "6")),
        gpio_pulse_seconds=float(_env("IRIVM_GPIO_PULSE_SEC", "PICM_GPIO_PULSE_SEC", "3.0")),
        oled_i2c_bus=int(_env("IRIVM_OLED_I2C_BUS", "PICM_OLED_I2C_BUS", "1")),
        oled_i2c_address=_env("IRIVM_OLED_I2C_ADDR", "PICM_OLED_I2C_ADDR", "0x3c").strip().lower(),
        oled_driver=_env("IRIVM_OLED_DRIVER", "PICM_OLED_DRIVER", "ssd1306").strip().lower(),
        oled_button_pin=int(_env("IRIVM_OLED_BUTTON_PIN", "PICM_OLED_BUTTON_PIN", "4")),
    )
