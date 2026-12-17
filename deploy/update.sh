#!/usr/bin/env bash
set -euo pipefail

# Detached Self-Updater & Rollback Runner for IRIV Manager (Cytron IRIV Series — PiControl / EdgeAI)
# Intended to be launched via systemd-run outside iriv-manager.service cgroup:
#   systemd-run --unit=iriv-manager-updater --collect /bin/bash /opt/iriv-manager/deploy/update.sh ...

INSTALL_DIR="${IRIVM_INSTALL_DIR:-/opt/iriv-manager}"
STATE_DIR="${IRIVM_STATE_DIR:-/var/lib/iriv-manager}"
ENV_FILE="${IRIVM_ENV_FILE:-/etc/iriv-manager.env}"
SERVICE_NAME="${IRIVM_SERVICE_NAME:-iriv-manager.service}"
BACKUPS_DIR="${INSTALL_DIR}/backups"
STATUS_FILE="${STATE_DIR}/update-status.json"
LOG_FILE="${STATE_DIR}/update.log"
LOCK_FILE="${STATE_DIR}/update.lock"
MAX_BACKUPS=3
MIN_FREE_MB=300
HEALTH_TIMEOUT_SEC=35

ACTION="update"
CHANNEL="release"
TARGET="main"
REPO="CytronTH/iriv-manager"
TARBALL_URL=""
EXPECTED_SHA256=""
COMMIT_SHA=""
TO_VERSION=""
ROLLBACK_ID=""
RESTORE_DB="false"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --channel)
      CHANNEL="$2"
      shift 2
      ;;
    --target)
      TARGET="$2"
      shift 2
      ;;
    --repo)
      REPO="$2"
      shift 2
      ;;
    --tarball-url)
      TARBALL_URL="$2"
      shift 2
      ;;
    --sha256)
      EXPECTED_SHA256="$2"
      shift 2
      ;;
    --commit-sha)
      COMMIT_SHA="$2"
      shift 2
      ;;
    --to-version)
      TO_VERSION="$2"
      shift 2
      ;;
    --rollback)
      ACTION="rollback"
      ROLLBACK_ID="$2"
      shift 2
      ;;
    --restore-db)
      RESTORE_DB="true"
      shift
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

mkdir -p "${STATE_DIR}" "${BACKUPS_DIR}"

# Ensure single concurrent updater execution
exec 9>"${LOCK_FILE}"
if ! flock -n 9; then
  echo "Another update operation is already running." >&2
  exit 11
fi

# Redirect all output to log file (and journal if attached)
: > "${LOG_FILE}"
exec > >(tee -a "${LOG_FILE}") 2>&1

STARTED_AT="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
PORT="8080"
DB_PATH="${INSTALL_DIR}/data/iriv_manager.db"
if [[ -f "${ENV_FILE}" ]]; then
  ENV_PORT="$(grep -E '^IRIVM_PORT=' "${ENV_FILE}" | tail -n 1 | cut -d'=' -f2- | tr -d '"\r' || true)"
  ENV_DB="$(grep -E '^IRIVM_DB_PATH=' "${ENV_FILE}" | tail -n 1 | cut -d'=' -f2- | tr -d '"\r' || true)"
  [[ -n "${ENV_PORT}" ]] && PORT="${ENV_PORT}"
  [[ -n "${ENV_DB}" ]] && DB_PATH="${ENV_DB}"
fi

read_app_version() {
  local ver_file="$1"
  if [[ -f "${ver_file}" ]]; then
    python3 - "${ver_file}" <<'PY' 2>/dev/null || echo "unknown"
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.M)
print(m.group(1) if m else "unknown")
PY
  else
    echo "unknown"
  fi
}

read_build_commit() {
  local info_file="$1"
  if [[ -f "${info_file}" ]]; then
    python3 - "${info_file}" <<'PY' 2>/dev/null || echo ""
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    print(data.get("commit_sha", ""))
except Exception:
    print("")
PY
  else
    echo ""
  fi
}

FROM_VERSION="$(read_app_version "${INSTALL_DIR}/backend/app/version.py")"
FROM_COMMIT="$(read_build_commit "${INSTALL_DIR}/backend/BUILD_INFO.json")"
BACKUP_ID=""
STAGE_DIR=""

write_status() {
  local state="$1"
  local phase="$2"
  local progress="$3"
  local message="$4"
  local err="${5:-}"
  local finished="${6:-}"
  python3 - "${STATUS_FILE}" "${ACTION}" "${state}" "${phase}" "${progress}" "${message}" "${err}" "${FROM_VERSION}" "${TO_VERSION}" "${STARTED_AT}" "${finished}" "${BACKUP_ID}" "${CHANNEL}" "${TARGET}" <<'PY'
import json, os, sys
path, action, state, phase, progress, message, err, from_ver, to_ver, started, finished, backup_id, channel, target = sys.argv[1:]
payload = {
    "action": action,
    "state": state,
    "phase": phase,
    "progress": int(progress),
    "message": message,
    "error": err,
    "from_version": from_ver,
    "to_version": to_ver,
    "channel": channel,
    "target": target,
    "backup_id": backup_id,
    "started_at": started,
    "finished_at": finished or None,
}
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(payload, f, indent=2)
os.replace(tmp, path)
PY
}

cleanup() {
  if [[ -n "${STAGE_DIR}" && -d "${STAGE_DIR}" ]]; then
    rm -rf "${STAGE_DIR}" || true
  fi
}
trap cleanup EXIT

fail_with() {
  local msg="$1"
  echo "[ERROR] ${msg}"
  write_status "failed" "failed" 100 "${msg}" "${msg}" "$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  exit 1
}

wait_for_health() {
  local timeout="$1"
  local i=0
  while (( i < timeout )); do
    if systemctl is-active --quiet "${SERVICE_NAME}" 2>/dev/null; then
      if curl -fsS --max-time 2 "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
        return 0
      fi
    fi
    sleep 1
    i=$((i + 1))
  done
  return 1
}

backup_sqlite_safe() {
  local src="$1"
  local dst="$2"
  if [[ ! -f "${src}" ]]; then
    return 0
  fi
  python3 - "${src}" "${dst}" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
src_conn = sqlite3.connect(src)
dst_conn = sqlite3.connect(dst)
with dst_conn:
    src_conn.backup(dst_conn)
dst_conn.close()
src_conn.close()
PY
}

prune_backups() {
  python3 - "${BACKUPS_DIR}" "${MAX_BACKUPS}" <<'PY'
import os, shutil, sys
root, keep = sys.argv[1], int(sys.argv[2])
if not os.path.isdir(root):
    sys.exit(0)
dirs = sorted(
    [d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))],
    reverse=True,
)
for old in dirs[keep:]:
    shutil.rmtree(os.path.join(root, old), ignore_errors=True)
PY
}

perform_restore_from_backup() {
  local bdir="$1"
  local restore_db_flag="$2"
  echo "=== Restoring backend from backup: ${bdir} ==="
  rm -rf "${INSTALL_DIR}/backend.broken" || true
  if [[ -d "${INSTALL_DIR}/backend" ]]; then
    mv "${INSTALL_DIR}/backend" "${INSTALL_DIR}/backend.broken"
  fi
  cp -a "${bdir}/backend" "${INSTALL_DIR}/backend"
  rm -rf "${INSTALL_DIR}/backend.broken" || true

  if [[ "${restore_db_flag}" == "true" && -f "${bdir}/iriv_manager.db" ]]; then
    echo "=== Restoring SQLite database from backup ==="
    cp -f "${bdir}/iriv_manager.db" "${DB_PATH}"
    rm -f "${DB_PATH}-wal" "${DB_PATH}-shm" || true
  fi
}

# ── ROLLBACK FLOW ──────────────────────────────────────────────────────────────
if [[ "${ACTION}" == "rollback" ]]; then
  if [[ -z "${ROLLBACK_ID}" || ! "${ROLLBACK_ID}" =~ ^[a-zA-Z0-9._-]+$ ]]; then
    fail_with "Invalid backup ID for rollback."
  fi
  BACKUP_DIR="${BACKUPS_DIR}/${ROLLBACK_ID}"
  if [[ ! -f "${BACKUP_DIR}/backend/app/main.py" ]]; then
    fail_with "Backup '${ROLLBACK_ID}' not found or incomplete."
  fi
  BACKUP_ID="${ROLLBACK_ID}"
  TO_VERSION="$(read_app_version "${BACKUP_DIR}/backend/app/version.py")"

  echo "=== [Rollback] Restoring backup ${ROLLBACK_ID} (version ${TO_VERSION}) ==="
  write_status "running" "restoring" 35 "Restoring files from backup ${ROLLBACK_ID}..."
  perform_restore_from_backup "${BACKUP_DIR}" "${RESTORE_DB}"

  write_status "running" "restarting" 70 "Restarting ${SERVICE_NAME}..."
  systemctl restart "${SERVICE_NAME}" || true

  write_status "running" "verifying_health" 85 "Waiting for IRIV Manager health check..."
  if wait_for_health "${HEALTH_TIMEOUT_SEC}"; then
    echo "=== [Rollback] Succeeded! Version ${TO_VERSION} is healthy ==="
    write_status "succeeded" "completed" 100 "Rolled back to version ${TO_VERSION}" "" "$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
    exit 0
  else
    journalctl -u "${SERVICE_NAME}" -n 25 --no-pager || true
    fail_with "Service failed health check after rollback to ${ROLLBACK_ID}."
  fi
fi

# ── UPDATE FLOW ────────────────────────────────────────────────────────────────
echo "=== [1/7] Pre-flight checks ==="
write_status "running" "preflight" 10 "Checking disk space and prerequisites..."

if [[ "${EUID}" -ne 0 ]]; then
  fail_with "Updater must run as root."
fi

AVAIL_MB="$(df -Pm "${INSTALL_DIR}" | awk 'NR==2 {print $4}')"
if [[ -z "${AVAIL_MB}" || "${AVAIL_MB}" -lt "${MIN_FREE_MB}" ]]; then
  fail_with "Insufficient disk space (${AVAIL_MB:-0} MB free, requires at least ${MIN_FREE_MB} MB)."
fi

if [[ -z "${TARBALL_URL}" ]]; then
  if [[ "${CHANNEL}" == "release" ]]; then
    TARBALL_URL="https://github.com/${REPO}/archive/refs/tags/${TARGET}.tar.gz"
  else
    TARBALL_URL="https://github.com/${REPO}/archive/refs/heads/${TARGET}.tar.gz"
  fi
fi

echo "=== [2/7] Downloading update package from ${TARBALL_URL} ==="
write_status "running" "downloading" 25 "Downloading update package (${TARGET})..."

STAGE_DIR="$(mktemp -d /tmp/iriv-update-XXXXXX)"
ARCHIVE_PATH="${STAGE_DIR}/update.tar.gz"

if ! curl -fsSL --retry 2 --connect-timeout 15 --max-time 180 -o "${ARCHIVE_PATH}" "${TARBALL_URL}"; then
  fail_with "Failed to download update archive from ${TARBALL_URL}."
fi

if [[ -n "${EXPECTED_SHA256}" ]]; then
  echo "=== Verifying SHA256 checksum ==="
  ACTUAL_SHA256="$(sha256sum "${ARCHIVE_PATH}" | awk '{print $1}')"
  if [[ "${ACTUAL_SHA256,,}" != "${EXPECTED_SHA256,,}" ]]; then
    fail_with "SHA256 checksum mismatch (expected ${EXPECTED_SHA256}, got ${ACTUAL_SHA256})."
  fi
fi

echo "=== [3/7] Extracting and verifying package integrity ==="
write_status "running" "verifying" 40 "Extracting and verifying update files..."

EXTRACT_DIR="${STAGE_DIR}/extracted"
mkdir -p "${EXTRACT_DIR}"
if ! tar -xzf "${ARCHIVE_PATH}" -C "${EXTRACT_DIR}"; then
  fail_with "Failed to extract update archive (corrupted tar.gz)."
fi

SRC_ROOT=""
if [[ -f "${EXTRACT_DIR}/backend/app/main.py" ]]; then
  SRC_ROOT="${EXTRACT_DIR}"
else
  for candidate in "${EXTRACT_DIR}"/*; do
    if [[ -d "${candidate}" && -f "${candidate}/backend/app/main.py" ]]; then
      SRC_ROOT="${candidate}"
      break
    fi
  done
fi

if [[ -z "${SRC_ROOT}" ]]; then
  fail_with "Downloaded package is missing backend/app/main.py."
fi
if [[ ! -f "${SRC_ROOT}/backend/requirements.txt" ]]; then
  fail_with "Downloaded package is missing backend/requirements.txt."
fi
if [[ ! -f "${SRC_ROOT}/backend/static/index.html" ]]; then
  fail_with "Downloaded package is missing prebuilt frontend (backend/static/index.html)."
fi

NEW_VERSION="$(read_app_version "${SRC_ROOT}/backend/app/version.py")"
if [[ -n "${NEW_VERSION}" && "${NEW_VERSION}" != "unknown" ]]; then
  TO_VERSION="${NEW_VERSION}"
fi
echo "Verified package: version=${TO_VERSION} (current=${FROM_VERSION})"

echo "=== [4/7] Checking Python dependencies ==="
write_status "running" "installing" 55 "Updating Python dependencies if needed..."

NEED_PIP="true"
if [[ -f "${INSTALL_DIR}/backend/requirements.txt" && -d "${INSTALL_DIR}/venv" ]]; then
  OLD_REQ_HASH="$(sha256sum "${INSTALL_DIR}/backend/requirements.txt" | awk '{print $1}')"
  NEW_REQ_HASH="$(sha256sum "${SRC_ROOT}/backend/requirements.txt" | awk '{print $1}')"
  if [[ "${OLD_REQ_HASH}" == "${NEW_REQ_HASH}" ]]; then
    NEED_PIP="false"
    echo "requirements.txt unchanged; skipping pip install."
  fi
fi

if [[ "${NEED_PIP}" == "true" ]]; then
  if [[ ! -d "${INSTALL_DIR}/venv" ]]; then
    python3 -m venv "${INSTALL_DIR}/venv"
  fi
  if ! "${INSTALL_DIR}/venv/bin/pip" install --no-cache-dir -r "${SRC_ROOT}/backend/requirements.txt"; then
    fail_with "Failed to install Python dependencies from requirements.txt."
  fi
fi

echo "=== [5/7] Creating backup of current installation ==="
write_status "running" "backing_up" 68 "Backing up current version (${FROM_VERSION}) and database..."

TS="$(date -u +"%Y%m%dT%H%M%SZ")"
SAFE_VER="$(echo "${FROM_VERSION}" | tr -cd 'a-zA-Z0-9._-')"
BACKUP_ID="${TS}-${SAFE_VER:-unknown}"
BACKUP_DIR="${BACKUPS_DIR}/${BACKUP_ID}"
mkdir -p "${BACKUP_DIR}"

if [[ -d "${INSTALL_DIR}/backend" ]]; then
  cp -a "${INSTALL_DIR}/backend" "${BACKUP_DIR}/backend"
fi
backup_sqlite_safe "${DB_PATH}" "${BACKUP_DIR}/iriv_manager.db"

python3 - "${BACKUP_DIR}/metadata.json" "${BACKUP_ID}" "${FROM_VERSION}" "${FROM_COMMIT}" "${TS}" "${TO_VERSION}" <<'PY'
import json, sys
path, bid, ver, sha, ts, target_ver = sys.argv[1:]
with open(path, "w", encoding="utf-8") as f:
    json.dump({
        "id": bid,
        "version": ver,
        "commit_sha": sha,
        "created_at": ts,
        "before_updating_to": target_ver,
    }, f, indent=2)
PY

echo "=== [6/7] Swapping application files & updating deploy configs ==="
write_status "running" "installing" 78 "Installing new application files..."

rm -rf "${INSTALL_DIR}/backend.new"
cp -a "${SRC_ROOT}/backend" "${INSTALL_DIR}/backend.new"

# Write BUILD_INFO.json into new backend
python3 - "${INSTALL_DIR}/backend.new/BUILD_INFO.json" "${TO_VERSION}" "${COMMIT_SHA}" "${CHANNEL}" "${TARGET}" "${REPO}" <<'PY'
import json, sys
from datetime import datetime, timezone
path, ver, sha, channel, target, repo = sys.argv[1:]
with open(path, "w", encoding="utf-8") as f:
    json.dump({
        "version": ver,
        "commit_sha": sha,
        "channel": channel,
        "target": target,
        "branch": target if channel == "branch" else "main",
        "repo": repo,
        "installed_at": datetime.now(timezone.utc).isoformat(),
        "updated_via": "web-updater",
    }, f, indent=2)
PY

# Atomic directory swap
rm -rf "${INSTALL_DIR}/backend.old"
if [[ -d "${INSTALL_DIR}/backend" ]]; then
  mv "${INSTALL_DIR}/backend" "${INSTALL_DIR}/backend.old"
fi
mv "${INSTALL_DIR}/backend.new" "${INSTALL_DIR}/backend"
rm -rf "${INSTALL_DIR}/backend.old"

# Refresh updater script & systemd unit safely (inode replacement via mv)
mkdir -p "${INSTALL_DIR}/deploy"
if [[ -f "${SRC_ROOT}/deploy/update.sh" ]]; then
  cp "${SRC_ROOT}/deploy/update.sh" "${INSTALL_DIR}/deploy/update.sh.new"
  chmod +x "${INSTALL_DIR}/deploy/update.sh.new"
  mv -f "${INSTALL_DIR}/deploy/update.sh.new" "${INSTALL_DIR}/deploy/update.sh"
fi

if [[ -f "${SRC_ROOT}/deploy/78-iriv-manager-mm-ignore.rules" ]]; then
  UDEV_CHANGED="false"
  if [[ -f /etc/udev/rules.d/99-iriv-manager-mm-ignore.rules ]]; then
    rm -f /etc/udev/rules.d/99-iriv-manager-mm-ignore.rules || true
    UDEV_CHANGED="true"
  fi
  if ! cmp -s "${SRC_ROOT}/deploy/78-iriv-manager-mm-ignore.rules" /etc/udev/rules.d/78-iriv-manager-mm-ignore.rules 2>/dev/null; then
    cp "${SRC_ROOT}/deploy/78-iriv-manager-mm-ignore.rules" /etc/udev/rules.d/78-iriv-manager-mm-ignore.rules
    UDEV_CHANGED="true"
  fi
  if [[ "${UDEV_CHANGED}" == "true" ]]; then
    udevadm control --reload-rules || true
    udevadm trigger || true
  fi
fi

if [[ -f "${SRC_ROOT}/deploy/${SERVICE_NAME}" ]]; then
  if ! cmp -s "${SRC_ROOT}/deploy/${SERVICE_NAME}" "/etc/systemd/system/${SERVICE_NAME}" 2>/dev/null; then
    cp "${SRC_ROOT}/deploy/${SERVICE_NAME}" "/etc/systemd/system/${SERVICE_NAME}"
    systemctl daemon-reload
  fi
fi

# Ensure GPIO 6 Mini PCIe power & I2C kernel boot parameters are enabled under [all]
for boot_cfg in /boot/firmware/config.txt /boot/config.txt; do
  if [[ -f "${boot_cfg}" ]]; then
    NEED_GPIO="false"
    NEED_I2C="false"
    if ! grep -q "^gpio=6=op,dh" "${boot_cfg}" 2>/dev/null; then
      NEED_GPIO="true"
    fi
    if ! grep -qE "^dtparam=i2c_arm=on" "${boot_cfg}" 2>/dev/null; then
      NEED_I2C="true"
    fi
    if [[ "${NEED_GPIO}" == "true" || "${NEED_I2C}" == "true" ]]; then
      printf "\n[all]\n" >> "${boot_cfg}" || true
      if [[ "${NEED_GPIO}" == "true" ]]; then
        printf "# Enable Cytron IRIV Series Mini PCIe 4G LTE power on boot\ngpio=6=op,dh\n" >> "${boot_cfg}" || true
      fi
      if [[ "${NEED_I2C}" == "true" ]]; then
        printf "# Enable I2C-1 bus for IRIV OLED Display\ndtparam=i2c_arm=on\n" >> "${boot_cfg}" || true
      fi
    fi
    break
  fi
done
if [[ -d /etc/modules-load.d && ! -f /etc/modules-load.d/iriv-i2c.conf ]]; then
  echo "i2c-dev" > /etc/modules-load.d/iriv-i2c.conf || true
fi
modprobe i2c-dev 2>/dev/null || true

echo "=== [7/7] Restarting ${SERVICE_NAME} and verifying health ==="
write_status "running" "restarting" 88 "Restarting ${SERVICE_NAME}..."
systemctl restart "${SERVICE_NAME}" || true

write_status "running" "verifying_health" 94 "Waiting for IRIV Manager health check on port ${PORT}..."
if wait_for_health "${HEALTH_TIMEOUT_SEC}"; then
  prune_backups
  echo "=== Update succeeded! Running version ${TO_VERSION} ==="
  write_status "succeeded" "completed" 100 "Updated successfully to version ${TO_VERSION}" "" "$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  exit 0
else
  echo "!!! Health check failed after ${HEALTH_TIMEOUT_SEC}s! Initiating automatic rollback !!!"
  journalctl -u "${SERVICE_NAME}" -n 30 --no-pager || true
  write_status "running" "rolling_back" 95 "Health check failed; rolling back to ${FROM_VERSION}..."

  perform_restore_from_backup "${BACKUP_DIR}" "true"
  systemctl restart "${SERVICE_NAME}" || true
  wait_for_health 25 || true

  ERR_MSG="New version (${TO_VERSION}) failed health check; automatically rolled back to ${FROM_VERSION}."
  echo "=== ${ERR_MSG} ==="
  write_status "rolled_back" "rolled_back" 100 "${ERR_MSG}" "${ERR_MSG}" "$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  exit 2
fi
