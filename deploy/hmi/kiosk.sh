
#!/usr/bin/env bash
set -euo pipefail

URL="http://localhost:8090"

# Find the installed Chromium browser.
BROWSER="$(command -v chromium || command -v chromium-browser || true)"

if [ -z "${BROWSER}" ]; then
    echo "Error: Chromium is not installed."
    exit 1
fi

# Wait for the HMI dashboard to become available.
DASHBOARD_READY=false

for _ in $(seq 1 90); do
    if curl --silent --fail --output /dev/null "${URL}"; then
        DASHBOARD_READY=true
        break
    fi

    sleep 2
done

if [ "${DASHBOARD_READY}" = false ]; then
    echo "Error: Dashboard did not become available."
    exit 1
fi

# Open the dashboard in full-screen kiosk mode.
exec "${BROWSER}" \
    --kiosk \
    --noerrdialogs \
    --disable-infobars \
    --password-store=basic \
    --incognito \
    "${URL}"
