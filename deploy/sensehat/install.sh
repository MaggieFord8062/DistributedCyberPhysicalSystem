
#!/usr/bin/env bash
set -euo pipefail

# This script must be run with sudo.
if [ "$(id -u)" -ne 0 ]; then
    echo "Please run this script with sudo."
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RUN_USER="${SUDO_USER:-admin}"

# Create a service template for additional Sense HAT processes.
sed \
    -e "s|__REPO_DIR__|${REPO_DIR}|g" \
    -e "s|__RUN_USER__|${RUN_USER}|g" \
    "${REPO_DIR}/deploy/sensehat/cps@.service" \
    > /etc/systemd/system/cps@.service

systemctl daemon-reload

# Only install the two services that are not already managed.
for name in event_server command_client; do
    systemctl enable --now "cps@${name}.service"
done

echo "Sense HAT deployment completed."
echo "Existing sensor-server and heartbeat-client services were left unchanged."
