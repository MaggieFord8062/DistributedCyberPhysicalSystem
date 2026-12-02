
#!/usr/bin/env bash
set -u

HMI_IP="192.168.5.82"
SENSEHAT_IP="192.168.5.83"
NAS_IP="192.168.5.254"

echo "===================================="
echo " Distributed Cyber-Physical System Network Audit"
echo "===================================="

echo
echo "1. Network interfaces and IP addresses"
ip -br addr

echo
echo "2. Default route"
ip route

echo
echo "3. Connectivity checks"
for IP in "${HMI_IP}" "${SENSEHAT_IP}" "${NAS_IP}"; do
    echo
    echo "Checking ${IP}..."
    ping -c 2 -W 2 "${IP}" || true
done

echo
echo "4. Listening TCP and UDP sockets"
sudo ss -tulpn

echo
echo "5. Established TCP connections"
sudo ss -tnap state established

echo
echo "6. Relevant project ports"
sudo ss -tulpn | grep -E ':(2049|5091|5092|5093|5094|5095|8090|5432)([[:space:]]|$)' || true

echo
echo "7. Relevant running Python processes"
pgrep -af 'sensor_server|event_server|heartbeat_client|command_client|command_server|event_client|app.py' || true

echo
echo "8. NAS mount status"
findmnt /mnt/team_nas || true

echo
echo "9. NAS filesystem usage"
df -hT /mnt/team_nas || true

echo
echo "10. Ethernet link information"
if command -v ethtool >/dev/null 2>&1; then
    INTERFACE="$(ip route show default | awk '{print $5; exit}')"
    if [ -n "${INTERFACE}" ]; then
        sudo ethtool "${INTERFACE}" || true
    else
        echo "No default network interface found."
    fi
else
    echo "ethtool is not installed."
fi

echo
echo "11. Recent network traffic (15 seconds)"
if command -v tcpdump >/dev/null 2>&1; then
    INTERFACE="$(ip route show default | awk '{print $5; exit}')"
    if [ -n "${INTERFACE}" ]; then
        sudo timeout 15 tcpdump -i "${INTERFACE}" -nn \
            'tcp port 5091 or tcp port 5093 or tcp port 5094 or udp port 5092 or tcp port 2049' \
            || true
    fi
else
    echo "tcpdump is not installed."
fi

echo
echo "Audit completed."
