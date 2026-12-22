"""Application version and installed build metadata for IRIV Manager."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

APP_VERSION = "1.2.0"
DEFAULT_GITHUB_REPO = "CytronTH/iriv-manager"
DEFAULT_BRANCH = "main"

_BACKEND_DIR = Path(__file__).resolve().parent.parent
BUILD_INFO_PATH = _BACKEND_DIR / "BUILD_INFO.json"


def get_build_info(build_info_path: Path | None = None) -> dict[str, Any]:
    """Read installed build metadata (commit SHA, channel, install timestamp) if present."""
    path = build_info_path or BUILD_INFO_PATH
    info: dict[str, Any] = {
        "version": APP_VERSION,
        "commit_sha": "",
        "commit_short": "",
        "branch": DEFAULT_BRANCH,
        "channel": "release",
        "repo": DEFAULT_GITHUB_REPO,
        "installed_at": None,
        "updated_via": "manual",
    }
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in ("commit_sha", "branch", "channel", "repo", "installed_at", "updated_via", "target"):
                    if key in raw and raw[key] is not None:
                        info[key] = raw[key]
        except Exception:
            pass

    sha = str(info.get("commit_sha") or "").strip()
    info["commit_sha"] = sha
    info["commit_short"] = sha[:7] if sha else ""
    info["version"] = APP_VERSION
    return info
