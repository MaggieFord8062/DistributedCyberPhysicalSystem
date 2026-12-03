# Distributed Cyber-Physical System

**Live Sense HAT environmental monitoring on a Raspberry Pi touchscreen, with NAS logging.**

![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-dashboard-000000?logo=flask&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Raspberry Pi](https://img.shields.io/badge/Raspberry%20Pi-Sense%20HAT-A22846?logo=raspberrypi&logoColor=white)

CS 450 Computer Networks · Western Kentucky University · Fall 2026  
Team: Maggie Ford · Pal · Danny Rios

---

## Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Socket allocation](#socket-allocation)
4. [Data and messages](#data-and-messages)
5. [Repository layout](#repository-layout)
6. [Deployment](#deployment)
7. [Operating the system](#operating-the-system)
8. [Demo audit](#demo-audit)
9. [Verification](#verification)
10. [Network rules](#network-rules)
11. [Troubleshooting](#troubleshooting)

---

## Overview

Checking a Sense HAT normally means SSH-ing into the Pi and re-running a command for every reading. This system removes that step. The **Sense HAT Pi** streams temperature, humidity and pressure across the classroom LAN, and the **HMI Pi** shows them live on its touchscreen, together with whether the Sense HAT is online. Every reading is also stored in a **CSV file on the classroom NAS** so past conditions can be reviewed later.

| Node | Role |
| --- | --- |
| **Sense HAT Pi** `192.168.5.83` | Polls the environmental sensors and serves readings, events and heartbeats. Accepts configuration commands. Runs as four `systemd` services. |
| **HMI Pi** `192.168.5.82` | Receives readings, heartbeats and events and shows them on the touchscreen dashboard. Runs in a Docker container. |
| **Classroom NAS** `192.168.5.254` | Provides NFS shared storage for persistent CSV sensor readings. |

**Out of scope:** forecasting of environmental values and an alert/notification system.

---

## Architecture

```mermaid
flowchart LR
    subgraph SH["Sense HAT Pi · 192.168.5.83 · systemd"]
        direction TB
        HAT[["Sense HAT<br/>temperature · humidity · pressure"]]
        SS["sensor_server.py"]
        ES["event_server.py"]
        HB["heartbeat_client.py"]
        CC["command_client.py"]
        HAT --> SS
        HAT --> CC
        SS -->|"#5 UDP 5095 · loopback events"| ES
    end

    subgraph HMI["HMI Pi · 192.168.5.82"]
        direction TB
        subgraph DK["Docker container · hmi-dashboard"]
            APP["app.py<br/>Flask dashboard + socket threads"]
        end
        CS["command_server.py<br/>terminal console"]
        DISPLAY["Touchscreen browser<br/>dashboard"]
    end

    NAS[("Classroom NAS<br/>CSV file via NFS")]

    SS -->|"#1 TCP 5091 · sensor JSON"| APP
    HB -->|"#2 UDP 5092 · heartbeat"| APP
    CS <-->|"#3 TCP 5093 · commands"| CC
    ES -->|"#4 TCP 5094 · events"| APP
    DISPLAY -->|"#6 TCP 8090 · HTTP"| APP
    SS -->|"CSV writes through NFS"| NAS
```

Arrows show the direction data flows. Which side listens and which side connects is in the table below. Both Pis reach each other and the NAS through `eth0` on the classroom switch. Sensor readings are written to the NAS CSV file through the NFS-mounted folder `/mnt/team_nas`.

---

## Socket allocation

| Socket # | Transport | Server node / IP / port | Client node / IP | Service / component | Purpose & payload |
| --- | --- | --- | --- | --- | --- |
| **1** | TCP | Sense HAT Pi `192.168.5.83:5091` | HMI Pi `192.168.5.82` | Sensor data stream<br/>`sensor_server.py` → `app.py` | Newline-delimited JSON reading (`timestamp`, `temperature`, `humidity`, `pressure`) once per reporting interval (default 5 s) |
| **2** | UDP | HMI Pi `192.168.5.82:5092` | Sense HAT Pi `192.168.5.83` | Heartbeat<br/>`heartbeat_client.py` → `app.py` | JSON `{device, status: "ALIVE", timestamp}` every 2 s. The HMI marks the device OFFLINE after 6 s of silence |
| **3** | TCP | HMI Pi `192.168.5.82:5093` | Sense HAT Pi `192.168.5.83` | Command & configuration<br/>`command_server.py` ↔ `command_client.py` | JSON commands `SET_INTERVAL`, `REQUEST_READING`, `DISCONNECT`, each answered with a JSON `{status, message}` response |
| **4** | TCP | Sense HAT Pi `192.168.5.83:5094` | HMI Pi `192.168.5.82` | Event stream<br/>`event_server.py` → `app.py` | Newline-delimited JSON `{timestamp, event, details}` (startup, connection and sensor-error events), displayed in the HMI application logs |
| **5** | UDP | Sense HAT Pi `127.0.0.1:5095` | Sense HAT Pi `127.0.0.1` | Local event bus<br/>`sensor_server.py` → `event_server.py` | Internal JSON events handed from the sensor service to the event service. Loopback only, never leaves the Pi |
| **6** | TCP | HMI Pi `192.168.5.82:8090` | HMI Pi touchscreen browser or any LAN browser | Flask dashboard (HTTP) | `GET /` returns the dashboard page. `GET /api/data` returns the latest state as JSON and is polled every 2 s |

The six application sockets use ports 5091–5095 and 8090. Socket 5 is loopback-only and does not leave the Sense HAT Pi. NFS uses TCP port 2049 for NAS storage. SSH on port 22 is used only for administration.

---

## Data and messages

**Sensor reading** (socket 1)

```json
{"timestamp": "2026-12-01T10:15:02.418", "temperature": 31.42, "humidity": 38.17, "pressure": 1009.86}
```

**Commands** (socket 3)

| Command | Fields | Effect on the Sense HAT Pi |
| --- | --- | --- |
| `SET_INTERVAL` | `interval` (seconds) | Changes how often `sensor_server.py` sends readings. The value is stored in `sensor_settings.json` |
| `REQUEST_READING` | none | Takes a fresh reading and returns it in the response |
| `DISCONNECT` | none | Closes the command channel. The client stays disconnected until it is restarted |

**Events** (sockets 4 and 5): `SENSOR_SERVER_STARTED`, `SENSOR_SERVER_CONNECTED`, `SENSOR_READ_ERROR`

Events are received by the HMI application and displayed in its application logs.

**Planned database tables** (not currently created or populated)

| Table | Columns |
| --- | --- |
| `sensor_readings` | `id`, `timestamp`, `temperature`, `humidity`, `pressure`, `created_at` |
| `system_events` | `id`, `timestamp`, `event_type`, `message`, `created_at` |

The current implementation does not use PostgreSQL. The Sense HAT Pi appends each reading to `/mnt/team_nas/sensor_readings.csv` when the NAS share is mounted. PostgreSQL support is a possible future extension; the planned tables above have not been created or populated.

---

## Repository layout

```text
DistributedCyberPhysicalSystem/
│
├── docker-compose.yml
├── .env.example
│
├── hmi/                              # Runs on the HMI Pi
│   ├── app.py                        # Flask dashboard and network receivers
│   ├── command_server.py             # TCP command server and local Unix socket
│   ├── command_sender.py             # Terminal tool for sending commands
│   ├── templates/
│   │   └── index.html                # Touchscreen dashboard interface
│   ├── Dockerfile                    # HMI Docker image
│   └── requirements.txt              # Python dependencies
│
├── sensehat/                         # Runs on the Sense HAT Pi
│   ├── sensor_server.py              # Socket 1 sensor server and NAS CSV logging
│   ├── event_server.py               # Socket 4 TCP server and socket 5 UDP receiver
│   ├── heartbeat_client.py           # Socket 2 heartbeat sender
│   ├── command_client.py             # Socket 3 command client
│   ├── sensor_config.py              # Reporting interval configuration
│   └── sensehat_node.py              # Earlier standalone sensor node
│
├── deploy/
│   ├── hmi/                          # HMI Pi systemd service and installer
│   │   ├── command_server.service
│   │   └── install.sh
│   │
│   └── sensehat/                     # Sense HAT Pi systemd services
│       ├── sensor_server.service
│       ├── heartbeat_client.service
│       ├── event_server.service
│       └── command_client.service
│
├── scripts/
│   └── audit.sh                      # Demo audit (ss, lsof, ip, ping, ethtool, tcpdump)
│
└── legacy/                           # Early testing files, kept for reference
    ├── heartbeat_sender.py           # Earlier heartbeat sender
    ├── sensehat_node.py              # Earlier standalone sensor node
    ├── event_client.py               # Standalone event receiver (not currently used)
│   ├── sensor_receiver.py            # Standalone sensor receiver (prototype)
    └── test_sender.py
```

---

## Deployment

### Prerequisites

| Sense HAT Pi | HMI Pi |
| --- | --- |
| Raspberry Pi OS with the Sense HAT attached<br/>`python3-sense-hat` (`sudo apt install sense-hat`) | Raspberry Pi OS with the touchscreen<br/>Docker Engine with the Compose plugin (`docker compose version`) |

The project uses the classroom LAN with the following addresses:

| Device | IP address |
| --- | --- |
| HMI Pi | `192.168.5.82` |
| Sense HAT Pi | `192.168.5.83` |
| NAS | `192.168.5.254` |

The NAS share is mounted on the Sense HAT Pi at `/mnt/team_nas`.

### Sense HAT Pi

The following four `systemd` services are installed and enabled on the Sense HAT Pi:

```text
sensor-server.service
heartbeat-client.service
event-server.service
command-client.service
```

They start automatically at boot and restart if they fail.

Check the services with:

```bash
systemctl status sensor-server.service heartbeat-client.service event-server.service command-client.service
```

### HMI Pi

The HMI dashboard runs in Docker Compose. From the project directory, start it with:

```bash
docker compose up -d --build
```

The Docker Compose service runs in the `hmi-dashboard` container with `restart: unless-stopped`. The container uses **host networking**, so `app.py` binds TCP 8090 and UDP 5092 directly on the Pi. The dashboard can be opened in a browser at `http://192.168.5.82:8090`.

The HMI command server is managed by `command-server.service` and provides the local command interface used by `command_sender.py`.

### Cold-boot startup

After a power cycle, the system starts automatically:

1. `systemd` starts the four Sense HAT services.
2. Docker restarts the `hmi-dashboard` container on the HMI Pi.
3. The HMI command server starts through `command-server.service`.
4. The dashboard is available on the HMI touchscreen through the browser.

Requirement: fully operational within **180 s** of a cold reboot (target 90 s).

---

## Operating the system

| Task | Where | Command |
| --- | --- | --- |
| View the dashboard from a laptop | any LAN device | `http://192.168.5.82:8090` |
| Raw state as JSON | any LAN device | `curl http://192.168.5.82:8090/api/data` |
| Change reporting interval | HMI Pi | `python3 hmi/command_sender.py SET_INTERVAL 5` |
| Request an immediate reading | HMI Pi | `python3 hmi/command_sender.py REQUEST_READING` |
| Disconnect command channel | HMI Pi | `python3 hmi/command_sender.py DISCONNECT` |
| Dashboard logs | HMI Pi | `docker logs -f hmi-dashboard` |
| Restart the dashboard | HMI Pi | `docker compose restart hmi` |
| Service status | Sense HAT Pi | `systemctl status sensor-server.service heartbeat-client.service event-server.service command-client.service` |
| Service logs | Sense HAT Pi | `journalctl -u sensor-server.service -f` |
| Recent readings on the NAS | Sense HAT Pi | `tail -n 10 /mnt/team_nas/sensor_readings.csv` |

The dashboard can also be opened from any device on the classroom LAN at `http://192.168.5.82:8090`.

---

## Demo audit

Run the audit on each Pi. It detects which node it is on from the `eth0` address:

```bash
bash scripts/audit.sh
```

It runs the standard checks below. Each one can also be run by hand:

| Check | Command |
| --- | --- |
| Interface addresses (eth0 unchanged) | `ip -br addr` |
| Default route | `ip route show default` |
| Listening sockets with PIDs | `sudo ss -tulpn` |
| All sockets and connections | `sudo ss -tunap` |
| Port ownership | `sudo lsof -nP -i` |
| Map PIDs to project scripts | `pgrep -af 'sensor_server\|event_server\|heartbeat_client\|command_client\|command_server\|app.py'` |
| Reachability | `ping -c 4 192.168.5.83` (from the HMI) |
| Ethernet link health | `sudo ethtool eth0` |
| Interface counters and errors | `ip -s link show eth0` |
| Heartbeat traffic | `sudo tcpdump -i eth0 -nn udp port 5092 -c 10` |
| Sensor traffic | `sudo tcpdump -i eth0 -nn tcp port 5091 -c 10` |

When presenting, separate **listening** sockets (`LISTEN` / `UNCONN`) from **established** connections (`ESTAB`).

---

## Verification

| ID | Requirement | Procedure | Expected result |
| --- | --- | --- | --- |
| T1 | ≥ 6 TCP/UDP sockets | `bash scripts/audit.sh` on both Pis | Application sockets 1–6 visible with owning PIDs; socket 5 is loopback-only |
| T2 | Software on both Pis | `systemctl status sensor-server.service heartbeat-client.service event-server.service command-client.service` (Sense HAT) and `docker compose ps` (HMI) | 4 services `active (running)`, container `Up` |
| T3 | Physical input causes a visible change | Cup a hand over the Sense HAT, or breathe on it | Temperature or humidity on the touchscreen rises within a few seconds |
| T4 | Live HMI display | Watch the touchscreen | Values refresh every ~2 s, both status badges `ONLINE` |
| T5 | Heartbeat loss detection | `sudo systemctl stop heartbeat-client.service`, wait at least 7 seconds, then `sudo systemctl start heartbeat-client.service` | Device Status turns `OFFLINE` within 6 s, then back to `ONLINE` |
| T6 | Command channel | `python3 hmi/command_sender.py SET_INTERVAL 3`, then `python3 hmi/command_sender.py REQUEST_READING` | Command responses succeed and the reporting interval changes |
| T7 | Event channel | `sudo systemctl restart sensor-server.service` | Sensor server event appears in `docker logs hmi-dashboard` |
| T8 | Persistent NAS logging | `wc -l /mnt/team_nas/sensor_readings.csv` twice, 10 s apart | The line count increases |
| T9 | Docker deployment | `docker compose ps`, `docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' hmi-dashboard` | Container `Up`, policy `unless-stopped` |
| T10 | Reconnect after a restart | `docker compose restart hmi` | Dashboard returns to `ONLINE` without touching the Sense HAT Pi |
| T11 | Unprivileged ports | `sudo ss -tulpn` | Every project application port is between 1025 and 65535 |
| T12 | eth0 and SSH untouched | `ip -br addr`, `ip route show default`, then SSH in from a laptop | Addresses and route unchanged, SSH works |
| T13 | Traffic stays on the classroom LAN | `sudo tcpdump -i eth0 -nn '(portrange 5091-5095 or port 8090 or port 2049) and not net 192.168.5.0/24'` | No packets captured |
| T14 | Cold boot under 3 minutes | Power-cycle both Pis and time it | Dashboard shows live values and `ONLINE` within 180 s |

---

## Network rules

- **Ports:** application services use unprivileged ports 5091–5095 and 8090. NAS file storage uses NFS over TCP port 2049. PostgreSQL port 5432 is not currently used by the project.
- **Interfaces:** `eth0` keeps its classroom address, default route and SSH access. Nothing is bridged or re-addressed, and `wlan0` carries no project traffic.
- **LAN confinement:** traffic stays inside `192.168.5.0/24` and goes only to the two project Pis and the NAS. There is no scanning, discovery, broadcast or multicast, and heartbeats are unicast to the HMI Pi only.

---

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| Sensor Status stays `OFFLINE` | `sensor-server.service` is not running, or the IP in `hmi/app.py` does not match the Sense HAT Pi. Check `journalctl -u sensor-server.service`. |
| Device Status stays `OFFLINE` | Heartbeats are not reaching UDP 5092. Check the HMI address in `sensehat/heartbeat_client.py`, then `sudo tcpdump -i eth0 udp port 5092`. |
| NAS CSV file is not updating | Check that `/mnt/team_nas` is mounted with `findmnt /mnt/team_nas`, then check `journalctl -u sensor-server.service`. |
| A service keeps restarting with `Address already in use` | A hand-started copy of the script still holds the port. Find it with `sudo ss -tulpn` and stop it. |
| Dashboard does not load | Check that the `hmi-dashboard` container is running with `docker compose ps`, then inspect its output with `docker logs hmi-dashboard`. |
