#!/usr/bin/env bash
set -euo pipefail

# IRIV Manager Installer for Cytron IRIV PiControl (Raspberry Pi OS Bookworm & Bullseye)
# Usage: sudo bash deploy/install.sh [--port 8080] [--password mypassword] [--keep-nodered]

INSTALL_DIR="/opt/iriv-manager"
ENV_FILE="/etc/iriv-manager.env"
SERVICE_NAME="iriv-manager.service"
PORT="8080"
ADMIN_PASS=""
KEEP_NODERED="false"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)
      PORT="$2"
      shift 2
      ;;
    --password)
      ADMIN_PASS="$2"
      shift 2
      ;;
    --keep-nodered)
      KEEP_NODERED="true"
      shift
      ;;
    *)
      echo "Unknown option: $1"
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo bash deploy/install.sh"
  exit 1
fi

echo "=== [1/7] Installing system packages (python3-venv, gpiod, i2c-tools, libqmi-utils, libmbim-utils, dnsmasq-base, iptables, curl) ==="
apt-get update --allow-releaseinfo-change -y || apt-get update -y || true
MISSING_PKGS=()
for pkg in python3 python3-venv python3-pip gpiod i2c-tools libqmi-utils libmbim-utils dnsmasq-base iptables curl; do
  if ! dpkg -s "${pkg}" >/dev/null 2>&1; then
    MISSING_PKGS+=("${pkg}")
  fi
done
if [[ ${#MISSING_PKGS[@]} -gt 0 ]]; then
  echo "Installing missing packages: ${MISSING_PKGS[*]}"
  apt-get install -y --no-upgrade "${MISSING_PKGS[@]}"
else
  echo "All required system packages are already installed."
fi

echo "=== [2/7] Installing cloudflared (Cloudflare Tunnel for Remote Support) ==="
if ! command -v cloudflared >/dev/null 2>&1; then
  ARCH="$(dpkg --print-architecture)"
  CF_BIN=""
  case "${ARCH}" in
    arm64) CF_BIN="cloudflared-linux-arm64" ;;
    armhf) CF_BIN="cloudflared-linux-armhf" ;;
    amd64) CF_BIN="cloudflared-linux-amd64" ;;
    *) CF_BIN="" ;;
  esac
  if [[ -n "${CF_BIN}" ]]; then
    CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/${CF_BIN}"
    echo "Downloading ${CF_BIN} from Cloudflare GitHub releases..."
    if curl -fsSL --retry 2 --connect-timeout 15 -o /usr/local/bin/cloudflared "${CF_URL}"; then
      chmod +x /usr/local/bin/cloudflared
      echo "Installed cloudflared: $(/usr/local/bin/cloudflared --version 2>&1 | head -n 1)"
    else
      echo "WARNING: Could not download cloudflared (check internet). Remote Support Quick Tunnel can be enabled later by installing cloudflared."
      rm -f /usr/local/bin/cloudflared
    fi
  else
    echo "WARNING: Unsupported architecture '${ARCH}' for automatic cloudflared install."
  fi
else
  echo "cloudflared already installed: $(cloudflared --version 2>&1 | head -n 1)"
fi

echo "=== [3/7] Configuring IRIV PiControl Mini PCIe Power (GPIO 6) ==="
BOOT_CFG=""
if [[ -f /boot/firmware/config.txt ]]; then
  BOOT_CFG="/boot/firmware/config.txt"
elif [[ -f /boot/config.txt ]]; then
  BOOT_CFG="/boot/config.txt"
fi

if [[ -n "${BOOT_CFG}" ]]; then
  if ! grep -q "^gpio=6=op,dh" "${BOOT_CFG}"; then
    echo "" >> "${BOOT_CFG}"
    echo "# Enable IRIV PiControl Mini PCIe 4G LTE power on boot" >> "${BOOT_CFG}"
    echo "gpio=6=op,dh" >> "${BOOT_CFG}"
    echo "Added gpio=6=op,dh to ${BOOT_CFG}"
  else
    echo "GPIO 6 power-on already configured in ${BOOT_CFG}"
  fi

  if ! grep -qE "^dtparam=i2c_arm=on" "${BOOT_CFG}"; then
    echo "" >> "${BOOT_CFG}"
    echo "# Enable I2C-1 bus for IRIV OLED Display" >> "${BOOT_CFG}"
    echo "dtparam=i2c_arm=on" >> "${BOOT_CFG}"
    echo "Added dtparam=i2c_arm=on to ${BOOT_CFG}"
  else
    echo "I2C ARM bus already enabled in ${BOOT_CFG}"
  fi
fi

mkdir -p /etc/modules-load.d
if [[ ! -f /etc/modules-load.d/iriv-i2c.conf ]]; then
  echo "i2c-dev" > /etc/modules-load.d/iriv-i2c.conf
fi
modprobe i2c-dev 2>/dev/null || true

DETECTED_GPIO_CHIP="gpiochip0"
if command -v gpiodetect >/dev/null 2>&1; then
  RP1_CHIP="$(gpiodetect 2>/dev/null | awk '/pinctrl-rp1/{print $1; exit}')"
  BCM_CHIP="$(gpiodetect 2>/dev/null | awk '/pinctrl-bcm2711|pinctrl-bcm2835/{print $1; exit}')"
  if [[ -n "${RP1_CHIP}" ]]; then
    DETECTED_GPIO_CHIP="${RP1_CHIP}"
  elif [[ -n "${BCM_CHIP}" ]]; then
    DETECTED_GPIO_CHIP="${BCM_CHIP}"
  fi
fi

if command -v gpioset >/dev/null 2>&1; then
  gpioset "${DETECTED_GPIO_CHIP}" 6=1 2>/dev/null || gpioset -t0 -c "${DETECTED_GPIO_CHIP}" 6=1 2>/dev/null || true
fi

echo "=== [4/7] Installing ModemManager udev ignore rule (Quectel / SIMCom) ==="
cp "${SRC_DIR}/deploy/99-iriv-manager-mm-ignore.rules" /etc/udev/rules.d/99-iriv-manager-mm-ignore.rules
udevadm control --reload-rules || true
udevadm trigger || true

echo "=== [5/7] Copying application files to ${INSTALL_DIR} ==="
mkdir -p "${INSTALL_DIR}" "${INSTALL_DIR}/deploy" "${INSTALL_DIR}/backups"
rm -rf "${INSTALL_DIR}/backend"
cp -r "${SRC_DIR}/backend" "${INSTALL_DIR}/backend"
if [[ -f "${SRC_DIR}/deploy/update.sh" ]]; then
  cp "${SRC_DIR}/deploy/update.sh" "${INSTALL_DIR}/deploy/update.sh"
  chmod +x "${INSTALL_DIR}/deploy/update.sh"
fi
mkdir -p "${INSTALL_DIR}/data"
mkdir -p /var/lib/iriv-manager

GIT_COMMIT=""
GIT_BRANCH="${IRIVM_REPO_BRANCH:-main}"
if command -v git >/dev/null 2>&1 && [[ -d "${SRC_DIR}/.git" ]]; then
  GIT_COMMIT="$(git -C "${SRC_DIR}" rev-parse HEAD 2>/dev/null || true)"
  GIT_BRANCH="$(git -C "${SRC_DIR}" rev-parse --abbrev-ref HEAD 2>/dev/null || echo "${GIT_BRANCH}")"
fi
python3 - "${INSTALL_DIR}/backend/BUILD_INFO.json" "${GIT_COMMIT}" "${GIT_BRANCH}" <<'PY' || true
import json, sys
from datetime import datetime, timezone
path, sha, branch = sys.argv[1:]
with open(path, "w", encoding="utf-8") as f:
    json.dump({
        "commit_sha": sha,
        "branch": branch,
        "channel": "release",
        "repo": "CytronTH/iriv-manager",
        "installed_at": datetime.now(timezone.utc).isoformat(),
        "updated_via": "install.sh",
    }, f, indent=2)
PY

if [[ ! -f "${INSTALL_DIR}/backend/static/index.html" ]]; then
  echo "WARNING: Prebuilt frontend static bundle not found at backend/static/index.html."
  if command -v npm >/dev/null 2>&1 && [[ -d "${SRC_DIR}/frontend" ]]; then
    echo "Building frontend bundle with npm (fresh install for Linux ARM compatibility)..."
    (cd "${SRC_DIR}/frontend" && rm -rf node_modules package-lock.json && npm install && npm run build)
    cp -r "${SRC_DIR}/backend/static" "${INSTALL_DIR}/backend/static"
  else
    echo "Build the frontend first on your dev machine (cd frontend && npm install && npm run build) before deploying."
  fi
fi

echo "=== [6/7] Setting up Python virtual environment ==="
if [[ ! -d "${INSTALL_DIR}/venv" ]]; then
  python3 -m venv "${INSTALL_DIR}/venv"
fi
"${INSTALL_DIR}/venv/bin/pip" install --upgrade pip
"${INSTALL_DIR}/venv/bin/pip" install -r "${INSTALL_DIR}/backend/requirements.txt"

if [[ -z "${ADMIN_PASS}" && ! -f "${ENV_FILE}" ]]; then
  if [[ -r /dev/tty && -w /dev/tty ]]; then
    read -r -s -p "Set initial Admin password (leave blank for default 'irivadmin'): " ADMIN_PASS </dev/tty || true
    echo "" >/dev/tty || true
  fi
fi
ADMIN_PASS="${ADMIN_PASS:-irivadmin}"

if [[ ! -f "${ENV_FILE}" ]]; then
  cat > "${ENV_FILE}" <<EOF
IRIVM_HOST=0.0.0.0
IRIVM_PORT=${PORT}
IRIVM_MODE=hardware
IRIVM_DB_PATH=${INSTALL_DIR}/data/iriv_manager.db
IRIVM_STATIC_DIR=${INSTALL_DIR}/backend/static
IRIVM_ADMIN_USER=admin
IRIVM_ADMIN_PASSWORD=${ADMIN_PASS}
IRIVM_SERIAL_PORT=auto
IRIVM_SERIAL_BAUD=115200
IRIVM_GPIO_CHIP=${DETECTED_GPIO_CHIP}
IRIVM_GPIO_PIN=6
IRIVM_GPIO_PULSE_SEC=3.0
EOF
  chmod 600 "${ENV_FILE}"
  echo "Created ${ENV_FILE}"
else
  echo "Keeping existing ${ENV_FILE}"
fi

echo "=== [7/8] Disabling stock Node-RED service (replaced by IRIV Manager) ==="
if [[ "${KEEP_NODERED}" == "true" ]]; then
  echo "Keeping nodered.service untouched (--keep-nodered specified)."
elif systemctl list-unit-files nodered.service 2>/dev/null | grep -q "^nodered\.service"; then
  systemctl stop nodered.service 2>/dev/null || true
  systemctl disable nodered.service 2>/dev/null || true
  echo "Stopped and disabled nodered.service (you can re-enable it anytime in IRIV Manager Settings)."
else
  echo "nodered.service not installed; skipping."
fi

echo "=== [8/8] Enabling and starting systemd service ==="
cp "${SRC_DIR}/deploy/${SERVICE_NAME}" "/etc/systemd/system/${SERVICE_NAME}"
systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

IP_ADDR="$(hostname -I | awk '{print $1}')"
echo ""
echo "================================================================="
echo " IRIV Manager installed successfully!"
echo " Open in browser: http://${IP_ADDR:-<iriv-ip>}:${PORT}"
echo " Service status : sudo systemctl status ${SERVICE_NAME}"
echo " Service logs   : sudo journalctl -u ${SERVICE_NAME} -f"
echo "================================================================="
