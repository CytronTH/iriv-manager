"""Config Backup / Restore & Clone Profile service (Sanitized Clone + AES-256-GCM Full Encrypted)."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.database import Database
from app.modules.system.system_service import SystemService
from app.version import APP_VERSION

BACKUP_FORMAT = "iriv-manager-backup"
BACKUP_SCHEMA_VERSION = 1
REDACTED_SENTINEL = "__REDACTED__"
_AAD = b"iriv-manager-backup-v1"

ALL_BACKUP_SECTIONS: tuple[str, ...] = (
    "apn_profiles",
    "board_network",
    "network",
    "watchdog",
    "oled",
    "alarm_rules",
    "notification_channels",
    "telemetry",
    "sms_remote",
    "services_config",
    "timezone",
)

SECRET_CONFIG_KEYS: set[str] = {
    "bot_token",
    "channel_access_token",
    "password",
    "smtp_password",
    "mqtt_password",
    "auth_header",
    "authorization",
    "secret",
    "token",
    "api_key",
    "pin",
}


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        passphrase.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )


def _encrypt_payload(payload: dict[str, Any], passphrase: str) -> dict[str, str]:
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    key = _derive_key(passphrase, salt)
    aes = AESGCM(key)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ct = aes.encrypt(nonce, raw, _AAD)
    return {
        "kdf": "scrypt",
        "salt_b64": base64.b64encode(salt).decode("ascii"),
        "nonce_b64": base64.b64encode(nonce).decode("ascii"),
        "ciphertext_b64": base64.b64encode(ct).decode("ascii"),
    }


def _decrypt_payload(bundle: dict[str, Any], passphrase: str) -> dict[str, Any]:
    if not passphrase:
        raise ValueError("Passphrase is required to decrypt this backup")
    try:
        salt = base64.b64decode(str(bundle["salt_b64"]).encode("ascii"))
        nonce = base64.b64decode(str(bundle["nonce_b64"]).encode("ascii"))
        ct = base64.b64decode(str(bundle["ciphertext_b64"]).encode("ascii"))
    except Exception as exc:
        raise ValueError("Backup encryption envelope is malformed") from exc

    key = _derive_key(passphrase, salt)
    aes = AESGCM(key)
    try:
        plain = aes.decrypt(nonce, ct, _AAD)
    except InvalidTag as exc:
        raise ValueError("Incorrect passphrase or tampered backup file") from exc

    try:
        data = json.loads(plain.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Decrypted payload must be a JSON object")
        return data
    except Exception as exc:
        raise ValueError("Corrupted JSON inside encrypted backup") from exc


def _sanitize_dict_secrets(obj: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for k, v in obj.items():
        kl = str(k).lower()
        if isinstance(v, dict):
            cleaned[k] = _sanitize_dict_secrets(v)
        elif (kl in SECRET_CONFIG_KEYS or kl.endswith("_token") or kl.endswith("_secret") or kl.endswith("_password")) and v:
            cleaned[k] = REDACTED_SENTINEL
        else:
            cleaned[k] = copy.deepcopy(v)
    return cleaned


def _merge_preserving_redacted(incoming: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
    """Replace incoming __REDACTED__ placeholders with existing values if available, else empty string."""
    prev = existing or {}
    out: dict[str, Any] = {}
    for k, v in incoming.items():
        if isinstance(v, dict):
            prev_sub = prev.get(k) if isinstance(prev.get(k), dict) else {}
            out[k] = _merge_preserving_redacted(v, prev_sub)
        elif v == REDACTED_SENTINEL:
            out[k] = prev.get(k, "")
        else:
            out[k] = copy.deepcopy(v)
    return out


class BackupService:
    """Handles sanitized Clone Profile exports, AES-256-GCM Full Encrypted Backups, diff previews, and safe restores."""

    def __init__(self, db: Database, system: SystemService) -> None:
        self.db = db
        self.system = system

    def _collect_sections(self, sections: list[str], *, clone_mode: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        omitted_fields: list[str] = []

        if "apn_profiles" in sections:
            profiles = []
            for p in self.db.list_profiles():
                item = copy.deepcopy(p)
                item.pop("id", None)
                item.pop("created_at", None)
                item.pop("updated_at", None)
                if clone_mode:
                    if item.get("static_pdp_ip"):
                        item["static_pdp_ip"] = ""
                        omitted_fields.append(f"apn_profiles[{item['name']}].static_pdp_ip")
                    if item.get("password"):
                        item["password"] = REDACTED_SENTINEL
                profiles.append(item)
            payload["apn_profiles"] = profiles

        if "board_network" in sections:
            bn = copy.deepcopy(self.db.get_setting("board_network", {}))
            if clone_mode:
                ifaces = bn.get("interfaces") or {}
                for if_name in ("eth0", "eth1"):
                    ic = ifaces.get(if_name)
                    if isinstance(ic, dict) and ic.get("mode") == "static" and ic.get("static_ip"):
                        ic["static_ip"] = ""
                        ic["gateway"] = ""
                        ic["mode"] = "dhcp_client"
                        omitted_fields.append(f"board_network.interfaces.{if_name}.static_ip")
                wifi = bn.get("wifi")
                if isinstance(wifi, dict):
                    if wifi.get("ap_password"):
                        wifi["ap_password"] = REDACTED_SENTINEL
                    if wifi.get("client_password"):
                        wifi["client_password"] = REDACTED_SENTINEL
                bn.pop("nodered_takeover", None)
            payload["board_network"] = bn

        if "network" in sections:
            net = copy.deepcopy(self.db.get_setting("network", {}))
            if clone_mode and net.get("ip_mode") == "static":
                net["ip_mode"] = "dhcp"
                net["static_ip"] = ""
                net["gateway"] = ""
                omitted_fields.append("network.static_ip")
            payload["network"] = net

        if "watchdog" in sections:
            payload["watchdog"] = copy.deepcopy(self.db.get_setting("watchdog", {}))

        if "oled" in sections:
            oled = copy.deepcopy(self.db.get_setting("oled", {}))
            if clone_mode:
                if isinstance(oled.get("push_api"), dict):
                    oled["push_api"]["api_key"] = ""
                    omitted_fields.append("oled.push_api.api_key")
                oled.pop("nodered_takeover", None)
            payload["oled"] = oled

        if "alarm_rules" in sections:
            rules = []
            for r in self.db.list_alarm_rules():
                item = copy.deepcopy(r)
                item.pop("id", None)
                item.pop("created_at", None)
                item.pop("updated_at", None)
                rules.append(item)
            payload["alarm_rules"] = rules

        if "notification_channels" in sections:
            channels = []
            for ch in self.db.list_notification_channels():
                item = copy.deepcopy(ch)
                item.pop("id", None)
                item.pop("created_at", None)
                item.pop("updated_at", None)
                if clone_mode and isinstance(item.get("config"), dict):
                    item["config"] = _sanitize_dict_secrets(item["config"])
                channels.append(item)
            payload["notification_channels"] = channels

        if "telemetry" in sections:
            payload["telemetry"] = copy.deepcopy(self.db.get_setting("telemetry", {}))

        if "sms_remote" in sections:
            sms = copy.deepcopy(self.db.get_setting("sms_remote", {}))
            if clone_mode and sms.get("pin"):
                sms["pin"] = REDACTED_SENTINEL
            payload["sms_remote"] = sms

        if "services_config" in sections:
            payload["services_config"] = copy.deepcopy(self.db.get_setting("services_config", {}))

        if "timezone" in sections:
            ti = self.system.get_time_and_identity()
            payload["timezone"] = {
                "timezone": ti.get("timezone", "UTC"),
                "ntp_enabled": bool(ti.get("ntp_enabled", True)),
            }

        if not clone_mode:
            # Full encrypted backup also preserves remote named-tunnel hint/token & updater settings
            remote_cfg = self.db.get_setting("remote", None)
            if remote_cfg is not None:
                payload["remote"] = copy.deepcopy(remote_cfg)
            updater_cfg = self.db.get_setting("updater", None)
            if updater_cfg is not None:
                payload["updater"] = copy.deepcopy(updater_cfg)
        else:
            omitted_fields.extend(["hostname", "users", "jwt_secret", "remote.named_tunnel_token"])

        payload["_meta_omitted_fields"] = sorted(set(omitted_fields))
        return payload

    def export_backup(
        self,
        *,
        mode: str = "clone",
        passphrase: str = "",
        include_sections: list[str] | None = None,
    ) -> dict[str, Any]:
        selected = [s for s in (include_sections or list(ALL_BACKUP_SECTIONS)) if s in ALL_BACKUP_SECTIONS]
        if not selected:
            selected = list(ALL_BACKUP_SECTIONS)

        clone_mode = mode == "clone"
        if not clone_mode and len(passphrase) < 8:
            raise ValueError("Full encrypted backup requires a passphrase of at least 8 characters")

        sys_info = self.system.get_system_info()
        payload = self._collect_sections(selected, clone_mode=clone_mode)
        omitted = payload.pop("_meta_omitted_fields", [])

        envelope: dict[str, Any] = {
            "format": BACKUP_FORMAT,
            "schema_version": BACKUP_SCHEMA_VERSION,
            "mode": "clone" if clone_mode else "full_encrypted",
            "encrypted": not clone_mode,
            "app_version": APP_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "source_board": {
                "board_sku": sys_info.get("board_sku", "Cytron IRIV"),
                "board_family": sys_info.get("board_family", "unknown"),
                "hostname": "" if clone_mode else sys_info.get("hostname", ""),
            },
            "sections": selected,
            "omitted_per_board_fields": omitted,
        }

        if clone_mode:
            envelope["data"] = payload
        else:
            envelope.update(_encrypt_payload(payload, passphrase))

        return envelope

    def _unpack_bundle(self, bundle: dict[str, Any], passphrase: str = "") -> tuple[dict[str, Any], dict[str, Any]]:
        if not isinstance(bundle, dict):
            raise ValueError("Backup bundle must be a JSON object")
        if bundle.get("format") != BACKUP_FORMAT:
            raise ValueError(f"Unsupported backup format: expected '{BACKUP_FORMAT}'")
        schema_ver = int(bundle.get("schema_version", 0))
        if schema_ver != BACKUP_SCHEMA_VERSION:
            raise ValueError(f"Unsupported backup schema version: {schema_ver}")

        encrypted = bool(bundle.get("encrypted", False)) or bundle.get("mode") == "full_encrypted"
        if encrypted:
            data = _decrypt_payload(bundle, passphrase)
        else:
            raw_data = bundle.get("data")
            if not isinstance(raw_data, dict):
                raise ValueError("Backup bundle is missing 'data' payload")
            data = raw_data
        return bundle, data

    def preview_restore(self, bundle: dict[str, Any], passphrase: str = "") -> dict[str, Any]:
        meta, data = self._unpack_bundle(bundle, passphrase)
        available_sections = [k for k in data.keys() if not k.startswith("_")]

        summary: dict[str, Any] = {}
        warnings: list[str] = []

        if "apn_profiles" in data:
            profs = data["apn_profiles"] if isinstance(data["apn_profiles"], list) else []
            redacted_cnt = sum(1 for p in profs if isinstance(p, dict) and p.get("password") == REDACTED_SENTINEL)
            summary["apn_profiles"] = {
                "incoming_count": len(profs),
                "current_count": len(self.db.list_profiles()),
                "redacted_secrets": redacted_cnt,
            }
            if redacted_cnt:
                warnings.append(f"{redacted_cnt} APN profile password(s) redacted (existing secrets preserved or blank).")

        if "alarm_rules" in data:
            rules = data["alarm_rules"] if isinstance(data["alarm_rules"], list) else []
            summary["alarm_rules"] = {
                "incoming_count": len(rules),
                "current_count": len(self.db.list_alarm_rules()),
            }

        if "notification_channels" in data:
            chs = data["notification_channels"] if isinstance(data["notification_channels"], list) else []
            redacted_chs = sum(
                1
                for c in chs
                if isinstance(c, dict)
                and REDACTED_SENTINEL in json.dumps(c.get("config") or {})
            )
            summary["notification_channels"] = {
                "incoming_count": len(chs),
                "current_count": len(self.db.list_notification_channels()),
                "redacted_secrets": redacted_chs,
            }
            if redacted_chs:
                warnings.append(
                    f"{redacted_chs} notification channel(s) have redacted tokens/passwords (re-enter after clone if new board)."
                )

        for key in ("board_network", "network", "watchdog", "oled", "telemetry", "sms_remote", "services_config", "timezone", "remote", "updater"):
            if key in data:
                summary[key] = {"present": True}

        if meta.get("mode") == "clone":
            warnings.append("Clone Profile mode: board hostname, admin password, OLED API key, and static IPs will NOT be overwritten.")

        return {
            "ok": True,
            "mode": meta.get("mode", "clone"),
            "encrypted": bool(meta.get("encrypted", False)),
            "app_version": meta.get("app_version", ""),
            "exported_at": meta.get("exported_at", ""),
            "source_board": meta.get("source_board", {}),
            "available_sections": available_sections,
            "summary": summary,
            "warnings": warnings,
        }

    def _create_pre_restore_snapshot(self) -> str:
        backup_dir = self.db.db_path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        snap_path = backup_dir / f"pre-restore-{ts}.db"
        if self.db.db_path.is_file():
            shutil.copy2(str(self.db.db_path), str(snap_path))
        # Keep latest 10 pre-restore snapshots
        snaps = sorted(backup_dir.glob("pre-restore-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in snaps[10:]:
            try:
                old.unlink()
            except Exception:
                pass
        return str(snap_path)

    def apply_restore(
        self,
        bundle: dict[str, Any],
        *,
        passphrase: str = "",
        sections: list[str] | None = None,
        actor: str = "admin",
    ) -> dict[str, Any]:
        meta, data = self._unpack_bundle(bundle, passphrase)
        target_sections = [
            s for s in (sections or list(data.keys()))
            if s in data and not s.startswith("_")
        ]
        if not target_sections:
            raise ValueError("No valid configuration sections selected for restore")

        snapshot_path = self._create_pre_restore_snapshot()
        applied: list[str] = []

        if "apn_profiles" in target_sections and isinstance(data["apn_profiles"], list):
            existing_by_name = {p["name"]: p for p in self.db.list_profiles()}
            restored_profiles = []
            for p in data["apn_profiles"]:
                if not isinstance(p, dict) or not p.get("name") or not p.get("apn"):
                    continue
                item = _merge_preserving_redacted(p, existing_by_name.get(p["name"]))
                restored_profiles.append(item)
            if restored_profiles:
                self.db.replace_apn_profiles(restored_profiles)
                applied.append("apn_profiles")

        if "board_network" in target_sections and isinstance(data["board_network"], dict):
            existing_bn = self.db.get_setting("board_network", {})
            merged_bn = _merge_preserving_redacted(data["board_network"], existing_bn)
            if "nodered_takeover" not in merged_bn and isinstance(existing_bn, dict) and "nodered_takeover" in existing_bn:
                merged_bn["nodered_takeover"] = existing_bn["nodered_takeover"]
            self.db.set_setting("board_network", merged_bn)
            applied.append("board_network")

        if "network" in target_sections and isinstance(data["network"], dict):
            self.db.set_setting("network", data["network"])
            applied.append("network")

        if "watchdog" in target_sections and isinstance(data["watchdog"], dict):
            self.db.set_setting("watchdog", data["watchdog"])
            applied.append("watchdog")

        if "oled" in target_sections and isinstance(data["oled"], dict):
            existing_oled = self.db.get_setting("oled", {})
            incoming_oled = copy.deepcopy(data["oled"])
            # Preserve existing OLED API key if clone mode left it empty
            if isinstance(incoming_oled.get("push_api"), dict) and not incoming_oled["push_api"].get("api_key"):
                existing_key = (existing_oled.get("push_api") or {}).get("api_key")
                if existing_key:
                    incoming_oled["push_api"]["api_key"] = existing_key
            if "nodered_takeover" not in incoming_oled and "nodered_takeover" in existing_oled:
                incoming_oled["nodered_takeover"] = existing_oled["nodered_takeover"]
            self.db.set_setting("oled", incoming_oled)
            applied.append("oled")

        if "alarm_rules" in target_sections and isinstance(data["alarm_rules"], list):
            valid_rules = [r for r in data["alarm_rules"] if isinstance(r, dict) and r.get("name") and r.get("metric")]
            if valid_rules:
                self.db.replace_alarm_rules(valid_rules)
                applied.append("alarm_rules")

        if "notification_channels" in target_sections and isinstance(data["notification_channels"], list):
            existing_by_name = {c["name"]: c for c in self.db.list_notification_channels()}
            restored_channels = []
            for ch in data["notification_channels"]:
                if not isinstance(ch, dict) or not ch.get("name") or not ch.get("channel_type"):
                    continue
                prev = existing_by_name.get(ch["name"])
                item = copy.deepcopy(ch)
                item["config"] = _merge_preserving_redacted(
                    ch.get("config") or {},
                    (prev or {}).get("config") if isinstance(prev, dict) else {},
                )
                restored_channels.append(item)
            self.db.replace_notification_channels(restored_channels)
            applied.append("notification_channels")

        if "telemetry" in target_sections and isinstance(data["telemetry"], dict):
            self.db.set_setting("telemetry", data["telemetry"])
            applied.append("telemetry")

        if "sms_remote" in target_sections and isinstance(data["sms_remote"], dict):
            existing_sms = self.db.get_setting("sms_remote", {})
            self.db.set_setting("sms_remote", _merge_preserving_redacted(data["sms_remote"], existing_sms))
            applied.append("sms_remote")

        if "services_config" in target_sections and isinstance(data["services_config"], dict):
            self.db.set_setting("services_config", data["services_config"])
            applied.append("services_config")

        if "remote" in target_sections and isinstance(data["remote"], dict):
            self.db.set_setting("remote", data["remote"])
            applied.append("remote")

        if "updater" in target_sections and isinstance(data["updater"], dict):
            self.db.set_setting("updater", data["updater"])
            applied.append("updater")

        if "timezone" in target_sections and isinstance(data["timezone"], dict):
            tz = str(data["timezone"].get("timezone") or "").strip()
            ntp = bool(data["timezone"].get("ntp_enabled", True))
            if tz:
                self.system.set_time_config(timezone_name=tz, ntp_enabled=ntp)
                applied.append("timezone")

        self.db.add_log(
            "INFO",
            "BACKUP",
            f"Restored configuration ({meta.get('mode', 'clone')}) by {actor}: {', '.join(applied)}",
            {"applied_sections": applied, "pre_restore_snapshot": snapshot_path},
        )
        return {
            "ok": True,
            "message": f"Restored {len(applied)} section(s) successfully",
            "applied_sections": applied,
            "pre_restore_snapshot": snapshot_path,
        }
