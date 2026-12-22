"""Lightweight Auto-Detected Docker Container Manager (shown only when Docker is installed)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

_CONTAINER_ID_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,128}$")


class DockerManager:
    """Auto-detects Docker daemon and provides lightweight container listing, restart, and log viewing."""

    def __init__(self, mode: str = "mock") -> None:
        self.mode = mode
        self._mock_available: bool = True
        self._mock_containers: dict[str, dict[str, Any]] = {
            "c8a1f2b3091a": {
                "id": "c8a1f2b3091a",
                "name": "iriv-hailo-vision",
                "image": "cytron/iriv-hailo-rtsp:1.4",
                "state": "running",
                "status": "Up 3 days",
                "cpu_percent": "14.2%",
                "mem_usage": "342MiB / 4GiB",
                "ports": "8554/tcp",
            },
            "d41e99ab720c": {
                "id": "d41e99ab720c",
                "name": "iriv-mqtt-bridge",
                "image": "eclipse-mosquitto:2.0",
                "state": "running",
                "status": "Up 3 days",
                "cpu_percent": "0.8%",
                "mem_usage": "18MiB / 4GiB",
                "ports": "1883/tcp",
            },
        }

    def get_overview(self) -> dict[str, Any]:
        if self.mode == "mock":
            if not self._mock_available:
                return {"available": False, "version": "", "containers": []}
            return {
                "available": True,
                "version": "27.3.1 (Simulated)",
                "containers": [dict(c) for c in self._mock_containers.values()],
            }

        docker_bin = shutil.which("docker")
        if not docker_bin:
            return {"available": False, "version": "", "containers": []}

        try:
            info = subprocess.run(
                [docker_bin, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if info.returncode != 0:
                return {"available": False, "version": "", "containers": []}
            version = info.stdout.strip()
        except Exception:
            return {"available": False, "version": "", "containers": []}

        containers: list[dict[str, Any]] = []
        stats_map: dict[str, dict[str, str]] = {}
        try:
            st = subprocess.run(
                [docker_bin, "stats", "--no-stream", "--format", "{{json .}}"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if st.returncode == 0:
                for line in st.stdout.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        cid = str(obj.get("ID") or "")[:12]
                        if cid:
                            stats_map[cid] = {
                                "cpu_percent": str(obj.get("CPUPerc") or "--"),
                                "mem_usage": str(obj.get("MemUsage") or "--"),
                            }
                    except Exception:
                        continue
        except Exception:
            pass

        try:
            ps = subprocess.run(
                [docker_bin, "ps", "-a", "--format", "{{json .}}"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if ps.returncode == 0:
                for line in ps.stdout.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    cid = str(obj.get("ID") or "")[:12]
                    s = stats_map.get(cid, {})
                    containers.append(
                        {
                            "id": cid,
                            "name": str(obj.get("Names") or cid),
                            "image": str(obj.get("Image") or ""),
                            "state": str(obj.get("State") or "unknown").lower(),
                            "status": str(obj.get("Status") or ""),
                            "cpu_percent": s.get("cpu_percent", "--"),
                            "mem_usage": s.get("mem_usage", "--"),
                            "ports": str(obj.get("Ports") or ""),
                        }
                    )
        except Exception:
            pass

        return {"available": True, "version": version, "containers": containers}

    def control_container(self, container_id: str, action: str) -> dict[str, Any]:
        cid = container_id.strip()
        act = action.lower().strip()
        if not _CONTAINER_ID_RE.match(cid):
            raise ValueError("Invalid container ID or name")
        if act not in ("start", "stop", "restart"):
            raise ValueError(f"Unsupported Docker action: {action}")

        if self.mode == "mock":
            target = self._mock_containers.get(cid)
            if target is None:
                target = next((c for c in self._mock_containers.values() if c["name"] == cid), None)
            if target is None:
                raise ValueError(f"Container '{cid}' not found")
            if act in ("start", "restart"):
                target["state"] = "running"
                target["status"] = "Up Less than a second" if act == "restart" else "Up 1 second"
            elif act == "stop":
                target["state"] = "exited"
                target["status"] = "Exited (0) just now"
            return {"ok": True, "message": f"[MOCK] docker {act} {target['name']} succeeded", "container": dict(target)}

        docker_bin = shutil.which("docker")
        if not docker_bin:
            return {"ok": False, "message": "Docker is not installed"}
        try:
            proc = subprocess.run([docker_bin, act, cid], capture_output=True, text=True, timeout=20)
            if proc.returncode != 0:
                return {"ok": False, "message": f"docker {act} failed: {(proc.stderr or proc.stdout).strip()}"}
            return {"ok": True, "message": f"Executed docker {act} {cid}"}
        except Exception as exc:
            return {"ok": False, "message": f"docker {act} error: {exc}"}

    def get_container_logs(self, container_id: str, tail: int = 200) -> dict[str, Any]:
        cid = container_id.strip()
        if not _CONTAINER_ID_RE.match(cid):
            raise ValueError("Invalid container ID or name")
        n = max(10, min(int(tail), 1000))

        if self.mode == "mock":
            target = self._mock_containers.get(cid) or next(
                (c for c in self._mock_containers.values() if c["name"] == cid),
                None,
            )
            if target is None:
                raise ValueError(f"Container '{cid}' not found")
            sample = "\n".join(
                [
                    f"[2026-12-22T07:30:01Z] [{target['name']}] Starting container ({target['image']})...",
                    f"[2026-12-22T07:30:02Z] [{target['name']}] Connected to Cytron IRIV host runtime",
                    f"[2026-12-22T07:31:15Z] [{target['name']}] Health check OK (state={target['state']})",
                ]
            )
            return {"ok": True, "container_id": target["id"], "name": target["name"], "logs": sample}

        docker_bin = shutil.which("docker")
        if not docker_bin:
            return {"ok": False, "container_id": cid, "logs": ""}
        try:
            proc = subprocess.run(
                [docker_bin, "logs", "--timestamps", "--tail", str(n), cid],
                capture_output=True,
                text=True,
                timeout=8,
            )
            combined = (proc.stdout or "") + (proc.stderr or "")
            return {"ok": proc.returncode == 0, "container_id": cid, "logs": combined}
        except Exception as exc:
            return {"ok": False, "container_id": cid, "logs": f"Error reading logs: {exc}"}
