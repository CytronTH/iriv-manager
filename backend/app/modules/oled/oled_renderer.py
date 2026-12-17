"""1-bit OLED graphics renderer (System, Network, Cellular, Remote, Custom Text, QR, Logo, Alert)."""

from __future__ import annotations

import base64
import io
import textwrap
from pathlib import Path
from typing import Any

import qrcode
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

_FONT_CANDIDATES_MONO = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/lucon.ttf",
]

_FONT_CANDIDATES_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "C:/Windows/Fonts/consolab.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidates = _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_MONO
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _format_uptime(seconds: int) -> str:
    sec = max(0, int(seconds))
    days = sec // 86400
    hours = (sec % 86400) // 3600
    mins = (sec % 3600) // 60
    if days > 0:
        return f"{days}d{hours:02d}h"
    if hours > 0:
        return f"{hours}h{mins:02d}m"
    return f"{mins}m"


def _truncate(text: str, max_chars: int) -> str:
    s = str(text or "").strip()
    if len(s) <= max_chars:
        return s
    return s[: max(1, max_chars - 1)] + "."


def _rsrp_to_bars(rsrp: int | float | None, rssi: int | float | None = None) -> int:
    if rsrp is not None:
        val = float(rsrp)
        if val >= -80:
            return 5
        if val >= -90:
            return 4
        if val >= -100:
            return 3
        if val >= -110:
            return 2
        return 1 if val > -130 else 0
    if rssi is not None:
        val = float(rssi)
        if val >= -65:
            return 5
        if val >= -75:
            return 4
        if val >= -85:
            return 3
        if val >= -95:
            return 2
        return 1 if val > -110 else 0
    return 0


def _escape_wifi_qr(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace(":", "\\:")


def convert_image_to_1bit_png(
    raw_input: str | bytes,
    width: int = 128,
    height: int = 64,
    threshold: int = 128,
    dither: bool = False,
    invert: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Convert uploaded PNG/JPG/BMP/WebP bytes or base64 data URL into a 1-bit monochrome PNG (base64)."""
    if isinstance(raw_input, str):
        payload = raw_input.strip()
        if "," in payload and payload.lower().startswith("data:"):
            payload = payload.split(",", 1)[1]
        raw_bytes = base64.b64decode(payload)
    else:
        raw_bytes = raw_input

    if len(raw_bytes) > 3 * 1024 * 1024:
        raise ValueError("Uploaded image exceeds 3 MB limit")

    with Image.open(io.BytesIO(raw_bytes)) as src:
        orig_w, orig_h = src.size
        if src.mode in ("RGBA", "LA") or (src.mode == "P" and "transparency" in src.info):
            rgba = src.convert("RGBA")
            # Inspect average luminance of opaque pixels so dark logos get white bg and bright logos get black bg
            alpha = rgba.getchannel("A")
            gray_src = rgba.convert("L")
            gray_data = gray_src.get_flattened_data() if hasattr(gray_src, "get_flattened_data") else gray_src.getdata()
            alpha_data = alpha.get_flattened_data() if hasattr(alpha, "get_flattened_data") else alpha.getdata()
            opaque_vals = [g for g, a in zip(gray_data, alpha_data) if a > 32]
            avg_lum = (sum(opaque_vals) / len(opaque_vals)) if opaque_vals else 0.0
            bg_color = (255, 255, 255, 255) if avg_lum < 128 else (0, 0, 0, 255)
            bg = Image.new("RGBA", rgba.size, bg_color)
            composed = Image.alpha_composite(bg, rgba).convert("L")
            # If dark logo on white bg, invert so logo lights up white on dark OLED
            if avg_lum < 128:
                composed = ImageOps.invert(composed)
            gray = composed
        else:
            gray = src.convert("L")

    fitted = ImageOps.contain(gray, (width, height), method=Image.Resampling.LANCZOS)
    canvas = Image.new("L", (width, height), 0)
    offset_x = (width - fitted.width) // 2
    offset_y = (height - fitted.height) // 2
    canvas.paste(fitted, (offset_x, offset_y))

    if dither:
        mono = canvas.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    else:
        t = max(0, min(255, int(threshold)))
        mono = canvas.point(lambda p: 255 if p >= t else 0, mode="1")

    if invert:
        mono = ImageOps.invert(mono.convert("L")).convert("1")

    out_buf = io.BytesIO()
    mono.save(out_buf, format="PNG")
    b64_str = base64.b64encode(out_buf.getvalue()).decode("ascii")
    return b64_str, {"source_width": orig_w, "source_height": orig_h, "width": width, "height": height}


def image_to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("1").save(buf, format="PNG")
    return buf.getvalue()


def image_to_data_url(img: Image.Image) -> str:
    b64 = base64.b64encode(image_to_png_bytes(img)).decode("ascii")
    return f"data:image/png;base64,{b64}"


def apply_pixel_shift(img: Image.Image, dx: int, dy: int) -> Image.Image:
    if dx == 0 and dy == 0:
        return img
    shifted = ImageChops.offset(img, dx, dy)
    # Clear wrapped edges so pixels don't bleed across opposite sides
    draw = ImageDraw.Draw(shifted)
    w, h = shifted.size
    if dx > 0:
        draw.rectangle([0, 0, dx - 1, h - 1], fill=0)
    elif dx < 0:
        draw.rectangle([w + dx, 0, w - 1, h - 1], fill=0)
    if dy > 0:
        draw.rectangle([0, 0, w - 1, dy - 1], fill=0)
    elif dy < 0:
        draw.rectangle([0, h + dy, w - 1, h - 1], fill=0)
    return shifted


class OledRenderer:
    """Renders structured IRIV telemetry, QR codes, custom text, logos, and alerts to 1-bit PIL images."""

    def __init__(self) -> None:
        self._font_sm = _load_font(9, bold=False)
        self._font_md = _load_font(10, bold=False)
        self._font_bold = _load_font(10, bold=True)
        self._font_lg = _load_font(13, bold=True)

    def _new_canvas(self, width: int, height: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        img = Image.new("1", (width, height), 0)
        return img, ImageDraw.Draw(img)

    def _draw_header(
        self,
        draw: ImageDraw.ImageDraw,
        width: int,
        height: int,
        left_text: str,
        right_text: str = "",
        inverted: bool = False,
    ) -> int:
        """Draw top header band (16px on 128x64 to match dual-color yellow zone, 11px on 128x32)."""
        bar_h = 15 if height >= 64 else 11
        fg = 0 if inverted else 1
        if inverted:
            draw.rectangle([0, 0, width - 1, bar_h - 1], fill=1)
        else:
            draw.line([0, bar_h - 1, width - 1, bar_h - 1], fill=1)

        font = self._font_bold if height >= 64 else self._font_sm
        y_text = 2 if height >= 64 else 0
        draw.text((2, y_text), _truncate(left_text, 15 if right_text else 21), fill=fg, font=font)

        if right_text:
            rtxt = _truncate(right_text, 10)
            bbox = draw.textbbox((0, 0), rtxt, font=self._font_sm)
            tw = bbox[2] - bbox[0]
            draw.text((max(2, width - tw - 2), y_text + (1 if height >= 64 else 0)), rtxt, fill=fg, font=self._font_sm)
        return bar_h + 2

    def _draw_bar(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        w: int,
        h: int,
        pct: float,
    ) -> None:
        draw.rectangle([x, y, x + w, y + h], outline=1, fill=0)
        clamped = max(0.0, min(100.0, float(pct)))
        fill_w = int(((w - 2) * clamped) / 100.0)
        if fill_w > 0:
            draw.rectangle([x + 1, y + 1, x + 1 + fill_w, y + h - 1], fill=1)

    def _draw_signal_bars(self, draw: ImageDraw.ImageDraw, x_right: int, y_bottom: int, bars: int) -> None:
        # 5 vertical bars growing rightwards
        total_w = 5 * 4
        x0 = x_right - total_w
        for idx in range(5):
            bx = x0 + idx * 4
            bh = 2 + idx * 2
            by = y_bottom - bh
            if idx < bars:
                draw.rectangle([bx, by, bx + 2, y_bottom], fill=1)
            else:
                draw.rectangle([bx, by, bx + 2, y_bottom], outline=1, fill=0)

    def render_splash(self, width: int, height: int, logo_cfg: dict[str, Any] | None = None) -> Image.Image:
        if logo_cfg and logo_cfg.get("has_custom_logo") and logo_cfg.get("image_b64"):
            return self.render_logo(width, height, logo_cfg)

        img, draw = self._new_canvas(width, height)
        draw.rectangle([1, 1, width - 2, height - 2], outline=1)
        if height >= 64:
            draw.rectangle([4, 4, width - 5, 16], fill=1)
            draw.text((16, 5), "CYTRON IRIV", fill=0, font=self._font_bold)
            draw.text((16, 24), "IRIV MANAGER", fill=1, font=self._font_lg)
            draw.line([14, 42, width - 15, 42], fill=1)
            draw.text((22, 47), "OLED Controller", fill=1, font=self._font_sm)
        else:
            draw.text((12, 4), "IRIV MANAGER", fill=1, font=self._font_bold)
            draw.text((16, 18), "OLED Ready", fill=1, font=self._font_sm)
        return img

    def render_logo(self, width: int, height: int, logo_cfg: dict[str, Any] | None = None) -> Image.Image:
        if logo_cfg and logo_cfg.get("image_b64"):
            try:
                raw = base64.b64decode(logo_cfg["image_b64"])
                with Image.open(io.BytesIO(raw)) as loaded:
                    mono = loaded.convert("1")
                    if mono.size != (width, height):
                        mono = ImageOps.contain(mono.convert("L"), (width, height)).convert("1")
                        canvas = Image.new("1", (width, height), 0)
                        canvas.paste(mono, ((width - mono.width) // 2, (height - mono.height) // 2))
                        return canvas
                    return mono.copy()
            except Exception:
                pass
        return self.render_splash(width, height, None)

    def render_system(self, width: int, height: int, sys_info: dict[str, Any]) -> Image.Image:
        img, draw = self._new_canvas(width, height)
        hostname = str(sys_info.get("hostname") or "IRIV")
        uptime = _format_uptime(int(sys_info.get("system_uptime_seconds") or 0))
        y = self._draw_header(draw, width, height, hostname, f"UP {uptime}")

        cpu = float(sys_info.get("cpu_percent") or 0.0)
        mem = float(sys_info.get("memory_percent") or 0.0)
        disk = float(sys_info.get("disk_percent") or 0.0)
        temp = sys_info.get("temperature_c")
        temp_str = f"{temp:.1f}C" if temp is not None else "--C"

        if height >= 64:
            draw.text((2, y), f"CPU {cpu:4.1f}%", fill=1, font=self._font_sm)
            self._draw_bar(draw, 62, y + 2, 62, 7, cpu)

            draw.text((2, y + 12), f"RAM {mem:4.1f}%", fill=1, font=self._font_sm)
            self._draw_bar(draw, 62, y + 14, 62, 7, mem)

            draw.text((2, y + 24), f"DSK {disk:4.1f}%", fill=1, font=self._font_sm)
            self._draw_bar(draw, 62, y + 26, 62, 7, disk)

            draw.text((2, y + 36), f"TEMP: {temp_str}", fill=1, font=self._font_sm)
            mem_used = int(sys_info.get("memory_used_mb") or 0)
            mem_tot = int(sys_info.get("memory_total_mb") or 0)
            if mem_tot > 0:
                draw.text((68, y + 36), f"{mem_used}/{mem_tot}M", fill=1, font=self._font_sm)
        else:
            draw.text((2, y), f"CPU:{cpu:.0f}% RAM:{mem:.0f}%", fill=1, font=self._font_sm)
            draw.text((2, y + 10), f"TMP:{temp_str} DSK:{disk:.0f}%", fill=1, font=self._font_sm)
        return img

    def render_network(self, width: int, height: int, net_data: dict[str, Any]) -> Image.Image:
        img, draw = self._new_canvas(width, height)
        active_wan = str(net_data.get("active_wan") or "--")
        y = self._draw_header(draw, width, height, "NETWORK", f"WAN:{active_wan}")

        ifaces: list[dict[str, Any]] = net_data.get("interfaces") or []
        by_name = {str(i.get("name")): i for i in ifaces}
        wifi_cfg = net_data.get("wifi") or {}
        wifi_available = bool(net_data.get("wifi_available", True))

        rows: list[str] = []
        target_names = ("eth0", "eth1", "wlan0") if wifi_available else ("eth0", "eth1")
        for name in target_names:
            info = by_name.get(name)
            ip_val = (info.get("ipv4") if info else "") or "--"
            if name == "wlan0":
                wmode = str(wifi_cfg.get("mode") or "").upper()
                label = f"W({wmode[:2]})" if wmode else "wlan"
                rows.append(f"{label}:{ip_val}")
            else:
                rows.append(f"{name}:{ip_val}")

        # Include cellular IP on line 4 if space permits
        cell_ip = str(net_data.get("cellular_ip") or "")
        if cell_ip:
            rows.append(f"4G  :{cell_ip}")
        else:
            rows.append("4G  :disconnected")

        if height >= 64:
            for idx, line in enumerate(rows[:4]):
                draw.text((2, y + idx * 11), _truncate(line, 21), fill=1, font=self._font_sm)
        else:
            for idx, line in enumerate(rows[:2]):
                draw.text((2, y + idx * 10), _truncate(line, 21), fill=1, font=self._font_sm)
        return img

    def render_cellular(self, width: int, height: int, cell_data: dict[str, Any]) -> Image.Image:
        img, draw = self._new_canvas(width, height)
        state = str(cell_data.get("connection_state") or "OFFLINE")
        reg = cell_data.get("network_registration") or {}
        sig = cell_data.get("signal") or {}
        carrier = str(reg.get("operator") or "CELLULAR")
        bars = _rsrp_to_bars(sig.get("rsrp"), sig.get("rssi"))

        y = self._draw_header(draw, width, height, carrier, "")
        if height >= 64:
            self._draw_signal_bars(draw, width - 3, 12, bars)

        rat = str(sig.get("rat") or "--")
        band = str(sig.get("band") or "")
        rsrp = sig.get("rsrp")
        rsrp_txt = f"{rsrp}dBm" if rsrp is not None else "--dBm"
        ip_txt = str(cell_data.get("cellular_ip") or "--")
        wd_state = "WD:ON" if cell_data.get("watchdog_enabled") else "WD:OFF"

        if height >= 64:
            draw.text((2, y), f"STATE: {_truncate(state, 13)}", fill=1, font=self._font_sm)
            draw.text((2, y + 11), _truncate(f"{rat} {band} {rsrp_txt}", 21), fill=1, font=self._font_sm)
            draw.text((2, y + 22), _truncate(f"IP: {ip_txt}", 21), fill=1, font=self._font_sm)
            apn = str(cell_data.get("active_apn") or "--")
            draw.text((2, y + 34), _truncate(f"APN:{apn}", 13), fill=1, font=self._font_sm)
            draw.text((88, y + 34), wd_state, fill=1, font=self._font_sm)
        else:
            draw.text((2, y), _truncate(f"{state} {rsrp_txt}", 21), fill=1, font=self._font_sm)
            draw.text((2, y + 10), _truncate(f"IP:{ip_txt}", 21), fill=1, font=self._font_sm)
        return img

    def render_remote(self, width: int, height: int, remote_data: dict[str, Any]) -> Image.Image:
        img, draw = self._new_canvas(width, height)
        state = str(remote_data.get("state") or "stopped").upper()
        y = self._draw_header(draw, width, height, "REMOTE SUPP", state)

        public_url = str(remote_data.get("public_url") or "")
        host = public_url.replace("https://", "").replace("http://", "")
        rem_sec = int(remote_data.get("remaining_seconds") or 0)
        terms = int(remote_data.get("active_terminals") or 0)

        if height >= 64:
            if state == "RUNNING":
                ttl_txt = _format_uptime(rem_sec) if rem_sec > 0 else "NO LIMIT"
                draw.text((2, y), f"TUNNEL: ACTIVE", fill=1, font=self._font_sm)
                draw.text((2, y + 11), f"LEFT: {ttl_txt}  SSH:{terms}", fill=1, font=self._font_sm)
                for idx, chunk in enumerate(textwrap.wrap(host or "connecting...", width=20)[:2]):
                    draw.text((2, y + 23 + idx * 11), chunk, fill=1, font=self._font_sm)
            else:
                draw.text((2, y + 4), "Tunnel: STANDBY", fill=1, font=self._font_md)
                draw.text((2, y + 18), f"Web Terminals: {terms}", fill=1, font=self._font_sm)
                draw.text((2, y + 31), "Start via Web UI", fill=1, font=self._font_sm)
        else:
            draw.text((2, y), _truncate(host if state == "RUNNING" else "Tunnel Standby", 21), fill=1, font=self._font_sm)
            draw.text((2, y + 10), f"Terms:{terms}", fill=1, font=self._font_sm)
        return img

    def render_custom_text(self, width: int, height: int, custom_cfg: dict[str, Any]) -> Image.Image:
        img, draw = self._new_canvas(width, height)
        title = str(custom_cfg.get("title") or "Cytron IRIV")
        raw_lines = custom_cfg.get("lines") or []
        y = self._draw_header(draw, width, height, title)

        expanded: list[str] = []
        for line in raw_lines:
            txt = str(line or "").strip()
            if not txt:
                expanded.append("")
            else:
                expanded.extend(textwrap.wrap(txt, width=20) or [""])

        max_lines = 4 if height >= 64 else 2
        step = 11 if height >= 64 else 10
        for idx, line in enumerate(expanded[:max_lines]):
            draw.text((2, y + idx * step), _truncate(line, 21), fill=1, font=self._font_sm)
        return img

    def _render_qr_panel(
        self,
        width: int,
        height: int,
        payload: str,
        label: str,
        right_lines: list[str],
        empty_subline: str = "No QR payload ready",
        empty_hint: str = "",
    ) -> Image.Image:
        img, draw = self._new_canvas(width, height)
        if not payload:
            y = self._draw_header(draw, width, height, label or "QR CODE", "N/A")
            draw.text((2, y + 8), _truncate(empty_subline, 21), fill=1, font=self._font_sm)
            if empty_hint and height >= 64:
                draw.text((2, y + 20), _truncate(empty_hint, 21), fill=1, font=self._font_sm)
            return img

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=1,
            border=1,
        )
        qr.add_data(payload)
        qr.make(fit=True)
        matrix = qr.get_matrix()
        mat_size = len(matrix)

        # Use height - 2 (62px on 128x64) so QR v3 (31x31 incl. border) stays crisp integer 2x2 (62px)
        max_qr_px = max(16, height - 2)
        scale = max(1, max_qr_px // mat_size)
        qr_px = mat_size * scale

        qr_img = Image.new("1", (qr_px, qr_px), 1)  # White quiet zone
        qdraw = ImageDraw.Draw(qr_img)
        for r_idx, row in enumerate(matrix):
            for c_idx, val in enumerate(row):
                if val:
                    x0 = c_idx * scale
                    y0 = r_idx * scale
                    qdraw.rectangle([x0, y0, x0 + scale - 1, y0 + scale - 1], fill=0)

        if qr_px > max_qr_px:
            qr_img = qr_img.resize((max_qr_px, max_qr_px), resample=Image.Resampling.NEAREST)
            qr_px = max_qr_px

        y_off = max(0, (height - qr_px) // 2)
        img.paste(qr_img, (2, y_off))

        # Right panel text (yellow header y=1..13, blue content y=16..62 on 128x64)
        rx = qr_px + 5
        avail_w = width - rx - 1
        if avail_w >= 24:
            # Estimate character budget from actual font metrics
            try:
                char_w = max(5.0, float(draw.textlength("M", font=self._font_sm)))
            except Exception:
                char_w = 5.5
            chars = max(5, int(avail_w // char_w))
            hdr_chars = max(5, int(avail_w // max(5.5, char_w + 0.5)))

            draw.text((rx, 1 if height >= 64 else 0), _truncate(label, hdr_chars), fill=1, font=self._font_bold if height >= 64 else self._font_sm)
            sep_y = 13 if height >= 64 else 10
            draw.line([rx, sep_y, width - 2, sep_y], fill=1)

            max_lines = 4 if height >= 64 else 2
            y_start = 16 if height >= 64 else 12
            step_y = 11 if height >= 64 else 10
            for idx, ln in enumerate(right_lines[:max_lines]):
                draw.text((rx, y_start + idx * step_y), _truncate(ln, chars), fill=1, font=self._font_sm)

        return img

    @staticmethod
    def _resolve_ap_credentials(context: dict[str, Any]) -> tuple[bool, str, str, str]:
        """Return (ap_active, ssid, password, ap_ip) preferring live NM AP state over saved DB config."""
        wifi_available = bool(
            context.get("wifi_available", (context.get("network") or {}).get("wifi_available", True))
        )
        if not wifi_available:
            return False, "", "", ""

        live_ap = context.get("live_wifi_ap") or {}
        wifi = context.get("wifi") or {}
        iface_ips = context.get("webui_ips") or {}

        live_active = bool(live_ap.get("active"))
        cfg_is_ap = str(wifi.get("mode") or "").lower() == "ap"
        ap_active = live_active or cfg_is_ap

        ssid = str(live_ap.get("ssid") or wifi.get("ap_ssid") or "iriv").strip()
        pw = str(live_ap.get("password") if live_active else (wifi.get("ap_password") or ""))
        ap_ip = str(
            live_ap.get("ip")
            or iface_ips.get("wlan0")
            or (wifi.get("ap_dhcp") or {}).get("gateway_ip")
            or "10.42.0.1"
        )
        return ap_active, ssid, pw, ap_ip

    def render_wifi_ap(
        self,
        width: int,
        height: int,
        qr_cfg: dict[str, Any],
        context: dict[str, Any],
    ) -> Image.Image:
        wifi_available = bool(
            context.get("wifi_available", (context.get("network") or {}).get("wifi_available", True))
        )
        if not wifi_available:
            return self._render_qr_panel(
                width,
                height,
                payload="",
                label="Wi-Fi AP",
                right_lines=[],
                empty_subline="No Wi-Fi Hardware",
                empty_hint="Use Ethernet Web UI",
            )

        ap_active, ssid, pw, ap_ip = self._resolve_ap_credentials(context)
        if not ap_active:
            wmode = str((context.get("wifi") or {}).get("mode") or "off").upper()
            return self._render_qr_panel(
                width,
                height,
                payload="",
                label="Wi-Fi AP",
                right_lines=[],
                empty_subline=f"Wi-Fi Mode: {wmode}",
                empty_hint="Enable AP in Network",
            )

        show_pw = bool(qr_cfg.get("show_wifi_password", True))
        sec = "WPA" if pw else "nopass"
        payload = f"WIFI:T:{sec};S:{_escape_wifi_qr(ssid)};P:{_escape_wifi_qr(pw)};;"
        pw_txt = ("OPEN" if not pw else (pw if show_pw else "*" * min(8, len(pw))))

        # Build right-side lines: wrap long SSID (e.g. iriv-a99740e25be10a2b, 21 chars) cleanly without losing chars
        right_lines: list[str] = []
        if len(ssid) <= 9:
            right_lines.append(f"S:{ssid}")
            right_lines.append(f"P:{pw_txt}" if pw else "OPEN WiFi")
            right_lines.append(ap_ip)
            right_lines.append("1.Join WiFi")
        else:
            # Header already says "Wi-Fi AP", so use full width across 2 lines (22 chars) for long SSIDs
            right_lines.append(ssid[:11])
            right_lines.append(ssid[11:22])
            right_lines.append(f"P:{pw_txt}" if pw else "OPEN WiFi")
            right_lines.append(ap_ip)

        return self._render_qr_panel(
            width,
            height,
            payload=payload,
            label="Wi-Fi AP",
            right_lines=right_lines,
        )

    def render_qr(
        self,
        width: int,
        height: int,
        qr_cfg: dict[str, Any],
        context: dict[str, Any],
    ) -> Image.Image:
        source = str(qr_cfg.get("source") or "webui")
        if source == "wifi_ap":
            return self.render_wifi_ap(width, height, qr_cfg, context)

        label = str(qr_cfg.get("label") or "").strip()
        payload = ""
        right_lines: list[str] = []
        empty_subline = ""
        empty_hint = ""

        wifi_available = bool(
            context.get("wifi_available", (context.get("network") or {}).get("wifi_available", True))
        )

        if source == "webui":
            iface_sel = str(qr_cfg.get("webui_interface") or "auto")
            iface_ips = context.get("webui_ips") or {}
            ip = ""
            iface_tag = iface_sel
            resolved_iface = iface_sel
            if iface_sel == "auto" or (iface_sel == "wlan0" and not wifi_available):
                candidates = (
                    (("wlan0", "AP"), ("eth0", "eth0"), ("eth1", "eth1"), ("cellular", "4G"))
                    if wifi_available
                    else (("eth0", "eth0"), ("eth1", "eth1"), ("cellular", "4G"))
                )
                for cand, tag in candidates:
                    if iface_ips.get(cand):
                        ip = str(iface_ips[cand])
                        iface_tag = tag
                        resolved_iface = cand
                        break
            else:
                ip = str(iface_ips.get(iface_sel) or "")
                iface_tag = "AP" if iface_sel == "wlan0" else ("4G" if iface_sel == "cellular" else iface_sel)

            port = int(context.get("port") or 8080)
            if ip:
                payload = f"http://{ip}:{port}"
                label = label or f"Web ({iface_tag})"
                ap_active, ssid, pw, _ = self._resolve_ap_credentials(context)
                if resolved_iface == "wlan0" and ap_active:
                    show_pw = bool(qr_cfg.get("show_wifi_password", True))
                    pw_txt = ("OPEN" if not pw else (pw if show_pw else "*" * min(8, len(pw))))
                    right_lines = [
                        ip,
                        f"Port :{port}",
                        f"S:{ssid}",
                        f"P:{pw_txt}" if pw else "OPEN WiFi",
                    ]
                else:
                    right_lines = [
                        f"[{iface_tag}]",
                        ip,
                        f"Port :{port}",
                        "Scan Web UI",
                    ]
            else:
                payload = ""
                label = label or f"Web ({iface_tag})"
                empty_subline = f"No IP on {iface_sel}"
                empty_hint = "Check Interface IP"
        elif source == "remote":
            url = str((context.get("remote") or {}).get("public_url") or "")
            payload = url
            label = label or "Remote URL"
            if url:
                host = url.replace("https://", "").replace("http://", "")
                right_lines = ["Active", *textwrap.wrap(host, width=10)[:3]]
            else:
                empty_subline = "Tunnel Off"
                empty_hint = "Start Remote Tunnel"
        else:
            payload = str(qr_cfg.get("custom_content") or "").strip()
            label = label or "QR Code"
            right_lines = textwrap.wrap(payload, width=10)[:4]
            empty_subline = "No QR payload ready"

        return self._render_qr_panel(
            width,
            height,
            payload=payload,
            label=label,
            right_lines=right_lines,
            empty_subline=empty_subline,
            empty_hint=empty_hint,
        )

    def render_override(
        self,
        width: int,
        height: int,
        override: dict[str, Any],
        remaining_seconds: int | None,
    ) -> Image.Image:
        img, draw = self._new_canvas(width, height)
        priority = str(override.get("priority") or "normal")
        title = str(override.get("title") or ("ALERT" if priority == "alert" else "MESSAGE"))
        is_alert = priority == "alert"
        prefix = "! " if is_alert and not title.startswith("!") else ""
        ttl_txt = "ACK" if remaining_seconds is None else f"{max(0, remaining_seconds)}s"
        y = self._draw_header(draw, width, height, f"{prefix}{title}", ttl_txt, inverted=is_alert)

        if is_alert:
            draw.rectangle([0, 0, width - 1, height - 1], outline=1)

        lines = override.get("lines") or []
        expanded: list[str] = []
        for ln in lines:
            txt = str(ln or "").strip()
            if txt:
                expanded.extend(textwrap.wrap(txt, width=19))
        if not expanded:
            expanded = [""]

        show_ack_footer = bool(override.get("ack_hint")) and height >= 64
        max_lines = (3 if show_ack_footer else 4) if height >= 64 else 2
        step = 11 if height >= 64 else 10
        for idx, ln in enumerate(expanded[:max_lines]):
            draw.text((3, y + idx * step), _truncate(ln, 20), fill=1, font=self._font_sm)

        if show_ack_footer:
            draw.line([2, height - 12, width - 3, height - 12], fill=1)
            draw.text((16, height - 10), "[BTN] PRESS TO ACK", fill=1, font=self._font_sm)
        return img

    def render_test_pattern(self, width: int, height: int, driver: str, bus: int, addr: str) -> Image.Image:
        img, draw = self._new_canvas(width, height)
        draw.rectangle([0, 0, width - 1, height - 1], outline=1)
        draw.rectangle([2, 2, width - 3, height - 3], outline=1)
        # Corner markers
        for cx, cy in ((4, 4), (width - 9, 4), (4, height - 9), (width - 9, height - 9)):
            draw.rectangle([cx, cy, cx + 4, cy + 4], fill=1)
        if height >= 64:
            draw.text((18, 12), "OLED TEST OK", fill=1, font=self._font_bold)
            draw.text((18, 28), f"{driver.upper()} {width}x{height}", fill=1, font=self._font_sm)
            draw.text((18, 42), f"I2C-{bus} @ {addr}", fill=1, font=self._font_sm)
        else:
            draw.text((14, 5), f"TEST {driver.upper()}", fill=1, font=self._font_sm)
            draw.text((14, 17), f"I2C-{bus} {addr}", fill=1, font=self._font_sm)
        return img
