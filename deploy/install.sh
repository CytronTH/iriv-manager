#!/usr/bin/env bash
set -euo pipefail

# IRIV Pi Cellular Manager Installer for Raspberry Pi OS (Bookworm & Bullseye)
# Usage: sudo bash deploy/install.sh [--port 8080] [--password mypassword]

INSTALL_DIR="/opt/iriv-cellular-manager"
ENV_FILE="/etc/iriv-cellular-manager.env"
SERVICE_NAME="iriv-cellular-manager.service"
PORT="8080"
ADMIN_PASS=""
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

echo "=== [1/6] Installing system packages (python3-venv, gpiod) ==="
apt-get update -y
apt-get install -y python3 python3-venv python3-pip gpiod

echo "=== [2/6] Configuring IRIV PiControl Mini PCIe Power (GPIO 6) ==="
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
fi

# Drive GPIO 6 High immediately so the modem powers on right away
if command -v gpioset >/dev/null 2>&1; then
  gpioset gpiochip0 6=1 2>/dev/null || gpioset -t0 -c gpiochip0 6=1 2>/dev/null || true
fi

echo "=== [3/6] Installing ModemManager udev ignore rule (Quectel / SIMCom) ==="
cp "${SRC_DIR}/deploy/99-iriv-cellular-mm-ignore.rules" /etc/udev/rules.d/99-iriv-cellular-mm-ignore.rules
udevadm control --reload-rules || true
udevadm trigger || true

echo "=== [4/6] Copying application files to ${INSTALL_DIR} ==="
mkdir -p "${INSTALL_DIR}"
rm -rf "${INSTALL_DIR}/backend"
cp -r "${SRC_DIR}/backend" "${INSTALL_DIR}/backend"
mkdir -p "${INSTALL_DIR}/data"

if [[ ! -f "${INSTALL_DIR}/backend/static/index.html" ]]; then
  echo "WARNING: Prebuilt frontend static bundle not found at backend/static/index.html."
  if command -v npm >/dev/null 2>&1 && [[ -d "${SRC_DIR}/frontend" ]]; then
    echo "Building frontend bundle with npm..."
    (cd "${SRC_DIR}/frontend" && npm ci && npm run build)
    cp -r "${SRC_DIR}/backend/static" "${INSTALL_DIR}/backend/static"
  else
    echo "Build the frontend first on your dev machine (`cd frontend && npm install && npm run build`) before deploying."
  fi
fi

echo "=== [5/6] Setting up Python virtual environment ==="
if [[ ! -d "${INSTALL_DIR}/venv" ]]; then
  python3 -m venv "${INSTALL_DIR}/venv"
fi
"${INSTALL_DIR}/venv/bin/pip" install --upgrade pip
"${INSTALL_DIR}/venv/bin/pip" install -r "${INSTALL_DIR}/backend/requirements.txt"

if [[ -z "${ADMIN_PASS}" && ! -f "${ENV_FILE}" ]]; then
  read -r -s -p "Set initial Admin password (leave blank for default 'irivadmin'): " ADMIN_PASS
  echo ""
fi
ADMIN_PASS="${ADMIN_PASS:-irivadmin}"

if [[ ! -f "${ENV_FILE}" ]]; then
  cat > "${ENV_FILE}" <<EOF
PICM_HOST=0.0.0.0
PICM_PORT=${PORT}
PICM_MODE=hardware
PICM_DB_PATH=${INSTALL_DIR}/data/cellular_manager.db
PICM_STATIC_DIR=${INSTALL_DIR}/backend/static
PICM_ADMIN_USER=admin
PICM_ADMIN_PASSWORD=${ADMIN_PASS}
PICM_SERIAL_PORT=auto
PICM_SERIAL_BAUD=115200
PICM_GPIO_CHIP=gpiochip0
PICM_GPIO_PIN=6
PICM_GPIO_PULSE_SEC=3.0
EOF
  chmod 600 "${ENV_FILE}"
  echo "Created ${ENV_FILE}"
else
  echo "Keeping existing ${ENV_FILE}"
fi

echo "=== [6/6] Enabling and starting systemd service ==="
cp "${SRC_DIR}/deploy/${SERVICE_NAME}" "/etc/systemd/system/${SERVICE_NAME}"
systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

IP_ADDR="$(hostname -I | awk '{print $1}')"
echo ""
echo "================================================================="
echo " IRIV Pi Cellular Manager installed successfully!"
echo " Open in browser: http://${IP_ADDR:-<iriv-ip>}:${PORT}"
echo " Service status : sudo systemctl status ${SERVICE_NAME}"
echo " Service logs   : sudo journalctl -u ${SERVICE_NAME} -f"
echo "================================================================="
