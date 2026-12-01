# Distributed Cyber-Physical System

**Live Sense HAT environmental monitoring on a Raspberry Pi touchscreen, with NAS logging.**

![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-dashboard-000000?logo=flask&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-NAS-4169E1?logo=postgresql&logoColor=white)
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

Checking a Sense HAT normally means SSH-ing into the Pi and re-running a command for every reading. This system removes that step. The **Sense HAT Pi** streams temperature, humidity and pressure across the classroom LAN, and the **HMI Pi** shows them live on its touchscreen, together with whether the Sense HAT is online. Every reading is stored in a **PostgreSQL database on the classroom NAS** so past conditions can be reviewed later.

| Node | Role |
| --- | --- |
| **Sense HAT Pi** `192.168.5.83` | Polls the environmental sensors and serves readings, events and heartbeats. Accepts configuration commands. Runs as four `systemd` services. |
| **HMI Pi** `192.168.5.82` | Receives readings, heartbeats and events, shows them on the touchscreen dashboard and writes them to the NAS. Runs in a Docker container. |
| **Classroom NAS** | PostgreSQL database for persistent sensor and event history. |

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
        subgraph DK["Docker container · cps-hmi"]
            APP["app.py<br/>Flask dashboard + socket threads"]
        end
        CS["command_server.py<br/>terminal console"]
        KIOSK["Chromium kiosk<br/>touchscreen"]
    end

    NAS[("Classroom NAS<br/>PostgreSQL")]

    SS -->|"#1 TCP 5091 · sensor JSON"| APP
    HB -->|"#2 UDP 5092 · heartbeat"| APP
    CS <-->|"#3 TCP 5093 · commands"| CC
    ES -->|"#4 TCP 5094 · events"| APP
    KIOSK -->|"#6 TCP 8090 · HTTP"| APP
    APP -->|"#7 TCP 5432 · SQL inserts"| NAS
```

Arrows show the direction data flows. Which side listens and which side connects is in the table below. Both Pis reach each other and the NAS through `eth0` on the classroom switch.

---

## Socket allocation

| Socket # | Transport | Server node / IP / port | Client node / IP | Service / component | Purpose & payload |
| --- | --- | --- | --- | --- | --- |
| **1** | TCP | Sense HAT Pi `192.168.5.83:5091` | HMI Pi `192.168.5.82` | Sensor data stream<br/>`sensor_server.py` → `app.py` | Newline-delimited JSON reading (`timestamp`, `temperature`, `humidity`, `pressure`) once per reporting interval (default 1 s) |
| **2** | UDP | HMI Pi `192.168.5.82:5092` | Sense HAT Pi `192.168.5.83` | Heartbeat<br/>`heartbeat_client.py` → `app.py` | JSON `{device, status: "ALIVE", timestamp}` every 2 s. The HMI marks the device OFFLINE after 6 s of silence |
| **3** | TCP | HMI Pi `192.168.5.82:5093` | Sense HAT Pi `192.168.5.83` | Command & configuration<br/>`command_server.py` ↔ `command_client.py` | JSON commands `SET_INTERVAL`, `REQUEST_READING`, `DISCONNECT`, each answered with a JSON `{status, message}` response |
| **4** | TCP | Sense HAT Pi `192.168.5.83:5094` | HMI Pi `192.168.5.82` | Event stream<br/>`event_server.py` → `app.py` | Newline-delimited JSON `{timestamp, event, details}` (startup, connection and sensor-error events), logged to the NAS |
| **5** | UDP | Sense HAT Pi `127.0.0.1:5095` | Sense HAT Pi `127.0.0.1` | Local event bus<br/>`sensor_server.py` → `event_server.py` | Internal JSON events handed from the sensor service to the event service. Loopback only, never leaves the Pi |
| **6** | TCP | HMI Pi `192.168.5.82:8090` | HMI Pi (Chromium kiosk) or any LAN browser | Flask dashboard (HTTP) | `GET /` returns the dashboard page. `GET /api/data` returns the latest state as JSON and is polled every 2 s |
| **7** | TCP | Classroom NAS `DB_HOST:5432` | HMI Pi `192.168.5.82` | PostgreSQL logging<br/>`app.py` | `INSERT` of every reading into `sensor_readings` and every event into `system_events` |

All project ports are unprivileged (1025–65535). SSH on port 22 is used only for administration.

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

**Database tables** (created automatically by `app.py` on start-up)

| Table | Columns |
| --- | --- |
| `sensor_readings` | `id`, `timestamp`, `temperature`, `humidity`, `pressure`, `created_at` |
| `system_events` | `id`, `timestamp`, `event_type`, `message`, `created_at` |

If the database cannot be reached, the dashboard keeps running in live-only mode and reports the problem in its logs. The sensor service also appends each reading to `/mnt/team_nas/sensor_readings.csv` when the NAS share is mounted on the Sense HAT Pi.

---

## Repository layout

```text
.
├── docker-compose.yml        # HMI Pi: builds and runs the dashboard container
├── .env.example              # NAS database settings (copy to .env)
├── hmi/                      # runs on the HMI Pi
│   ├── app.py                # Flask dashboard + sockets 1, 2, 4, 6, 7
│   ├── command_server.py     # socket 3 console (run in a terminal)
│   ├── templates/index.html  # touchscreen UI
│   ├── Dockerfile
│   └── requirements.txt
├── sensehat/                 # runs on the Sense HAT Pi
│   ├── sensor_server.py      # socket 1 server, socket 5 sender
│   ├── event_server.py       # socket 4 server, socket 5 receiver
│   ├── heartbeat_client.py   # socket 2 sender
│   ├── command_client.py     # socket 3 client
│   └── sensor_config.py      # shared reporting-interval setting
├── deploy/
│   ├── sensehat/             # systemd unit + installer
│   └── hmi/                  # Docker-on-boot + kiosk installer
├── scripts/audit.sh          # demo audit (ss, lsof, ip, ping, ethtool, tcpdump)
└── legacy/                   # early prototypes, kept for reference only
```

---

## Deployment

### Prerequisites

| Sense HAT Pi | HMI Pi |
| --- | --- |
| Raspberry Pi OS with the Sense HAT attached<br/>`python3-sense-hat` (`sudo apt install sense-hat`) | Raspberry Pi OS desktop with the touchscreen<br/>Docker Engine with the Compose plugin (`docker compose version`)<br/>Chromium |

Clone the repository on **both** Pis:

```bash
git clone https://github.com/MaggieFord8062/DistributedCyberPhysicalSystem.git
cd DistributedCyberPhysicalSystem
```

### Sense HAT Pi

Stop any copies of the scripts you started by hand (they hold the ports), then install the services:

```bash
sudo bash deploy/sensehat/install.sh
```

This installs one systemd template unit, `cps@.service`, and enables four instances that start on every boot and restart if they crash:

```text
cps@event_server   cps@sensor_server   cps@heartbeat_client   cps@command_client
```

### HMI Pi

```bash
cp .env.example .env
nano .env                      # set DB_HOST and DB_PASSWORD for the NAS
bash deploy/hmi/install.sh
```

The installer enables Docker at boot, builds and starts the `cps-hmi` container (`restart: unless-stopped`), and adds a desktop autostart entry that opens the dashboard full-screen in Chromium once `http://localhost:8090` answers.

The container uses **host networking**, so `app.py` binds TCP 8090 and UDP 5092 directly on the Pi and `ss` / `lsof` show its real PID during the audit.

### Cold-boot startup

After a power cycle, no manual steps are needed:

1. `systemd` starts the four Sense HAT services.
2. Docker restarts the `cps-hmi` container on the HMI Pi.
3. Clients retry every 2–3 s until their peer is up, so boot order does not matter.
4. The kiosk waits for the dashboard and opens it on the touchscreen.

Requirement: fully operational within **180 s** of a cold reboot (target 90 s).

---

## Operating the system

| Task | Where | Command |
| --- | --- | --- |
| View the dashboard from a laptop | any LAN device | `http://192.168.5.82:8090` |
| Raw state as JSON | any LAN device | `curl http://192.168.5.82:8090/api/data` |
| Send commands (socket 3) | HMI Pi | `python3 hmi/command_server.py` |
| Dashboard logs | HMI Pi | `docker compose logs -f hmi` |
| Restart the dashboard | HMI Pi | `docker compose restart hmi` |
| Service status | Sense HAT Pi | `systemctl status 'cps@*'` |
| Service logs | Sense HAT Pi | `journalctl -u 'cps@*' -f` |
| Recent readings on the NAS | HMI Pi | `psql -h <NAS_IP> -U postgres -d sensor_db -c "SELECT * FROM sensor_readings ORDER BY id DESC LIMIT 5;"` |

To leave kiosk mode on the touchscreen, connect a keyboard and press `Alt+F4`.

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
| T1 | ≥ 6 TCP/UDP sockets | `bash scripts/audit.sh` on both Pis | Sockets 1–7 visible with owning PIDs |
| T2 | Software on both Pis | `systemctl status 'cps@*'` (Sense HAT) and `docker compose ps` (HMI) | 4 services `active (running)`, container `Up` |
| T3 | Physical input causes a visible change | Cup a hand over the Sense HAT, or breathe on it | Temperature or humidity on the touchscreen rises within a few seconds |
| T4 | Live HMI display | Watch the touchscreen | Values refresh every ~2 s, both status badges `ONLINE` |
| T5 | Heartbeat loss detection | `sudo systemctl stop cps@heartbeat_client`, then `start` | Device Status turns `OFFLINE` within 6 s, then back to `ONLINE` |
| T6 | Command channel | `python3 hmi/command_server.py`, then option 1 with interval 3 | `SUCCESS` response, readings arrive every 3 s |
| T7 | Event channel | `sudo systemctl restart cps@sensor_server` | `SENSOR_SERVER_STARTED` in `docker compose logs hmi` and in `system_events` |
| T8 | Persistent NAS logging | `SELECT count(*) FROM sensor_readings;` twice, 10 s apart | The count increases |
| T9 | Docker deployment | `docker compose ps`, `docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' cps-hmi` | Container `Up`, policy `unless-stopped` |
| T10 | Reconnect after a restart | `docker compose restart hmi` | Dashboard returns to `ONLINE` without touching the Sense HAT Pi |
| T11 | Unprivileged ports | `sudo ss -tulpn` | Every project port is between 1025 and 65535 |
| T12 | eth0 and SSH untouched | `ip -br addr`, `ip route show default`, then SSH in from a laptop | Addresses and route unchanged, SSH works |
| T13 | Traffic stays on the classroom LAN | `sudo tcpdump -i eth0 -nn 'portrange 5091-5095 and not net 192.168.5.0/24'` | No packets captured |
| T14 | Cold boot under 3 minutes | Power-cycle both Pis and time it | Dashboard shows live values and `ONLINE` within 180 s |

---

## Network rules

- **Ports:** every application service binds an unprivileged port (5091–5095, 8090). PostgreSQL 5432 is the NAS's own port.
- **Interfaces:** `eth0` keeps its classroom address, default route and SSH access. Nothing is bridged or re-addressed, and `wlan0` carries no project traffic.
- **LAN confinement:** traffic stays inside `192.168.5.0/24` and goes only to the two project Pis and the NAS. There is no scanning, discovery, broadcast or multicast, and heartbeats are unicast to the HMI Pi only.

---

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| Sensor Status stays `OFFLINE` | `cps@sensor_server` is not running, or the IP in `hmi/app.py` does not match the Sense HAT Pi. Check `journalctl -u cps@sensor_server`. |
| Device Status stays `OFFLINE` | Heartbeats are not reaching UDP 5092. Check the HMI address in `sensehat/heartbeat_client.py`, then `sudo tcpdump -i eth0 udp port 5092`. |
| Logs say `Running in live-only mode` | `.env` is missing `DB_HOST` or `DB_PASSWORD`, or the NAS is unreachable on 5432. Edit `.env`, then `docker compose up -d`. |
| A service keeps restarting with `Address already in use` | A hand-started copy of the script still holds the port. Find it with `sudo ss -tulpn` and stop it. |
| Touchscreen shows the desktop, not the dashboard | Check that `~/.config/autostart/cps-kiosk.desktop` exists, then run `deploy/hmi/kiosk.sh` by hand to see the error. |
