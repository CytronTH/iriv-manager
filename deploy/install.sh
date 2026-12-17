#!/usr/bin/env bash
set -euo pipefail

# IRIV Manager Installer for Cytron IRIV Series (PiControl / EdgeAI — Raspberry Pi OS Bullseye / Bookworm / Trixie)
# Usage: sudo bash deploy/install.sh [--port 8080] [--password mypassword] [--keep-nodered | --disable-nodered]

INSTALL_DIR="/opt/iriv-manager"
ENV_FILE="/etc/iriv-manager.env"
SERVICE_NAME="iriv-manager.service"
PORT="8080"
ADMIN_PASS=""
NODERED_POLICY="auto"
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
      NODERED_POLICY="keep"
      shift
      ;;
    --disable-nodered)
      NODERED_POLICY="disable"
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

echo "=== [1/8] Installing system packages (python3-venv, gpiod, i2c-tools, libqmi-utils, libmbim-utils, dnsmasq-base, iptables, curl) ==="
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

echo "=== [2/8] Installing cloudflared (Cloudflare Tunnel for Remote Support) ==="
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

echo "=== [3/8] Configuring Cytron IRIV Series Mini PCIe Power (GPIO 6) & I2C-1 ==="
BOOT_CFG=""
if [[ -f /boot/firmware/config.txt ]]; then
  BOOT_CFG="/boot/firmware/config.txt"
elif [[ -f /boot/config.txt ]]; then
  BOOT_CFG="/boot/config.txt"
fi

if [[ -n "${BOOT_CFG}" ]]; then
  NEED_GPIO="false"
  NEED_I2C="false"
  if ! grep -q "^gpio=6=op,dh" "${BOOT_CFG}"; then
    NEED_GPIO="true"
  else
    echo "GPIO 6 power-on already configured in ${BOOT_CFG}"
  fi

  if ! grep -qE "^dtparam=i2c_arm=on" "${BOOT_CFG}"; then
    NEED_I2C="true"
  else
    echo "I2C ARM bus already enabled in ${BOOT_CFG}"
  fi

  if [[ "${NEED_GPIO}" == "true" || "${NEED_I2C}" == "true" ]]; then
    echo "" >> "${BOOT_CFG}"
    echo "[all]" >> "${BOOT_CFG}"
    if [[ "${NEED_GPIO}" == "true" ]]; then
      echo "# Enable Cytron IRIV Series Mini PCIe 4G LTE power on boot" >> "${BOOT_CFG}"
      echo "gpio=6=op,dh" >> "${BOOT_CFG}"
      echo "Added gpio=6=op,dh under [all] in ${BOOT_CFG}"
    fi
    if [[ "${NEED_I2C}" == "true" ]]; then
      echo "# Enable I2C-1 bus for IRIV OLED Display" >> "${BOOT_CFG}"
      echo "dtparam=i2c_arm=on" >> "${BOOT_CFG}"
      echo "Added dtparam=i2c_arm=on under [all] in ${BOOT_CFG}"
    fi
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

echo "=== [4/8] Installing ModemManager udev ignore rule (78-iriv-manager-mm-ignore.rules) ==="
cp "${SRC_DIR}/deploy/78-iriv-manager-mm-ignore.rules" /etc/udev/rules.d/78-iriv-manager-mm-ignore.rules
rm -f /etc/udev/rules.d/99-iriv-manager-mm-ignore.rules
udevadm control --reload-rules || true
udevadm trigger || true

echo "=== [5/8] Copying application files to ${INSTALL_DIR} ==="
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

echo "=== [6/8] Setting up Python virtual environment ==="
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
IRIVM_GPIO_CHIP=auto
IRIVM_GPIO_PIN=6
IRIVM_GPIO_PULSE_SEC=3.0
EOF
  chmod 600 "${ENV_FILE}"
  echo "Created ${ENV_FILE}"
else
  echo "Keeping existing ${ENV_FILE}"
fi

echo "=== [7/8] Smart Node-RED Check (policy=${NODERED_POLICY}) ==="
if [[ "${NODERED_POLICY}" == "keep" ]]; then
  echo "Keeping nodered.service untouched (--keep-nodered specified)."
elif ! systemctl list-unit-files nodered.service 2>/dev/null | grep -q "^nodered\.service"; then
  echo "nodered.service not installed; skipping."
elif [[ "${NODERED_POLICY}" == "disable" ]]; then
  systemctl stop nodered.service 2>/dev/null || true
  systemctl disable nodered.service 2>/dev/null || true
  echo "Stopped and disabled nodered.service (--disable-nodered specified; re-enable anytime in IRIV Manager Settings)."
else
  NR_CUSTOM_REPORT="$(python3 - <<'PY' 2>/dev/null || true
import glob, json, os, re

STOCK_TABS = {"misc", "oled", "dashboard", "gpio"}
NON_FUNCTIONAL = {"tab", "comment", "junction", "group", "subflow"}
CUSTOM_NODE_RE = re.compile(
    r"(modbus|ads1115|ads1x15|mcp3008|serial\s*(in|out|request|-port)?|"
    r"^http\s+in$|^http\s+response$|^tcp\s+(in|out|request)$|^udp\s+(in|out)$|"
    r"^websocket\s+(in|out)$|opcua|\bs7\b|bacnet|knx|canbus|"
    r"influxdb|mysql|postgres|sqlite|mongodb|telegram|line-notify)",
    re.IGNORECASE,
)

def is_disabled(node):
    return bool(node.get("d") is True or node.get("disabled") is True)

def is_custom_industrial(node):
    ntype = str(node.get("type") or "").strip()
    if not ntype:
        return False
    ntype_l = ntype.lower()
    # Stock EdgeAI telemetry subscribes to hailo/detections via MQTT
    if ntype_l in ("mqtt in", "mqtt out"):
        topic = str(node.get("topic") or "").strip().lower()
        return topic != "hailo/detections"
    return bool(CUSTOM_NODE_RE.search(ntype))

flow_files = []
for pattern in ("/home/*/.node-red/flows*.json", "/root/.node-red/flows*.json"):
    for path in sorted(glob.glob(pattern)):
        name = os.path.basename(path).lower()
        if "_cred.json" in name or ".iriv-backup-" in name or ".iriv-oled-backup-" in name or name.endswith(".bak"):
            continue
        if os.path.isfile(path) and path not in flow_files:
            flow_files.append(path)

custom_tabs = []
seen_tabs = set()
custom_nodes = 0
for fpath in flow_files:
    try:
        with open(fpath, encoding="utf-8") as f:
            nodes = json.load(f)
        if not isinstance(nodes, list):
            continue
    except Exception:
        continue
    disabled_tab_ids = set()
    custom_tab_ids = set()
    for n in nodes:
        if not isinstance(n, dict) or n.get("type") != "tab":
            continue
        tab_id = str(n.get("id") or "")
        if is_disabled(n):
            if tab_id:
                disabled_tab_ids.add(tab_id)
            continue
        label = str(n.get("label") or n.get("name") or "").strip()
        if label.lower() not in STOCK_TABS:
            if tab_id:
                custom_tab_ids.add(tab_id)
            disp = label or f"Tab {tab_id or 'unnamed'}"
            if disp not in seen_tabs:
                seen_tabs.add(disp)
                custom_tabs.append(disp)
    for n in nodes:
        if not isinstance(n, dict):
            continue
        ntype = str(n.get("type") or "").strip().lower()
        if not ntype or ntype in NON_FUNCTIONAL or is_disabled(n):
            continue
        tab_z = str(n.get("z") or "")
        if tab_z and tab_z in disabled_tab_ids:
            continue
        if (tab_z and tab_z in custom_tab_ids) or is_custom_industrial(n):
            custom_nodes += 1

if custom_tabs or custom_nodes > 0:
    print(f"CUSTOM tabs={','.join(custom_tabs) or 'none'} nodes={custom_nodes}")
else:
    print("STOCK_ONLY")
PY
)"
  if [[ "${NR_CUSTOM_REPORT}" == CUSTOM* ]]; then
    echo "WARNING: Custom Node-RED flows detected (${NR_CUSTOM_REPORT})."
    echo "Keeping nodered.service active so your custom industrial flows continue running."
    echo "IRIV Manager will use Selective Takeover for OLED/Wi-Fi (or pass --disable-nodered to stop it)."
  else
    systemctl stop nodered.service 2>/dev/null || true
    systemctl disable nodered.service 2>/dev/null || true
    echo "Only stock/empty Node-RED flows detected; stopped and disabled nodered.service (re-enable anytime in IRIV Manager Settings)."
  fi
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
