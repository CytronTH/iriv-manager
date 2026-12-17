#!/usr/bin/env bash
set -euo pipefail

# One-line installer & updater for IRIV Manager on Cytron IRIV Series (PiControl / EdgeAI — Raspberry Pi OS)
#
# Quick install (default port 8080):
#   curl -fsSL https://raw.githubusercontent.com/CytronTH/iriv-manager/main/deploy/bootstrap.sh | sudo bash
#
# Custom port / password / Node-RED policy (--keep-nodered or --disable-nodered) / auto-reboot:
#   curl -fsSL https://raw.githubusercontent.com/CytronTH/iriv-manager/main/deploy/bootstrap.sh | sudo bash -s -- --port 8080 --password mypass --keep-nodered --reboot

REPO_URL="${IRIVM_REPO_URL:-https://github.com/CytronTH/iriv-manager.git}"
REPO_BRANCH="${IRIVM_REPO_BRANCH:-main}"
SRC_DIR="${IRIVM_SRC_DIR:-/opt/iriv-manager-src}"
AUTO_REBOOT="false"
INSTALL_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --reboot)
      AUTO_REBOOT="true"
      shift
      ;;
    --branch)
      REPO_BRANCH="$2"
      shift 2
      ;;
    --repo)
      REPO_URL="$2"
      shift 2
      ;;
    *)
      INSTALL_ARGS+=("$1")
      shift
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root (e.g. curl -fsSL ... | sudo bash)"
  exit 1
fi

echo "=== [Bootstrap] Ensuring git is installed ==="
if ! command -v git >/dev/null 2>&1; then
  apt-get update --allow-releaseinfo-change -y || apt-get update -y || true
  apt-get install -y --no-upgrade git
fi

echo "=== [Bootstrap] Fetching IRIV Manager (${REPO_BRANCH}) ==="
if [[ -d "${SRC_DIR}/.git" ]]; then
  git -C "${SRC_DIR}" fetch --depth 1 origin "${REPO_BRANCH}"
  git -C "${SRC_DIR}" checkout -B "${REPO_BRANCH}" "origin/${REPO_BRANCH}"
else
  rm -rf "${SRC_DIR}"
  git clone --depth 1 --branch "${REPO_BRANCH}" "${REPO_URL}" "${SRC_DIR}"
fi

echo "=== [Bootstrap] Running deploy/install.sh ==="
bash "${SRC_DIR}/deploy/install.sh" ${INSTALL_ARGS[@]+"${INSTALL_ARGS[@]}"}

if [[ "${AUTO_REBOOT}" == "true" ]]; then
  echo "=== [Bootstrap] Rebooting Cytron IRIV device in 5 seconds... ==="
  sleep 5
  reboot
else
  echo ""
  echo "Tip: Reboot once (sudo reboot) if this is the first install so GPIO 6 boot config takes full effect."
fi
