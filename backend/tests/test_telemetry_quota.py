"""Automated tests for v1.2 Telemetry History Ring Buffer & Monthly SIM Data Quota."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.modules.telemetry.telemetry_service import compute_billing_cycle


def test_compute_billing_cycle_respects_reset_day() -> None:
    dt_before = datetime(2026, 5, 10, 12, 0, tzinfo=timezone.utc)
    dt_on = datetime(2026, 5, 15, 0, 0, tzinfo=timezone.utc)
    assert compute_billing_cycle(dt_before, reset_day=15) == "2026-04"
    assert compute_billing_cycle(dt_on, reset_day=15) == "2026-05"
    dt_jan = datetime(2026, 1, 3, 0, 0, tzinfo=timezone.utc)
    assert compute_billing_cycle(dt_jan, reset_day=10) == "2025-12"


def test_telemetry_history_and_sim_quota_api(authed_client: TestClient) -> None:
    for rng in ("24h", "7d", "30d"):
        res = authed_client.get(f"/api/telemetry/history?range={rng}")
        assert res.status_code == 200
        body = res.json()
        assert body["range"] == rng
        assert body["summary"]["count"] > 0
        assert len(body["samples"]) > 0

    # Quota GET + PUT + Reset
    q = authed_client.get("/api/telemetry/quota")
    assert q.status_code == 200
    assert q.json()["used_gb"] > 0

    upd = authed_client.put(
        "/api/telemetry/quota",
        json={
            "enabled": True,
            "quota_enabled": True,
            "quota_gb": 10.0,
            "reset_day": 1,
            "warn_percent": 50,
            "crit_percent": 90,
        },
    )
    assert upd.status_code == 200
    data = upd.json()["data"]
    assert data["quota_gb"] == 10.0
    assert data["status"] == "warning"  # ~5.3GB / 10GB > 50%

    # Verify sim_data_used_percent metric feeds into OLED AlarmManager
    container = authed_client.app.state.container  # type: ignore[attr-defined]
    metrics = asyncio.run(container.oled.collect_alarm_metrics())
    assert metrics["sim_data_used_percent"] is not None
    assert metrics["sim_data_used_percent"] >= 50.0

    # Reset counter
    rst = authed_client.post("/api/telemetry/quota/reset")
    assert rst.status_code == 200
    assert rst.json()["data"]["total_bytes"] == 0
    assert rst.json()["data"]["status"] == "ok"

    # Verify counter accumulation across reboot / counter reset
    # After reset, last_iface_rx was 4_820_000_000, so 1000 < prev triggers reboot delta (+1000),
    # then 3000 - 1000 adds +2000 => 3000 total; then drop to 400 adds +400 => 3400 total!
    container.telemetry._update_sim_quota_bytes(1000, 500)
    row1 = container.telemetry._update_sim_quota_bytes(3000, 1500)
    assert row1["rx_bytes"] == 3000
    assert row1["tx_bytes"] == 1500
    row2 = container.telemetry._update_sim_quota_bytes(400, 200)
    assert row2["rx_bytes"] == 3400
    assert row2["tx_bytes"] == 1700
