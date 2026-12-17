"""Pure-Python I2C OLED drivers (SSD1306 / SH1106 via smbus2) and Mock driver for IRIV series."""

from __future__ import annotations

import glob
import re
import shutil
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from PIL import Image

KNOWN_IRIV_I2C_DEVICES: dict[int, str] = {
    0x3C: "OLED Display (SSD1306 / SH1106)",
    0x3D: "OLED Display (Alternate Address)",
    0x48: "ADS1115 16-bit ADC",
    0x49: "ADS1115 ADC (Alt)",
    0x51: "PCF85063A Real-Time Clock",
    0x60: "ATECC608B Crypto Element",
    0x68: "RTC / IMU Sensor",
}

SYS_I2C_DEVICES = Path("/sys/bus/i2c/devices")
SYS_CLASS_I2C_DEV = Path("/sys/class/i2c-dev")
_HDMI_DDC_ADAPTER_HINTS = (
    "designware hdmi",
    "vc4-hdmi",
    "ddc",
    "brcmstb",
    "107d508200.i2c",
    "107d508280.i2c",
)
_HDMI_DDC_COMPAT_HINTS = ("brcm,brcmstb-i2c", "hdmi")


def parse_i2cdetect_output(stdout: str) -> dict[int, bool]:
    """Parse `i2cdetect -y <bus>` grid into {address_int: in_use_by_kernel} including `UU` cells."""
    found: dict[int, bool] = {}
    for line in stdout.splitlines():
        if ":" not in line:
            continue
        prefix, rest = line.split(":", 1)
        row_str = prefix.strip().lower()
        if not re.match(r"^[0-7]0$", row_str):
            continue
        row_base = int(row_str, 16)
        # i2cdetect prints 16 fixed 3-char columns after the colon (" --", " 3c", " UU", "   ")
        padded = rest if rest.startswith(" ") else f" {rest}"
        for col in range(16):
            start = col * 3
            if start >= len(padded):
                break
            cell = padded[start : start + 3].strip().lower()
            if not cell or cell == "--":
                continue
            if cell == "uu":
                addr = row_base + col
                if 0x03 <= addr <= 0x77:
                    found[addr] = True
            elif re.match(r"^[0-9a-f]{2}$", cell):
                addr = int(cell, 16)
                if 0x03 <= addr <= 0x77:
                    found[addr] = found.get(addr, False)
    return found


def _read_i2c_adapter_name(bus_num: int) -> str:
    for p in (
        SYS_I2C_DEVICES / f"i2c-{bus_num}" / "name",
        SYS_CLASS_I2C_DEV / f"i2c-{bus_num}" / "name",
    ):
        try:
            if p.is_file():
                return p.read_text(encoding="utf-8", errors="ignore").strip()
        except Exception:
            pass
    return ""


def _read_i2c_of_compatible(bus_num: int) -> str:
    for p in (
        SYS_CLASS_I2C_DEV / f"i2c-{bus_num}" / "device" / "of_node" / "compatible",
        SYS_I2C_DEVICES / f"i2c-{bus_num}" / "device" / "of_node" / "compatible",
        SYS_I2C_DEVICES / f"i2c-{bus_num}" / "of_node" / "compatible",
    ):
        try:
            if p.is_file():
                raw = p.read_bytes().replace(b"\x00", b" ")
                return raw.decode("utf-8", errors="ignore").strip()
        except Exception:
            pass
    return ""


def _is_hdmi_ddc_bus(bus_num: int) -> bool:
    """Return True if the I2C bus is an HDMI DDC adapter (e.g. CM5 brcmstb / DesignWare / vc4-hdmi)."""
    adapter_low = _read_i2c_adapter_name(bus_num).lower()
    if adapter_low and any(hint in adapter_low for hint in _HDMI_DDC_ADAPTER_HINTS):
        return True
    compat_low = _read_i2c_of_compatible(bus_num).lower()
    if compat_low and any(hint in compat_low for hint in _HDMI_DDC_COMPAT_HINTS):
        return True
    return False


def _read_sysfs_i2c_bus_devices(bus_num: int) -> dict[int, dict[str, Any]]:
    """Read kernel-registered I2C devices under /sys/bus/i2c/devices/{bus}-00{addr}/."""
    devices: dict[int, dict[str, Any]] = {}
    if not SYS_I2C_DEVICES.is_dir():
        return devices
    pat = re.compile(rf"^{bus_num}-00([0-9a-fA-F]{{2}})$")
    try:
        for entry in SYS_I2C_DEVICES.iterdir():
            m = pat.match(entry.name)
            if not m:
                continue
            addr = int(m.group(1), 16)
            if not (0x03 <= addr <= 0x77):
                continue
            name = ""
            try:
                name_file = entry / "name"
                if name_file.is_file():
                    name = name_file.read_text(encoding="utf-8", errors="ignore").strip()
            except Exception:
                pass
            has_driver = (entry / "driver").exists()
            devices[addr] = {"name": name, "in_use_by_kernel": has_driver}
    except Exception:
        pass
    return devices


def parse_i2c_address(value: str | int) -> int:
    if isinstance(value, int):
        addr = value
    else:
        s = str(value).strip().lower()
        if not s.startswith("0x"):
            s = f"0x{s}"
        addr = int(s, 16)
    if not (0x03 <= addr <= 0x77):
        raise ValueError(f"I2C address out of valid 7-bit range: 0x{addr:02x}")
    return addr


def pack_image_to_pages(img: Image.Image, width: int, height: int) -> bytearray:
    """Convert a 1-bit PIL image (width x height) into vertical 8-pixel page bytes."""
    mono = img.convert("1")
    if mono.size != (width, height):
        mono = mono.resize((width, height))
    pages = height // 8
    buf = bytearray(width * pages)
    px = mono.load()
    if px is None:
        return buf
    for page in range(pages):
        y_base = page * 8
        row_offset = page * width
        for x in range(width):
            byte_val = 0
            for bit in range(8):
                if px[x, y_base + bit]:
                    byte_val |= 1 << bit
            buf[row_offset + x] = byte_val
    return buf


def scan_i2c_buses(mock: bool = False) -> list[dict[str, Any]]:
    """Scan available Linux /dev/i2c-* buses for connected I2C devices."""
    if mock:
        return [
            {
                "bus": 1,
                "device_path": "/dev/i2c-1",
                "devices": [
                    {"address": "0x3c", "decimal": 0x3C, "label": KNOWN_IRIV_I2C_DEVICES[0x3C], "is_oled": True, "in_use_by_kernel": False},
                    {"address": "0x48", "decimal": 0x48, "label": KNOWN_IRIV_I2C_DEVICES[0x48], "is_oled": False, "in_use_by_kernel": False},
                    {"address": "0x60", "decimal": 0x60, "label": KNOWN_IRIV_I2C_DEVICES[0x60], "is_oled": False, "in_use_by_kernel": False},
                ],
                "error": "",
            },
            {
                "bus": 10,
                "device_path": "/dev/i2c-10",
                "devices": [
                    {"address": "0x51", "decimal": 0x51, "label": KNOWN_IRIV_I2C_DEVICES[0x51], "is_oled": False, "in_use_by_kernel": True},
                ],
                "error": "",
            },
        ]

    bus_paths = sorted(
        glob.glob("/dev/i2c-*"),
        key=lambda p: int(p.rsplit("-", 1)[-1]) if p.rsplit("-", 1)[-1].isdigit() else 999,
    )
    results: list[dict[str, Any]] = []

    smbus_cls = None
    try:
        from smbus2 import SMBus  # type: ignore

        smbus_cls = SMBus
    except Exception:
        smbus_cls = None

    i2cdetect_bin = shutil.which("i2cdetect")

    for path_str in bus_paths:
        bus_path = Path(path_str)
        # Skip udev symlink aliases (e.g. /dev/i2c-6 -> i2c-10, /dev/i2c-11 -> i2c-0) to avoid duplicate buses
        try:
            if bus_path.is_symlink():
                continue
        except Exception:
            pass
        suffix = bus_path.name.replace("i2c-", "")
        if not suffix.isdigit():
            continue
        bus_num = int(suffix)

        # Skip HDMI DDC adapters (CM5 brcm,brcmstb-i2c / 107d508200.i2c / DesignWare / vc4-hdmi)
        if _is_hdmi_ddc_bus(bus_num):
            continue

        found_map: dict[int, bool] = {}
        err_msg = ""

        if i2cdetect_bin:
            try:
                proc = subprocess.run(
                    [i2cdetect_bin, "-y", str(bus_num)],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if proc.returncode == 0:
                    found_map.update(parse_i2cdetect_output(proc.stdout))
                else:
                    err_msg = proc.stderr.strip()
            except Exception as exc:
                err_msg = str(exc)
        elif smbus_cls is not None:
            try:
                with smbus_cls(bus_num) as bus:
                    for addr in range(0x03, 0x78):
                        try:
                            bus.read_byte(addr)
                            found_map[addr] = False
                        except OSError:
                            continue
            except Exception as exc:
                err_msg = str(exc)
        else:
            err_msg = "Neither i2cdetect nor smbus2 is available"

        # Merge kernel-bound sysfs I2C devices (/sys/bus/i2c/devices/{bus}-00{addr}/name)
        sysfs_devs = _read_sysfs_i2c_bus_devices(bus_num)
        for addr, sinfo in sysfs_devs.items():
            if addr not in found_map:
                found_map[addr] = bool(sinfo.get("in_use_by_kernel"))
            elif sinfo.get("in_use_by_kernel"):
                found_map[addr] = True

        devices = []
        for addr in sorted(found_map.keys()):
            sys_name = str((sysfs_devs.get(addr) or {}).get("name") or "")
            label = KNOWN_IRIV_I2C_DEVICES.get(addr) or sys_name or "Unknown I2C Device"
            devices.append(
                {
                    "address": f"0x{addr:02x}",
                    "decimal": addr,
                    "label": label,
                    "is_oled": addr in (0x3C, 0x3D),
                    "in_use_by_kernel": bool(found_map[addr]),
                }
            )
        results.append(
            {
                "bus": bus_num,
                "device_path": path_str,
                "devices": devices,
                "error": err_msg,
            }
        )

    return results


class BaseOledDriver(ABC):
    """Common interface for real I2C and simulated OLED displays."""

    def __init__(
        self,
        bus: int = 1,
        address: int = 0x3C,
        driver: str = "ssd1306",
        width: int = 128,
        height: int = 64,
        rotation: int = 0,
    ) -> None:
        self.bus_num = bus
        self.address = address
        self.driver_name = driver.lower()
        self.width = width
        self.height = height
        self.rotation = 180 if int(rotation) == 180 else 0
        self.power_on = True
        self.contrast = 200
        self.inverted = False
        self.is_ready = False
        self.last_error = ""
        self.frames_pushed = 0
        self._last_image: Image.Image = Image.new("1", (width, height), 0)

    def get_framebuffer(self) -> Image.Image:
        return self._last_image.copy()

    @abstractmethod
    def initialize(self) -> None:
        ...

    @abstractmethod
    def set_power(self, on: bool) -> None:
        ...

    @abstractmethod
    def set_contrast(self, value: int) -> None:
        ...

    @abstractmethod
    def set_invert(self, inverted: bool) -> None:
        ...

    @abstractmethod
    def display_image(self, img: Image.Image) -> None:
        ...

    def clear(self) -> None:
        blank = Image.new("1", (self.width, self.height), 0)
        self.display_image(blank)

    @abstractmethod
    def close(self) -> None:
        ...


class MockOledDriver(BaseOledDriver):
    """In-memory virtual OLED driver for Windows/macOS development and automated tests."""

    def initialize(self) -> None:
        self.is_ready = True
        self.last_error = ""

    def set_power(self, on: bool) -> None:
        self.power_on = bool(on)

    def set_contrast(self, value: int) -> None:
        self.contrast = max(0, min(255, int(value)))

    def set_invert(self, inverted: bool) -> None:
        self.inverted = bool(inverted)

    def display_image(self, img: Image.Image) -> None:
        mono = img.convert("1")
        if mono.size != (self.width, self.height):
            mono = mono.resize((self.width, self.height))
        self._last_image = mono.copy()
        self.frames_pushed += 1
        self.is_ready = True
        self.last_error = ""

    def close(self) -> None:
        self.is_ready = False


class I2cOledDriver(BaseOledDriver):
    """Pure-Python SSD1306 / SH1106 I2C OLED driver using smbus2."""

    _CONTROL_CMD = 0x00
    _CONTROL_DATA = 0x40
    _CHUNK_SIZE = 32  # Safe max payload per SMBus I2C block write

    def __init__(
        self,
        bus: int = 1,
        address: int = 0x3C,
        driver: str = "ssd1306",
        width: int = 128,
        height: int = 64,
        rotation: int = 0,
    ) -> None:
        super().__init__(bus=bus, address=address, driver=driver, width=width, height=height, rotation=rotation)
        self._smbus: Any = None

    def _open_bus(self) -> Any:
        if self._smbus is not None:
            return self._smbus
        from smbus2 import SMBus  # type: ignore

        self._smbus = SMBus(self.bus_num)
        return self._smbus

    def _write_cmds(self, cmds: list[int]) -> None:
        bus = self._open_bus()
        for i in range(0, len(cmds), self._CHUNK_SIZE):
            chunk = cmds[i : i + self._CHUNK_SIZE]
            bus.write_i2c_block_data(self.address, self._CONTROL_CMD, chunk)

    def _write_data(self, data: bytes | bytearray) -> None:
        bus = self._open_bus()
        for i in range(0, len(data), self._CHUNK_SIZE):
            chunk = list(data[i : i + self._CHUNK_SIZE])
            bus.write_i2c_block_data(self.address, self._CONTROL_DATA, chunk)

    def initialize(self) -> None:
        try:
            self._open_bus()
            if self.driver_name == "sh1106":
                init_seq = [
                    0xAE,  # Display OFF
                    0xD5, 0x80,  # Clock divide ratio / osc freq
                    0xA8, self.height - 1,  # Multiplex ratio
                    0xD3, 0x00,  # Display offset
                    0x40,  # Start line = 0
                    0xAD, 0x8B,  # Built-in DC-DC ON
                    0xA1,  # Segment remap
                    0xC8,  # COM output scan direction remapped
                    0xDA, 0x12 if self.height == 64 else 0x02,  # COM pins config
                    0x81, self.contrast,  # Contrast
                    0xD9, 0x22,  # Pre-charge period
                    0xDB, 0x35,  # VCOMH deselect level
                    0xA4,  # Display follows RAM
                    0xA7 if self.inverted else 0xA6,
                    0xAF if self.power_on else 0xAE,
                ]
            else:
                # SSD1306 standard init (128x64 or 128x32)
                init_seq = [
                    0xAE,  # Display OFF
                    0xD5, 0x80,  # Clock divide ratio / osc freq
                    0xA8, self.height - 1,  # Multiplex ratio (0x3F or 0x1F)
                    0xD3, 0x00,  # Display offset = 0
                    0x40,  # Start line = 0
                    0x8D, 0x14,  # Enable charge pump
                    0x20, 0x00,  # Horizontal addressing mode
                    0xA1,  # Segment remap (col 127 -> SEG0)
                    0xC8,  # COM scan direction remapped
                    0xDA, 0x12 if self.height == 64 else 0x02,  # COM pins
                    0x81, self.contrast,  # Contrast
                    0xD9, 0xF1,  # Pre-charge period
                    0xDB, 0x40,  # VCOMH deselect level
                    0xA4,  # Entire display resume from RAM
                    0xA7 if self.inverted else 0xA6,
                    0x2E,  # Deactivate scroll
                    0xAF if self.power_on else 0xAE,
                ]
            self._write_cmds(init_seq)
            self.is_ready = True
            self.last_error = ""
        except Exception as exc:
            self.is_ready = False
            self.last_error = f"I2C init failed (/dev/i2c-{self.bus_num} @ 0x{self.address:02x}): {exc}"
            self.close()
            raise

    def set_power(self, on: bool) -> None:
        self.power_on = bool(on)
        try:
            self._write_cmds([0xAF if self.power_on else 0xAE])
            self.last_error = ""
        except Exception as exc:
            self.is_ready = False
            self.last_error = f"I2C set_power failed: {exc}"

    def set_contrast(self, value: int) -> None:
        self.contrast = max(0, min(255, int(value)))
        try:
            self._write_cmds([0x81, self.contrast])
            self.last_error = ""
        except Exception as exc:
            self.is_ready = False
            self.last_error = f"I2C set_contrast failed: {exc}"

    def set_invert(self, inverted: bool) -> None:
        self.inverted = bool(inverted)
        try:
            self._write_cmds([0xA7 if self.inverted else 0xA6])
            self.last_error = ""
        except Exception as exc:
            self.is_ready = False
            self.last_error = f"I2C set_invert failed: {exc}"

    def display_image(self, img: Image.Image) -> None:
        mono = img.convert("1")
        if mono.size != (self.width, self.height):
            mono = mono.resize((self.width, self.height))
        self._last_image = mono.copy()

        hw_img = mono.rotate(180) if self.rotation == 180 else mono
        buf = pack_image_to_pages(hw_img, self.width, self.height)
        pages = self.height // 8

        try:
            if not self.is_ready:
                self.initialize()

            if self.driver_name == "sh1106":
                # SH1106 has 132-pixel internal RAM; 128px screen starts at column offset 2
                for page in range(pages):
                    self._write_cmds([0xB0 | page, 0x02, 0x10])
                    start = page * self.width
                    self._write_data(buf[start : start + self.width])
            else:
                # SSD1306 Horizontal Addressing Mode
                self._write_cmds(
                    [
                        0x21, 0x00, self.width - 1,  # Column range
                        0x22, 0x00, pages - 1,       # Page range
                    ]
                )
                self._write_data(buf)

            self.frames_pushed += 1
            self.is_ready = True
            self.last_error = ""
        except Exception as exc:
            self.is_ready = False
            self.last_error = f"I2C display frame failed: {exc}"
            self.close()

    def close(self) -> None:
        if self._smbus is not None:
            try:
                self._smbus.close()
            except Exception:
                pass
            self._smbus = None
        self.is_ready = False
