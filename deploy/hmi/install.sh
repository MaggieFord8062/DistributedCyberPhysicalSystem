
#!/usr/bin/env bash
set -euo pipefail

# This script must be run as the normal admin user, not root.
if [ "$(id -u)" -eq 0 ]; then
    echo "Please run this script as admin, without sudo."
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "${REPO_DIR}"

# Create the local environment file if it does not exist.
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env from .env.example."
fi

# Make sure Docker starts automatically after reboot.
sudo systemctl enable --now docker

# Check whether the existing dashboard container is present.
if sudo docker container inspect hmi-dashboard >/dev/null 2>&1; then
    echo "Found existing hmi-dashboard container."
    echo "It will be replaced using Docker Compose."
    sudo docker rm -f hmi-dashboard
fi

# Build and start the dashboard.
sudo docker compose up -d --build

# Make the kiosk startup script executable.
chmod +x deploy/hmi/kiosk.sh

# Configure the dashboard to open automatically at desktop login.
mkdir -p "${HOME}/.config/autostart"

sed "s|__REPO_DIR__|${REPO_DIR}|g" \
    deploy/hmi/cps-kiosk.desktop \
    > "${HOME}/.config/autostart/cps-kiosk.desktop"

echo "HMI deployment completed."
