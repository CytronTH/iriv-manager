"""Tests for IRIV Manager System Auto-Updater (versioning, API, RBAC, Mock update/rollback, GitHub check)."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.main import create_app
from app.modules.updater.updater_service import (
    UpdaterService,
    is_newer_version,
    normalize_repo,
    parse_semver,
)
from app.version import APP_VERSION


def test_semver_and_repo_helpers() -> None:
    assert parse_semver("v1.2.0") == (1, 2, 0, 1, "")
    assert parse_semver("1.2.0-beta.1") == (1, 2, 0, 0, "beta.1")
    assert is_newer_version("1.1.0", "1.2.0") is True
    assert is_newer_version("1.1.0", "v1.1.1") is True
    assert is_newer_version("1.2.0", "1.2.0") is False
    assert is_newer_version("1.2.0", "1.1.9") is False
    assert is_newer_version("1.2.0-beta.1", "1.2.0") is True
    assert is_newer_version("1.2.0", "1.2.0-beta.1") is False

    assert normalize_repo("CytronTH/iriv-manager") == "CytronTH/iriv-manager"
    assert normalize_repo("https://github.com/CytronTH/iriv-manager.git") == "CytronTH/iriv-manager"
    with pytest.raises(ValueError):
        normalize_repo("invalid repo string")


def test_maintenance_window_matching() -> None:
    assert UpdaterService._in_maintenance_window("03:00", datetime(2026, 12, 17, 3, 0)) is True
    assert UpdaterService._in_maintenance_window("03:00", datetime(2026, 12, 17, 3, 29)) is True
    assert UpdaterService._in_maintenance_window("03:00", datetime(2026, 12, 17, 3, 30)) is False
    assert UpdaterService._in_maintenance_window("03:00", datetime(2026, 12, 17, 2, 59)) is False
    # Midnight wraparound
    assert UpdaterService._in_maintenance_window("23:50", datetime(2026, 12, 18, 0, 10)) is True
    assert UpdaterService._in_maintenance_window("23:50", datetime(2026, 12, 18, 0, 25)) is False


def test_health_exposes_version(authed_client: TestClient) -> None:
    health = authed_client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["version"] == APP_VERSION
    assert "commit" in health


def test_updater_check_apply_and_rollback_mock_lifecycle(tmp_path: Path) -> None:
    cfg = AppConfig(
        mode="mock",
        db_path=tmp_path / "updater_lifecycle.db",
        static_dir=tmp_path / "static",
    )
    app = create_app(config=cfg, start_watchdog=False)
    app.state.container.updater.mock_step_delay = 0.02

    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"username": "admin", "password": "irivadmin"}).status_code == 200

        # Initial status
        st = client.get("/api/updater/status")
        assert st.status_code == 200
        data = st.json()
        assert data["current"]["version"] == APP_VERSION
        assert data["updater_ready"] is True
        assert data["job"]["state"] == "idle"

        # Check for updates (mock mode returns simulated 1.3.0)
        chk = client.post("/api/updater/check")
        assert chk.status_code == 200
        cdata = chk.json()
        assert cdata["update_available"] is True
        assert cdata["latest"]["version"] == "1.3.0"

        # Apply update
        applied = client.post("/api/updater/apply", json={"force": False})
        assert applied.status_code == 200
        assert applied.json()["job"]["state"] == "running"

        # Wait for simulated job to finish
        final_status: dict[str, Any] = {}
        for _ in range(50):
            final_status = client.get("/api/updater/status").json()
            if final_status["job"]["state"] != "running":
                break
            time.sleep(0.03)

        assert final_status["job"]["state"] == "succeeded"
        assert final_status["current"]["version"] == "1.3.0"
        assert final_status["update_available"] is False
        assert len(final_status["backups"]) >= 1
        latest_backup_id = final_status["backups"][0]["id"]
        assert APP_VERSION in latest_backup_id

        # Logs should be readable
        logs_resp = client.get("/api/updater/logs")
        assert logs_resp.status_code == 200
        assert logs_resp.json()["count"] >= 2

        # Rollback back to previous version
        rb = client.post(
            "/api/updater/rollback",
            json={"backup_id": latest_backup_id, "restore_db": False},
        )
        assert rb.status_code == 200
        assert rb.json()["job"]["action"] == "rollback"

        rb_final: dict[str, Any] = {}
        for _ in range(50):
            rb_final = client.get("/api/updater/status").json()
            if rb_final["job"]["state"] != "running":
                break
            time.sleep(0.03)

        assert rb_final["job"]["state"] == "succeeded"
        assert rb_final["current"]["version"] == APP_VERSION
        assert rb_final["update_available"] is True


def test_updater_config_persistence_and_channel_switch(authed_client: TestClient) -> None:
    resp = authed_client.put(
        "/api/updater/config",
        json={
            "enabled": True,
            "check_interval_hours": 12,
            "auto_install": True,
            "maintenance_window": "02:30",
            "channel": "branch",
            "branch": "main",
            "github_repo": "CytronTH/iriv-manager",
        },
    )
    assert resp.status_code == 200
    saved = resp.json()["data"]
    assert saved["channel"] == "branch"
    assert saved["auto_install"] is True
    assert saved["maintenance_window"] == "02:30"
    assert saved["check_interval_hours"] == 12

    # Check in branch mode
    chk = authed_client.post("/api/updater/check")
    assert chk.status_code == 200
    assert chk.json()["latest"]["channel"] == "branch"
    assert chk.json()["update_available"] is True

    # Invalid repo format rejected
    bad = authed_client.put("/api/updater/config", json={"github_repo": "not a valid repo"})
    assert bad.status_code == 400


def test_updater_rbac_support_cannot_modify_or_apply(app_client: TestClient) -> None:
    # Admin logs in and starts a quick tunnel with support passcode
    assert app_client.post("/api/auth/login", json={"username": "admin", "password": "irivadmin"}).status_code == 200
    started = app_client.post(
        "/api/remote/tunnel/start",
        json={"mode": "quick", "duration_minutes": 30, "enable_support_passcode": True},
    ).json()
    passcode = started["support_passcode"]

    support_client = TestClient(app_client.app)
    assert support_client.post("/api/auth/login", json={"username": "support", "password": passcode}).status_code == 200

    # Support can read status, trigger read-only check, and read logs
    assert support_client.get("/api/updater/status").status_code == 200
    assert support_client.post("/api/updater/check").status_code == 200
    assert support_client.get("/api/updater/logs").status_code == 200

    # Support MUST NOT change config, apply updates, or roll back
    assert support_client.put("/api/updater/config", json={"auto_install": True}).status_code == 403
    assert support_client.post("/api/updater/apply", json={"force": False}).status_code == 403
    assert (
        support_client.post("/api/updater/rollback", json={"backup_id": "20261215T080000Z-1.0.0"}).status_code == 403
    )


def test_github_release_asset_and_sha256_parsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from app.database import Database

    db = Database(tmp_path / "gh_test.db")
    db.init_schema()
    svc = UpdaterService(db=db, mode="hardware", install_dir=tmp_path / "opt", state_dir=tmp_path / "state")

    fake_sha = "a" * 64

    class FakeResponse:
        def __init__(self, status_code: int, json_data: Any = None, text: str = "", headers: dict[str, str] | None = None):
            self.status_code = status_code
            self._json = json_data
            self.text = text
            self.headers = headers or {}

        def json(self) -> Any:
            return self._json

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            pass

        async def get(self, url: str, headers: dict[str, str] | None = None) -> FakeResponse:
            if url.endswith("/releases/latest"):
                return FakeResponse(
                    200,
                    json_data={
                        "tag_name": "v2.0.0",
                        "target_commitish": "1234567890abcdef",
                        "published_at": "2026-12-17T05:00:00Z",
                        "body": "Major release notes",
                        "html_url": "https://github.com/CytronTH/iriv-manager/releases/tag/v2.0.0",
                        "assets": [
                            {
                                "name": "iriv-manager-v2.0.0.tar.gz",
                                "browser_download_url": "https://example.test/iriv-manager-v2.0.0.tar.gz",
                            },
                            {
                                "name": "SHA256SUMS",
                                "browser_download_url": "https://example.test/SHA256SUMS",
                            },
                        ],
                    },
                    headers={"ETag": '"etag-v2"'},
                )
            if url.endswith("/SHA256SUMS"):
                return FakeResponse(200, text=f"{fake_sha}  iriv-manager-v2.0.0.tar.gz\n")
            return FakeResponse(404)

    import app.modules.updater.updater_service as mod

    monkeypatch.setattr(mod.httpx, "AsyncClient", FakeAsyncClient)

    st = asyncio.run(svc.check_for_updates(force=True))
    assert st["update_available"] is True
    assert st["latest"]["version"] == "2.0.0"
    assert st["latest"]["tarball_url"] == "https://example.test/iriv-manager-v2.0.0.tar.gz"
    assert st["latest"]["sha256"] == fake_sha
    assert st["last_check_error"] == ""
    db.close()
