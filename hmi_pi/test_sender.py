from datetime import datetime, timezone
import json
import os
import socket

HOST = os.getenv("HMI_HOST", "127.0.0.1")
PORT = int(os.getenv("HMI_TCP_PORT", "5091"))

payload = {
    "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
    "temperature": 23.5,
    "humidity": 45.2,
    "pressure": 1013.25,
}

with socket.create_connection((HOST, PORT), timeout=5) as sock:
    sock.sendall(json.dumps(payload).encode("utf-8"))

print("Successfully sent test sensor data to HMI server!")