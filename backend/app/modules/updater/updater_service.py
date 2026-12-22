"""Web-based Auto-Updater service with GitHub Release/Branch checking, detached systemd execution, and Mock Mode."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.database import DEFAULT_UPDATER_CONFIG, Database, utc_now_iso
from app.version import APP_VERSION, DEFAULT_BRANCH, DEFAULT_GITHUB_REPO, get_build_info

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,80}$")
_BACKUP_ID_RE = re.compile(r"^[a-zA-Z0-9._-]+$")
_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+]([0-9A-Za-z.-]+))?$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def parse_semver(version: str) -> tuple[int, int, int, int, str] | None:
    """Parse SemVer string into sortable tuple. Stable releases sort higher than pre-releases."""
    m = _SEMVER_RE.match(version.strip())
    if not m:
        return None
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    prerelease = m.group(4) or ""
    # 1 = stable release, 0 = pre-release
    stability = 0 if prerelease else 1
    return (major, minor, patch, stability, prerelease)


def is_newer_version(current: str, candidate: str) -> bool:
    """Return True if candidate version is strictly newer than current version."""
    cur_parsed = parse_semver(current)
    cand_parsed = parse_semver(candidate)
    if cur_parsed is not None and cand_parsed is not None:
        return cand_parsed > cur_parsed
    c1 = current.strip().lstrip("v")
    c2 = candidate.strip().lstrip("v")
    return bool(c2) and c2 != c1


def normalize_repo(repo: str) -> str:
    cleaned = repo.strip()
    if cleaned.startswith("https://github.com/"):
        cleaned = cleaned[len("https://github.com/") :]
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    cleaned = cleaned.strip("/")
    if not _REPO_RE.match(cleaned):
        raise ValueError("GitHub repository must be in 'owner/repo' format")
    return cleaned


def _parse_sha256sums(text: str, filename: str) -> str:
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            digest = parts[0].strip()
            name = parts[-1].lstrip("*").strip()
            if name == filename and re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                return digest.lower()
    return ""


class UpdaterService:
    """Manages version checks, scheduled auto-updates, detached Linux update execution, and rollback."""

    def __init__(
        self,
        db: Database,
        mode: str = "mock",
        install_dir: Path | None = None,
        state_dir: Path | None = None,
        build_info_path: Path | None = None,
        mock_step_delay: float = 0.55,
    ) -> None:
        self.db = db
        self.mode = mode
        self.install_dir = install_dir or Path("/opt/iriv-manager")
        self.state_dir = state_dir or Path("/var/lib/iriv-manager")
        self.build_info_path = build_info_path
        self.mock_step_delay = mock_step_delay

        self._scheduler_task: asyncio.Task[None] | None = None
        self._mock_job_task: asyncio.Task[None] | None = None
        self._check_lock = asyncio.Lock()

        # Cached check metadata
        self._last_check_at: str | None = None
        self._last_check_monotonic: float = 0.0
        self._last_check_error: str = ""
        self._check_note: str = ""
        self._etag: str = ""
        self._latest_info: dict[str, Any] | None = None
        self._update_available: bool = False
        self._last_auto_attempt_key: str = ""

        # Mock-mode runtime state (simulates upgrades & rollbacks on Windows/macOS)
        self._mock_current_version: str = APP_VERSION
        self._mock_current_commit: str = "7f3a91c2b4e8d10567a9f21c8e4d3b2a1f098765"
        self._mock_installed_at: str = utc_now_iso()
        self._mock_backups: list[dict[str, Any]] = [
            {
                "id": "20261215T080000Z-1.0.0",
                "version": "1.0.0",
                "commit_sha": "4c8e12a9f0b123456789abcdef0123456789abcd",
                "commit_short": "4c8e12a",
                "created_at": "2026-12-15T08:00:00Z",
                "before_updating_to": APP_VERSION,
            }
        ]
        self._mock_job: dict[str, Any] = self._idle_job()
        self._mock_logs: list[str] = [
            "[Simulator] IRIV Manager Auto-Updater initialized in Mock Mode.",
        ]

    @staticmethod
    def _idle_job() -> dict[str, Any]:
        return {
            "action": "none",
            "state": "idle",
            "phase": "idle",
            "progress": 0,
            "message": "",
            "error": "",
            "from_version": "",
            "to_version": "",
            "channel": "",
            "target": "",
            "backup_id": "",
            "started_at": None,
            "finished_at": None,
        }

    # ── Configuration ──────────────────────────────────────────────────────────
    def get_config(self) -> dict[str, Any]:
        saved = self.db.get_setting("updater", {})
        merged = dict(DEFAULT_UPDATER_CONFIG)
        if isinstance(saved, dict):
            merged.update(saved)
        return merged

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        cfg = self.get_config()
        channel_or_repo_changed = False

        if "github_repo" in updates and updates["github_repo"] is not None:
            repo = normalize_repo(str(updates["github_repo"]))
            if repo != cfg.get("github_repo"):
                channel_or_repo_changed = True
            cfg["github_repo"] = repo

        if "branch" in updates and updates["branch"] is not None:
            branch = str(updates["branch"]).strip()
            if not _BRANCH_RE.match(branch):
                raise ValueError("Invalid git branch name")
            if branch != cfg.get("branch"):
                channel_or_repo_changed = True
            cfg["branch"] = branch

        if "channel" in updates and updates["channel"] is not None:
            channel = str(updates["channel"]).strip().lower()
            if channel not in ("release", "branch"):
                raise ValueError("Channel must be 'release' or 'branch'")
            if channel != cfg.get("channel"):
                channel_or_repo_changed = True
            cfg["channel"] = channel

        if "maintenance_window" in updates and updates["maintenance_window"] is not None:
            mw = str(updates["maintenance_window"]).strip()
            if not _HHMM_RE.match(mw):
                raise ValueError("Maintenance window must be in HH:MM 24-hour format")
            cfg["maintenance_window"] = mw

        for key in ("enabled", "check_interval_hours", "auto_install"):
            if key in updates and updates[key] is not None:
                cfg[key] = updates[key]

        self.db.set_setting("updater", cfg)
        if channel_or_repo_changed:
            self._etag = ""
            self._latest_info = None
            self._update_available = False
            self._check_note = ""

        self.db.add_log(
            "INFO",
            "UPDATER",
            f"Updated auto-update configuration (channel={cfg['channel']}, auto_install={cfg['auto_install']})",
            details=cfg,
        )
        return cfg

    # ── Current Version & Backups ──────────────────────────────────────────────
    def get_current_info(self) -> dict[str, Any]:
        if self.mode == "mock":
            return {
                "version": self._mock_current_version,
                "commit_sha": self._mock_current_commit,
                "commit_short": self._mock_current_commit[:7],
                "branch": self.get_config().get("branch", DEFAULT_BRANCH),
                "channel": self.get_config().get("channel", "release"),
                "repo": self.get_config().get("github_repo", DEFAULT_GITHUB_REPO),
                "installed_at": self._mock_installed_at,
                "updated_via": "mock-simulator",
            }
        return get_build_info(self.build_info_path)

    def _status_file(self) -> Path:
        return self.state_dir / "update-status.json"

    def _log_file(self) -> Path:
        return self.state_dir / "update.log"

    def _backups_dir(self) -> Path:
        return self.install_dir / "backups"

    def _update_script_path(self) -> Path:
        installed = self.install_dir / "deploy" / "update.sh"
        if installed.is_file():
            return installed
        repo_local = Path(__file__).resolve().parents[4] / "deploy" / "update.sh"
        return repo_local

    def get_job_status(self) -> dict[str, Any]:
        if self.mode == "mock":
            return dict(self._mock_job)
        status_path = self._status_file()
        if not status_path.is_file():
            return self._idle_job()
        try:
            raw = json.loads(status_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base = self._idle_job()
                base.update(raw)
                return base
        except Exception:
            pass
        return self._idle_job()

    def is_job_running(self) -> bool:
        return self.get_job_status().get("state") == "running"

    def list_backups(self) -> list[dict[str, Any]]:
        if self.mode == "mock":
            return list(self._mock_backups)

        bdir = self._backups_dir()
        if not bdir.is_dir():
            return []

        items: list[dict[str, Any]] = []
        for entry in sorted(bdir.iterdir(), key=lambda p: p.name, reverse=True):
            if not entry.is_dir():
                continue
            if not (entry / "backend" / "app" / "main.py").is_file():
                continue
            meta_file = entry / "metadata.json"
            meta: dict[str, Any] = {
                "id": entry.name,
                "version": "unknown",
                "commit_sha": "",
                "created_at": None,
                "before_updating_to": "",
            }
            if meta_file.is_file():
                try:
                    loaded = json.loads(meta_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        meta.update(loaded)
                except Exception:
                    pass
            sha = str(meta.get("commit_sha") or "")
            meta["id"] = entry.name
            meta["commit_short"] = sha[:7] if sha else ""
            meta["has_db_backup"] = (entry / "iriv_manager.db").is_file()
            items.append(meta)
        return items

    def get_logs(self, tail: int = 200) -> list[str]:
        tail = max(10, min(1000, tail))
        if self.mode == "mock":
            return self._mock_logs[-tail:]
        lf = self._log_file()
        if not lf.is_file():
            return []
        try:
            lines = lf.read_text(encoding="utf-8", errors="replace").splitlines()
            return lines[-tail:]
        except Exception:
            return []

    def get_status(self) -> dict[str, Any]:
        cfg = self.get_config()
        current = self.get_current_info()
        job = self.get_job_status()
        script_path = self._update_script_path()
        systemd_run_available = True if self.mode == "mock" else bool(shutil.which("systemd-run"))

        return {
            "mode": self.mode,
            "current": current,
            "config": cfg,
            "update_available": self._update_available,
            "latest": self._latest_info,
            "last_check_at": self._last_check_at,
            "last_check_error": self._last_check_error,
            "check_note": self._check_note,
            "job": job,
            "backups": self.list_backups(),
            "updater_ready": True if self.mode == "mock" else (script_path.is_file() and systemd_run_available),
            "systemd_run_available": systemd_run_available,
            "update_script_path": str(script_path),
            "scheduler_running": bool(self._scheduler_task and not self._scheduler_task.done()),
        }

    # ── Checking for Updates ───────────────────────────────────────────────────
    async def check_for_updates(self, force: bool = False) -> dict[str, Any]:
        async with self._check_lock:
            cfg = self.get_config()
            if self.mode == "mock":
                return self._check_mock(cfg)
            return await self._check_github(cfg, force=force)

    def _check_mock(self, cfg: dict[str, Any]) -> dict[str, Any]:
        channel = cfg.get("channel", "release")
        branch = cfg.get("branch", DEFAULT_BRANCH)
        repo = cfg.get("github_repo", DEFAULT_GITHUB_REPO)
        self._last_check_at = utc_now_iso()
        self._last_check_monotonic = time.monotonic()
        self._last_check_error = ""
        self._check_note = ""

        if channel == "release":
            target_ver = "1.3.0"
            target_tag = f"v{target_ver}"
            available = is_newer_version(self._mock_current_version, target_ver)
            self._latest_info = {
                "channel": "release",
                "version": target_ver,
                "tag": target_tag,
                "target": target_tag,
                "commit_sha": "e91f4d2c8a7b6054321fedcba9876543210abcde",
                "commit_short": "e91f4d2",
                "published_at": "2026-12-22T04:00:00Z",
                "release_notes": (
                    "### IRIV Manager v1.3.0 (Simulated Release)\n"
                    "- Added Board-Aware Hardware Commissioning (DI/DO, ADC, RS485/Modbus, PWM, Hailo)\n"
                    "- Improved 4G LTE Watchdog & Unified Notification reliability\n"
                    "- Minor UI enhancements and Thai/English translation polish"
                ),
                "html_url": f"https://github.com/{repo}/releases/tag/{target_tag}",
                "tarball_url": f"https://github.com/{repo}/archive/refs/tags/{target_tag}.tar.gz",
                "sha256": "",
            }
            self._update_available = available
        else:
            latest_sha = "e91f4d2c8a7b6054321fedcba9876543210abcde"
            available = self._mock_current_commit != latest_sha
            self._latest_info = {
                "channel": "branch",
                "version": "1.3.0",
                "tag": branch,
                "target": branch,
                "commit_sha": latest_sha,
                "commit_short": latest_sha[:7],
                "published_at": "2026-12-17T04:15:00Z",
                "release_notes": f"[{branch}] feat: web auto-updater with backup & rollback (simulated commit)",
                "html_url": f"https://github.com/{repo}/commit/{latest_sha}",
                "tarball_url": f"https://github.com/{repo}/archive/refs/heads/{branch}.tar.gz",
                "sha256": "",
            }
            self._update_available = available

        self._mock_logs.append(
            f"[Simulator] Checked updates (channel={channel}): update_available={self._update_available}"
        )
        return self.get_status()

    async def _check_github(self, cfg: dict[str, Any], force: bool = False) -> dict[str, Any]:
        repo = cfg.get("github_repo", DEFAULT_GITHUB_REPO)
        channel = cfg.get("channel", "release")
        branch = cfg.get("branch", DEFAULT_BRANCH)
        current = self.get_current_info()

        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"IRIV-Manager/{APP_VERSION}",
        }
        if self._etag and not force and self._latest_info is not None:
            headers["If-None-Match"] = self._etag

        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                if channel == "release":
                    url = f"https://api.github.com/repos/{repo}/releases/latest"
                    resp = await client.get(url, headers=headers)
                    if resp.status_code == 304 and self._latest_info is not None:
                        self._last_check_at = utc_now_iso()
                        self._last_check_monotonic = time.monotonic()
                        self._last_check_error = ""
                        return self.get_status()
                    if resp.status_code == 404:
                        self._last_check_at = utc_now_iso()
                        self._last_check_monotonic = time.monotonic()
                        self._last_check_error = ""
                        self._latest_info = None
                        self._update_available = False
                        self._check_note = (
                            "No GitHub Releases published yet for this repository. "
                            "Publish a release tag (e.g. v1.2.0) or switch channel to 'Main Branch'."
                        )
                        return self.get_status()
                    resp.raise_for_status()
                    data = resp.json()
                    if resp.headers.get("ETag"):
                        self._etag = resp.headers["ETag"]

                    tag = str(data.get("tag_name") or "").strip()
                    ver = tag.lstrip("v") or tag
                    assets = data.get("assets") or []
                    tarball_url = f"https://github.com/{repo}/archive/refs/tags/{tag}.tar.gz"
                    expected_sha = ""

                    tar_asset_name = ""
                    sums_url = ""
                    for asset in assets:
                        aname = str(asset.get("name") or "")
                        dl = str(asset.get("browser_download_url") or "")
                        if aname.startswith("iriv-manager-") and aname.endswith(".tar.gz") and dl:
                            tarball_url = dl
                            tar_asset_name = aname
                        elif aname in ("SHA256SUMS", "SHA256SUMS.txt") and dl:
                            sums_url = dl

                    if tar_asset_name and sums_url:
                        try:
                            sresp = await client.get(sums_url, headers={"User-Agent": headers["User-Agent"]})
                            if sresp.status_code == 200:
                                expected_sha = _parse_sha256sums(sresp.text, tar_asset_name)
                        except Exception:
                            pass

                    self._latest_info = {
                        "channel": "release",
                        "version": ver,
                        "tag": tag,
                        "target": tag,
                        "commit_sha": str(data.get("target_commitish") or ""),
                        "commit_short": str(data.get("target_commitish") or "")[:7],
                        "published_at": data.get("published_at") or data.get("created_at"),
                        "release_notes": str(data.get("body") or "").strip(),
                        "html_url": str(data.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}"),
                        "tarball_url": tarball_url,
                        "sha256": expected_sha,
                    }
                    self._update_available = is_newer_version(current["version"], ver)
                    self._check_note = ""
                else:
                    url = f"https://api.github.com/repos/{repo}/commits/{branch}"
                    resp = await client.get(url, headers=headers)
                    if resp.status_code == 304 and self._latest_info is not None:
                        self._last_check_at = utc_now_iso()
                        self._last_check_monotonic = time.monotonic()
                        self._last_check_error = ""
                        return self.get_status()
                    resp.raise_for_status()
                    data = resp.json()
                    if resp.headers.get("ETag"):
                        self._etag = resp.headers["ETag"]

                    sha = str(data.get("sha") or "").strip()
                    commit_obj = data.get("commit") or {}
                    message = str(commit_obj.get("message") or "").strip()
                    author_info = commit_obj.get("committer") or commit_obj.get("author") or {}
                    published_at = author_info.get("date")
                    author_name = author_info.get("name") or ""
                    notes = f"{message}\n\n({author_name})" if author_name else message

                    self._latest_info = {
                        "channel": "branch",
                        "version": f"{branch}@{sha[:7]}" if sha else branch,
                        "tag": branch,
                        "target": branch,
                        "commit_sha": sha,
                        "commit_short": sha[:7],
                        "published_at": published_at,
                        "release_notes": notes,
                        "html_url": str(data.get("html_url") or f"https://github.com/{repo}/commit/{sha}"),
                        "tarball_url": f"https://github.com/{repo}/archive/refs/heads/{branch}.tar.gz",
                        "sha256": "",
                    }
                    local_sha = str(current.get("commit_sha") or "").strip()
                    self._update_available = bool(sha) and (not local_sha or local_sha != sha)
                    self._check_note = ""

            self._last_check_at = utc_now_iso()
            self._last_check_monotonic = time.monotonic()
            self._last_check_error = ""
            if self._update_available and self._latest_info:
                self.db.add_log(
                    "INFO",
                    "UPDATER",
                    f"Update available: {self._latest_info['version']} (channel={channel})",
                    details={"target": self._latest_info["target"], "commit": self._latest_info["commit_short"]},
                )
        except Exception as exc:
            self._last_check_at = utc_now_iso()
            self._last_check_monotonic = time.monotonic()
            self._last_check_error = f"Failed to check GitHub updates: {exc}"
            self.db.add_log("WARN", "UPDATER", self._last_check_error)

        return self.get_status()

    # ── Apply Update & Rollback ────────────────────────────────────────────────
    async def apply_update(self, force: bool = False, triggered_by: str = "admin") -> dict[str, Any]:
        if self.is_job_running():
            raise RuntimeError("An update or rollback operation is already in progress.")

        if self._latest_info is None:
            await self.check_for_updates(force=True)

        if self._latest_info is None:
            raise ValueError(self._last_check_error or self._check_note or "No update information available.")

        if not self._update_available and not force:
            raise ValueError("IRIV Manager is already up to date.")

        cfg = self.get_config()
        target_info = dict(self._latest_info)

        if self.mode == "mock":
            self._start_mock_update(target_info, triggered_by=triggered_by)
            return self.get_status()

        script = self._update_script_path()
        if not script.is_file():
            raise RuntimeError(f"Updater script not found at {script}. Please run deploy/install.sh once.")
        if not shutil.which("systemd-run"):
            raise RuntimeError("systemd-run is not available on this host.")

        unit_name = f"iriv-manager-updater-{int(time.time())}"
        cmd = [
            "systemd-run",
            f"--unit={unit_name}",
            "--collect",
            "--description=IRIV Manager Detached Auto-Updater",
            "/bin/bash",
            str(script),
            "--channel",
            str(target_info.get("channel") or cfg.get("channel", "release")),
            "--target",
            str(target_info.get("target") or cfg.get("branch", DEFAULT_BRANCH)),
            "--repo",
            str(cfg.get("github_repo", DEFAULT_GITHUB_REPO)),
            "--tarball-url",
            str(target_info.get("tarball_url") or ""),
            "--commit-sha",
            str(target_info.get("commit_sha") or ""),
            "--to-version",
            str(target_info.get("version") or ""),
        ]
        if target_info.get("sha256"):
            cmd.extend(["--sha256", str(target_info["sha256"])])

        # Write immediate starting status so UI polls smoothly before systemd unit writes first line
        self._write_initial_status(
            action="update",
            from_version=self.get_current_info()["version"],
            to_version=str(target_info.get("version") or ""),
            channel=str(target_info.get("channel") or ""),
            target=str(target_info.get("target") or ""),
            message="Launching detached updater service...",
        )

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "Failed to launch systemd-run updater").strip()
            self._write_failed_status("update", err)
            raise RuntimeError(err)

        self.db.add_log(
            "INFO",
            "UPDATER",
            f"Started update to {target_info.get('version')} (triggered_by={triggered_by}, unit={unit_name})",
            details={"unit": unit_name, "target": target_info.get("target")},
        )
        return self.get_status()

    async def rollback(self, backup_id: str, restore_db: bool = False) -> dict[str, Any]:
        if self.is_job_running():
            raise RuntimeError("An update or rollback operation is already in progress.")

        bid = backup_id.strip()
        if not _BACKUP_ID_RE.match(bid):
            raise ValueError("Invalid backup ID.")

        backups = self.list_backups()
        chosen = next((b for b in backups if b["id"] == bid), None)
        if chosen is None:
            raise ValueError(f"Backup '{bid}' not found.")

        if self.mode == "mock":
            self._start_mock_rollback(chosen)
            return self.get_status()

        script = self._update_script_path()
        if not script.is_file():
            raise RuntimeError(f"Updater script not found at {script}.")
        if not shutil.which("systemd-run"):
            raise RuntimeError("systemd-run is not available on this host.")

        unit_name = f"iriv-manager-rollback-{int(time.time())}"
        cmd = [
            "systemd-run",
            f"--unit={unit_name}",
            "--collect",
            "--description=IRIV Manager Detached Rollback",
            "/bin/bash",
            str(script),
            "--rollback",
            bid,
        ]
        if restore_db:
            cmd.append("--restore-db")

        self._write_initial_status(
            action="rollback",
            from_version=self.get_current_info()["version"],
            to_version=str(chosen.get("version") or ""),
            channel="rollback",
            target=bid,
            message=f"Launching detached rollback to {bid}...",
        )

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "Failed to launch rollback unit").strip()
            self._write_failed_status("rollback", err)
            raise RuntimeError(err)

        self.db.add_log(
            "WARN",
            "UPDATER",
            f"Started rollback to backup {bid} (version={chosen.get('version')}, restore_db={restore_db})",
        )
        return self.get_status()

    def _write_initial_status(
        self,
        action: str,
        from_version: str,
        to_version: str,
        channel: str,
        target: str,
        message: str,
    ) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "action": action,
            "state": "running",
            "phase": "preflight",
            "progress": 5,
            "message": message,
            "error": "",
            "from_version": from_version,
            "to_version": to_version,
            "channel": channel,
            "target": target,
            "backup_id": "",
            "started_at": utc_now_iso(),
            "finished_at": None,
        }
        tmp = self._status_file().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self._status_file())

    def _write_failed_status(self, action: str, error: str) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        payload = self.get_job_status()
        payload.update(
            {
                "action": action,
                "state": "failed",
                "phase": "failed",
                "progress": 100,
                "message": error,
                "error": error,
                "finished_at": utc_now_iso(),
            }
        )
        tmp = self._status_file().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self._status_file())

    # ── Mock Mode Simulation Jobs ──────────────────────────────────────────────
    def _start_mock_update(self, target_info: dict[str, Any], triggered_by: str) -> None:
        from_ver = self._mock_current_version
        from_sha = self._mock_current_commit
        to_ver = str(target_info.get("version") or "1.3.0")
        to_sha = str(target_info.get("commit_sha") or "e91f4d2c8a7b6054321fedcba9876543210abcde")
        target = str(target_info.get("target") or "v1.3.0")
        channel = str(target_info.get("channel") or "release")

        self._mock_logs = [
            f"[Simulator] Triggered update to {to_ver} (channel={channel}, by={triggered_by})",
        ]
        self._mock_job = {
            "action": "update",
            "state": "running",
            "phase": "preflight",
            "progress": 10,
            "message": "Checking disk space and prerequisites...",
            "error": "",
            "from_version": from_ver,
            "to_version": to_ver,
            "channel": channel,
            "target": target,
            "backup_id": "",
            "started_at": utc_now_iso(),
            "finished_at": None,
        }

        async def _run() -> None:
            steps = [
                ("downloading", 28, f"Downloading update package ({target})..."),
                ("verifying", 45, "Extracting and verifying package integrity..."),
                ("backing_up", 62, f"Backing up current version ({from_ver}) and SQLite database..."),
                ("installing", 78, "Swapping application files & checking dependencies..."),
                ("restarting", 88, "Restarting iriv-manager.service..."),
                ("verifying_health", 95, "Verifying /api/health endpoint..."),
            ]
            for phase, pct, msg in steps:
                await asyncio.sleep(self.mock_step_delay)
                self._mock_job["phase"] = phase
                self._mock_job["progress"] = pct
                self._mock_job["message"] = msg
                self._mock_logs.append(f"[Simulator] [{pct}%] {msg}")

            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_id = f"{ts}-{from_ver}"
            self._mock_backups.insert(
                0,
                {
                    "id": backup_id,
                    "version": from_ver,
                    "commit_sha": from_sha,
                    "commit_short": from_sha[:7],
                    "created_at": utc_now_iso(),
                    "before_updating_to": to_ver,
                    "has_db_backup": True,
                },
            )
            self._mock_backups = self._mock_backups[:3]
            self._mock_current_version = to_ver
            self._mock_current_commit = to_sha
            self._mock_installed_at = utc_now_iso()
            self._update_available = False

            self._mock_job.update(
                {
                    "state": "succeeded",
                    "phase": "completed",
                    "progress": 100,
                    "message": f"Updated successfully to version {to_ver}",
                    "backup_id": backup_id,
                    "finished_at": utc_now_iso(),
                }
            )
            self._mock_logs.append(f"[Simulator] Update succeeded! Running version {to_ver}")
            self.db.add_log("INFO", "UPDATER", f"[Mock] Updated IRIV Manager {from_ver} -> {to_ver}")

        self._mock_job_task = asyncio.create_task(_run())

    def _start_mock_rollback(self, backup: dict[str, Any]) -> None:
        from_ver = self._mock_current_version
        to_ver = str(backup.get("version") or "1.0.0")
        to_sha = str(backup.get("commit_sha") or "")
        bid = str(backup["id"])

        self._mock_logs = [f"[Simulator] Starting rollback to backup {bid} ({to_ver})"]
        self._mock_job = {
            "action": "rollback",
            "state": "running",
            "phase": "restoring",
            "progress": 30,
            "message": f"Restoring files from backup {bid}...",
            "error": "",
            "from_version": from_ver,
            "to_version": to_ver,
            "channel": "rollback",
            "target": bid,
            "backup_id": bid,
            "started_at": utc_now_iso(),
            "finished_at": None,
        }

        async def _run() -> None:
            for phase, pct, msg in [
                ("restarting", 70, "Restarting iriv-manager.service..."),
                ("verifying_health", 90, "Verifying /api/health endpoint..."),
            ]:
                await asyncio.sleep(self.mock_step_delay)
                self._mock_job["phase"] = phase
                self._mock_job["progress"] = pct
                self._mock_job["message"] = msg
                self._mock_logs.append(f"[Simulator] [{pct}%] {msg}")

            self._mock_current_version = to_ver
            if to_sha:
                self._mock_current_commit = to_sha
            self._mock_installed_at = utc_now_iso()
            self._update_available = is_newer_version(
                to_ver,
                str((self._latest_info or {}).get("version") or "1.3.0"),
            )
            self._mock_job.update(
                {
                    "state": "succeeded",
                    "phase": "completed",
                    "progress": 100,
                    "message": f"Rolled back to version {to_ver}",
                    "finished_at": utc_now_iso(),
                }
            )
            self._mock_logs.append(f"[Simulator] Rollback complete! Running version {to_ver}")
            self.db.add_log("WARN", "UPDATER", f"[Mock] Rolled back IRIV Manager {from_ver} -> {to_ver}")

        self._mock_job_task = asyncio.create_task(_run())

    # ── Background Scheduler ───────────────────────────────────────────────────
    def start(self) -> None:
        if self._scheduler_task and not self._scheduler_task.done():
            return
        self._scheduler_task = asyncio.create_task(self._scheduler_loop())

    async def stop(self) -> None:
        for task in (self._scheduler_task, self._mock_job_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._scheduler_task = None
        self._mock_job_task = None

    @staticmethod
    def _in_maintenance_window(window_hhmm: str, now_local: datetime | None = None) -> bool:
        m = _HHMM_RE.match(window_hhmm.strip())
        if not m:
            return False
        now = now_local or datetime.now()
        start_mins = int(m.group(1)) * 60 + int(m.group(2))
        cur_mins = now.hour * 60 + now.minute
        diff = (cur_mins - start_mins) % (24 * 60)
        return 0 <= diff < 30

    async def _scheduler_loop(self) -> None:
        # Brief initial delay so networking/4G finishes bringing up on boot
        try:
            await asyncio.sleep(20 if self.mode == "hardware" else 3)
            while True:
                cfg = self.get_config()
                interval_sec = max(1, int(cfg.get("check_interval_hours", 6))) * 3600
                if cfg.get("enabled", True):
                    due = (self._last_check_monotonic == 0.0) or (
                        (time.monotonic() - self._last_check_monotonic) >= interval_sec
                    )
                    if due and not self.is_job_running():
                        await self.check_for_updates(force=False)

                    # Optional unattended auto-install within configured maintenance window
                    if (
                        cfg.get("auto_install", False)
                        and self._update_available
                        and self._latest_info is not None
                        and not self.is_job_running()
                        and self._in_maintenance_window(str(cfg.get("maintenance_window", "03:00")))
                    ):
                        today = datetime.now().strftime("%Y-%m-%d")
                        target_id = str(self._latest_info.get("commit_sha") or self._latest_info.get("version") or "")
                        attempt_key = f"{today}:{target_id}"
                        if attempt_key != self._last_auto_attempt_key:
                            self._last_auto_attempt_key = attempt_key
                            try:
                                await self.apply_update(triggered_by="auto_schedule")
                            except Exception as exc:
                                self.db.add_log("ERROR", "UPDATER", f"Scheduled auto-update failed to start: {exc}")

                await asyncio.sleep(60)
        except asyncio.CancelledError:
            return
