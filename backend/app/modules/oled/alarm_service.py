"""Alarm Rule Engine and Active Alarm Manager for IRIV Manager (OLED + Buzzer + API)."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from app.database import Database
from app.modules.oled.buzzer_controller import BuzzerController


def compare_metric(value: float | None, operator: str, threshold: float) -> bool:
    """Evaluate a numeric telemetry metric against a rule threshold."""
    if value is None:
        return False
    if operator == ">":
        return value > threshold
    if operator == ">=":
        return value >= threshold
    if operator == "<":
        return value < threshold
    if operator == "<=":
        return value <= threshold
    if operator == "==":
        return abs(value - threshold) < 1e-6
    if operator == "!=":
        return abs(value - threshold) >= 1e-6
    return False


def format_alarm_template(template: str, rule: dict[str, Any], value: float | None) -> str:
    """Safely substitute {value}, {threshold}, {metric}, and {name} without raising on unknown braces."""
    val_str = "--" if value is None else (f"{int(value)}" if float(value).is_integer() else f"{value:.1f}")
    thr = float(rule.get("threshold", 0.0))
    thr_str = f"{int(thr)}" if thr.is_integer() else f"{thr:.1f}"
    text = str(template or "")
    for key, repl in (
        ("{value}", val_str),
        ("{threshold}", thr_str),
        ("{metric}", str(rule.get("metric", ""))),
        ("{name}", str(rule.get("name", ""))),
    ):
        text = text.replace(key, repl)
    return text


class AlarmManager:
    """Evaluates user-defined IRIV telemetry alarm rules and manages active OLED/Buzzer alarms."""

    def __init__(
        self,
        db: Database,
        buzzer: BuzzerController,
        on_oled_wake: Callable[[], Awaitable[None]] | None = None,
        on_alarm_triggered: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.db = db
        self.buzzer = buzzer
        self._on_oled_wake = on_oled_wake
        self._on_alarm_triggered = on_alarm_triggered

        self._active_alarms: dict[str, dict[str, Any]] = {}
        self._condition_since: dict[int, float] = {}
        self._last_triggered_at: dict[int, float] = {}
        self._last_metrics: dict[str, float | None] = {}
        self._last_ack: dict[str, Any] | None = None

    @property
    def has_active_alarms(self) -> bool:
        self._prune_expired(time.monotonic())
        return len(self._active_alarms) > 0

    def _prune_expired(self, now: float) -> bool:
        removed = False
        for aid in list(self._active_alarms.keys()):
            exp = self._active_alarms[aid].get("expires_at")
            if exp is not None and now >= float(exp):
                del self._active_alarms[aid]
                removed = True
        return removed

    def get_top_oled_alarm(self, now: float | None = None) -> dict[str, Any] | None:
        """Return highest-priority active alarm that should render on the OLED display."""
        ts = time.monotonic() if now is None else now
        self._prune_expired(ts)
        candidates = [a for a in self._active_alarms.values() if a.get("show_on_oled", True)]
        if not candidates:
            return None
        # Critical alarms take precedence over warnings; newest wins ties
        candidates.sort(
            key=lambda a: (
                1 if a.get("severity") == "critical" else 0,
                float(a.get("triggered_monotonic", 0.0)),
            ),
            reverse=True,
        )
        return candidates[0]

    async def evaluate_rules(
        self,
        metrics: dict[str, float | None],
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """Evaluate all enabled alarm rules against current telemetry metrics."""
        ts = time.monotonic() if now is None else now
        self._last_metrics = dict(metrics)
        self._prune_expired(ts)

        rules = self.db.list_alarm_rules()
        enabled_ids: set[int] = set()
        newly_triggered: list[dict[str, Any]] = []

        for rule in rules:
            rid = int(rule["id"])
            if not rule.get("enabled"):
                self._condition_since.pop(rid, None)
                continue
            enabled_ids.add(rid)

            val = metrics.get(str(rule["metric"]))
            matched = compare_metric(val, str(rule["operator"]), float(rule["threshold"]))
            alarm_key = f"rule:{rid}"

            if matched:
                since = self._condition_since.get(rid)
                if since is None:
                    self._condition_since[rid] = ts
                    since = ts

                sustained = (ts - since) >= float(rule.get("duration_seconds", 0))
                if not sustained:
                    continue

                # Already active -> update live value/text
                if alarm_key in self._active_alarms:
                    existing = self._active_alarms[alarm_key]
                    msg = format_alarm_template(rule.get("oled_message", ""), rule, val)
                    existing["value"] = val
                    existing["message"] = msg
                    existing["lines"] = msg.splitlines()[:6]
                    continue

                # Respect cooldown after previous trigger/ack
                last_trig = self._last_triggered_at.get(rid)
                cooldown = float(rule.get("cooldown_seconds", 120))
                if last_trig is not None and (ts - last_trig) < cooldown:
                    continue

                alarm = await self._activate_rule_alarm(rule, val, ts)
                newly_triggered.append(alarm)
            else:
                self._condition_since.pop(rid, None)
                # Auto-clear rule alarm once metric recovers (if non-latched TTL or already acknowledged)
                if alarm_key in self._active_alarms:
                    existing = self._active_alarms[alarm_key]
                    if existing.get("acknowledged") or existing.get("expires_at") is not None:
                        del self._active_alarms[alarm_key]

        # Clean condition tracking for deleted/disabled rules
        for rid in list(self._condition_since.keys()):
            if rid not in enabled_ids:
                self._condition_since.pop(rid, None)

        # Periodic buzzer re-beep for unacknowledged active alarms with buzzer_repeat_interval > 0
        for alarm in self._active_alarms.values():
            if alarm.get("acknowledged"):
                continue
            rep = int(alarm.get("buzzer_repeat_interval") or 0)
            pat = str(alarm.get("buzzer_pattern") or "none")
            if rep > 0 and pat not in ("none", "continuous_pulse"):
                last_beep = float(alarm.get("last_beep_monotonic", 0.0))
                if (ts - last_beep) >= rep:
                    alarm["last_beep_monotonic"] = ts
                    await self.buzzer.play_pattern(pat)

        return newly_triggered

    async def _activate_rule_alarm(
        self,
        rule: dict[str, Any],
        value: float | None,
        now: float,
        is_test: bool = False,
    ) -> dict[str, Any]:
        rid = int(rule["id"])
        alarm_key = f"rule:{rid}"
        title = str(rule.get("oled_title") or rule.get("name") or "ALARM")[:32]
        msg = format_alarm_template(rule.get("oled_message") or "{name}: {value}", rule, value)
        ttl = int(rule.get("oled_ttl_seconds") or 0)
        if is_test and ttl == 0:
            ttl = 15  # Test fires auto-expire cleanly after 15s unless acknowledged earlier
        pat = str(rule.get("buzzer_pattern") or "alarm")

        alarm = {
            "id": alarm_key,
            "source": f"rule:{rid}" + (":test" if is_test else ""),
            "rule_id": rid,
            "rule_name": rule["name"],
            "title": title,
            "message": msg,
            "lines": msg.splitlines()[:6],
            "severity": str(rule.get("severity") or "warning"),
            "show_on_oled": bool(rule.get("show_on_oled", True)),
            "buzzer_pattern": pat,
            "buzzer_repeat_interval": int(rule.get("buzzer_repeat_interval") or 0),
            "value": value,
            "triggered_at": datetime.now(timezone.utc).isoformat(),
            "triggered_monotonic": now,
            "last_beep_monotonic": now,
            "ttl_seconds": ttl,
            "expires_at": (now + ttl) if ttl > 0 else None,
            "acknowledged": False,
            "notify_channel_ids": list(rule.get("notify_channel_ids") or []),
            "is_test": is_test,
        }
        self._active_alarms[alarm_key] = alarm
        if not is_test:
            self._last_triggered_at[rid] = now

        if pat and pat != "none":
            await self.buzzer.play_pattern(pat)
        if alarm["show_on_oled"] and self._on_oled_wake is not None:
            await self._on_oled_wake()
        if self._on_alarm_triggered is not None:
            try:
                await self._on_alarm_triggered(dict(alarm))
            except Exception:
                pass

        level = "ERROR" if alarm["severity"] == "critical" else "WARN"
        self.db.add_log(
            level,
            "ALARM",
            f"{'[TEST] ' if is_test else ''}Alarm triggered: {title} ({rule['name']})",
            {"rule_id": rid, "value": value, "message": msg, "buzzer_pattern": pat},
        )
        return alarm

    async def test_rule(self, rule_id: int) -> dict[str, Any] | None:
        rule = self.db.get_alarm_rule(rule_id)
        if rule is None:
            return None
        val = self._last_metrics.get(str(rule["metric"]), float(rule["threshold"]))
        alarm = await self._activate_rule_alarm(rule, val, time.monotonic(), is_test=True)
        return self._serialize_alarm(alarm, time.monotonic())

    async def trigger_external_alarm(
        self,
        title: str,
        message: str = "",
        lines: list[str] | None = None,
        severity: str = "critical",
        buzzer_pattern: str = "alarm",
        buzzer_repeat_interval: int = 0,
        ttl_seconds: int = 0,
        show_on_oled: bool = True,
        source: str = "api",
    ) -> dict[str, Any]:
        now = time.monotonic()
        final_lines = [str(x) for x in lines[:6]] if lines else str(message or "").splitlines()[:6]
        final_msg = "\n".join(final_lines)
        aid = f"ext:{uuid.uuid4().hex[:10]}"
        ttl = max(0, min(3600, int(ttl_seconds)))

        alarm = {
            "id": aid,
            "source": source,
            "rule_id": None,
            "rule_name": "",
            "title": str(title or "ALARM")[:32],
            "message": final_msg,
            "lines": final_lines,
            "severity": "critical" if severity == "critical" else "warning",
            "show_on_oled": bool(show_on_oled),
            "buzzer_pattern": str(buzzer_pattern or "alarm"),
            "buzzer_repeat_interval": max(0, min(3600, int(buzzer_repeat_interval))),
            "value": None,
            "triggered_at": datetime.now(timezone.utc).isoformat(),
            "triggered_monotonic": now,
            "last_beep_monotonic": now,
            "ttl_seconds": ttl,
            "expires_at": (now + ttl) if ttl > 0 else None,
            "acknowledged": False,
        }
        self._active_alarms[aid] = alarm

        if alarm["buzzer_pattern"] != "none":
            await self.buzzer.play_pattern(alarm["buzzer_pattern"])
        if alarm["show_on_oled"] and self._on_oled_wake is not None:
            await self._on_oled_wake()
        if self._on_alarm_triggered is not None:
            try:
                await self._on_alarm_triggered({**alarm, "notify_channel_ids": [], "is_test": False})
            except Exception:
                pass

        level = "ERROR" if alarm["severity"] == "critical" else "WARN"
        self.db.add_log(
            level,
            "ALARM",
            f"External Alarm: {alarm['title']}",
            {"alarm_id": aid, "source": source, "message": final_msg, "buzzer_pattern": alarm["buzzer_pattern"]},
        )
        return self._serialize_alarm(alarm, now)

    async def acknowledge(self, alarm_id: str | None = None, by: str = "user") -> dict[str, Any]:
        await self.buzzer.silence()
        now = time.monotonic()
        cleared_ids: list[str] = []
        cleared_rule_ids: list[int] = []

        if alarm_id:
            target = self._active_alarms.pop(alarm_id, None)
            if target is not None:
                cleared_ids.append(alarm_id)
                if target.get("rule_id") is not None:
                    cleared_rule_ids.append(int(target["rule_id"]))
        else:
            for aid, item in list(self._active_alarms.items()):
                cleared_ids.append(aid)
                if item.get("rule_id") is not None:
                    cleared_rule_ids.append(int(item["rule_id"]))
            self._active_alarms.clear()

        # Reset cooldown and sustained-duration timers for acknowledged rules so they don't re-fire 2s later
        for rid in cleared_rule_ids:
            self._last_triggered_at[rid] = now
            self._condition_since.pop(rid, None)

        if cleared_ids:
            self._last_ack = {
                "by": by,
                "count": len(cleared_ids),
                "cleared_ids": cleared_ids,
                "at": datetime.now(timezone.utc).isoformat(),
            }
            self.db.add_log(
                "INFO",
                "ALARM",
                f"Acknowledged {len(cleared_ids)} active alarm(s) via {by}",
                {"cleared_ids": cleared_ids},
            )
        if self._on_oled_wake is not None:
            await self._on_oled_wake()
        return {
            "ok": True,
            "cleared_count": len(cleared_ids),
            "cleared_ids": cleared_ids,
            "message": f"Acknowledged {len(cleared_ids)} alarm(s) and silenced buzzer",
        }

    @staticmethod
    def _serialize_alarm(alarm: dict[str, Any], now: float) -> dict[str, Any]:
        exp = alarm.get("expires_at")
        rem = None if exp is None else max(0, int(float(exp) - now + 0.9))
        return {
            "id": alarm["id"],
            "source": alarm["source"],
            "rule_id": alarm["rule_id"],
            "rule_name": alarm["rule_name"],
            "title": alarm["title"],
            "message": alarm["message"],
            "lines": alarm["lines"],
            "severity": alarm["severity"],
            "show_on_oled": alarm["show_on_oled"],
            "buzzer_pattern": alarm["buzzer_pattern"],
            "buzzer_repeat_interval": alarm["buzzer_repeat_interval"],
            "value": alarm["value"],
            "triggered_at": alarm["triggered_at"],
            "ttl_seconds": alarm["ttl_seconds"],
            "remaining_seconds": rem,
            "acknowledged": alarm["acknowledged"],
        }

    def list_active_alarms(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        self._prune_expired(now)
        items = sorted(
            self._active_alarms.values(),
            key=lambda a: (1 if a["severity"] == "critical" else 0, float(a["triggered_monotonic"])),
            reverse=True,
        )
        return [self._serialize_alarm(a, now) for a in items]

    def get_snapshot(self) -> dict[str, Any]:
        return {
            "active_alarms": self.list_active_alarms(),
            "rules": self.db.list_alarm_rules(),
            "metrics_snapshot": dict(self._last_metrics),
            "buzzer": self.buzzer.get_status(),
            "last_ack": self._last_ack,
        }
