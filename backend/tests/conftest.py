"""Shared pytest fixtures for IRIV Pi Cellular Manager backend tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.main import create_app


@pytest.fixture()
def app_client(tmp_path: Path):
    cfg = AppConfig(
        mode="mock",
        db_path=tmp_path / "test_cellular.db",
        static_dir=tmp_path / "static",
        default_admin_user="admin",
        default_admin_password="irivadmin",
        gpio_pulse_seconds=0.1,
    )
    app = create_app(config=cfg, start_watchdog=False)
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def authed_client(app_client: TestClient) -> TestClient:
    resp = app_client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "irivadmin"},
    )
    assert resp.status_code == 200
    return app_client
