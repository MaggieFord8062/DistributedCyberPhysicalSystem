# Distributed Cyber-Physical System

**Live Sense HAT environmental monitoring on a Raspberry Pi touchscreen,
with NAS logging.**

![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-dashboard-000000?logo=flask&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![RaspberryPi](https://img.shields.io/badge/Raspberry%20Pi-Sense%20HAT-A22846?logo=raspberrypi&logoColor=white)

CS 450 Computer Networks · Western Kentucky University · Fall 2026\
Team: Maggie Ford · Pal Patel · Danny Rios

------------------------------------------------------------------------

## Contents

1.  [Overview](#overview)
2.  [Architecture](#architecture)
3.  [Socket allocation](#socket-allocation)
4.  [Data and messages](#data-and-messages)
5.  [Repository layout](#repository-layout)
6.  [Deployment](#deployment)
7.  [Operating the system](#operating-the-system)
8.  [Demo audit](#demo-audit)
9.  [Verification](#verification)
10. [Network rules](#network-rules)
11. [Troubleshooting](#troubleshooting)

------------------------------------------------------------------------

## Overview

Checking a Sense HAT normally means SSH-ing into the Pi and re-running a
command for every reading. This system removes that step. The **Sense
HAT Pi** streams temperature, humidity and pressure across the classroom
LAN, and the **HMI Pi** shows them live on its touchscreen, together
with whether the Sense HAT is online. Every reading is stored in a **CSV
file on the classroom NAS** through an NFS-mounted shared folder so past
measurements can be reviewed later.

  -----------------------------------------------------------------------
  Node                                Role
  ----------------------------------- -----------------------------------
  **Sense HAT Pi** `192.168.5.83`     Polls the environmental sensors and
                                      serves readings, events and
                                      heartbeats. Accepts configuration
                                      commands. Runs as four `systemd`
                                      services.

  **HMI Pi** `192.168.5.82`           Receives readings, heartbeats and
                                      events and shows them on the
                                      touchscreen dashboard. Runs in a
                                      Docker container.

  **Classroom NAS** `192.168.5.254`   Provides NFS shared storage for
                                      persistent CSV sensor readings.
  -----------------------------------------------------------------------

**Out of scope:** forecasting of environmental values and an
alert/notification system.

------------------------------------------------------------------------

## Architecture

``` mermaid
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
        SS -->|"UDP 5095 · loopback events"| ES
    end

    subgraph HMI["HMI Pi · 192.168.5.82"]
        direction TB
        subgraph DK["Docker container · hmi-dashboard"]
            APP["app.py<br/>Flask dashboard + socket threads"]
        end
        CS["command_server.py"]
        CSEN["command_sender.py"]

        CSEN -->|"Local Unix socket"| CS
    end

    NAS[("Classroom NAS<br/>NFS shared storage<br/>sensor_readings.csv")]

    SS -->|"TCP 5091 · sensor JSON"| APP
    HB -->|"UDP 5092 · heartbeat"| APP
    CS <-->|"TCP 5093 · commands"| CC
    ES -->|"TCP 5094 · events"| APP
    SS -->|"CSV writes through NFS-mounted folder"| NAS
```

Arrows show the direction data flows. Which side listens and which side
connects is described in the socket allocation table below. Both
Raspberry Pis communicate through `eth0` over the classroom LAN. The
Sense HAT Pi writes sensor readings to a CSV file on the classroom NAS
through an NFS-mounted shared folder. The HMI dashboard runs inside
Docker, and the local command sender communicates with the command
server through a Unix domain socket.

## Socket allocation

  ---------------------------------------------------------------------------------------------------------------------------------------------------------
  Socket \#   Transport   Server node / IP /     Client node / IP Service / component                              Purpose & payload
                          port                                                                                     
  ----------- ----------- ---------------------- ---------------- ------------------------------------------------ ----------------------------------------
  **1**       TCP         Sense HAT Pi           HMI Pi           Sensor data                                      Newline-delimited JSON reading
                          `192.168.5.83:5091`    `192.168.5.82`   stream`<br/>`{=html}`sensor_server.py` →         (`timestamp`, `temperature`, `humidity`,
                                                                  `app.py`                                         `pressure`) once per reporting interval
                                                                                                                   (default 5 s)

  **2**       UDP         HMI Pi                 Sense HAT Pi     Heartbeat`<br/>`{=html}`heartbeat_client.py` →   JSON
                          `192.168.5.82:5092`    `192.168.5.83`   `app.py`                                         `{device, status: "ALIVE", timestamp}`
                                                                                                                   every 2 s. The HMI marks the device
                                                                                                                   OFFLINE after 6 s of silence

  **3**       TCP         HMI Pi                 Sense HAT Pi     Command &                                        JSON commands `SET_INTERVAL`,
                          `192.168.5.82:5093`    `192.168.5.83`   configuration`<br/>`{=html}`command_server.py` ↔ `REQUEST_READING`, `DISCONNECT`, each
                                                                  `command_client.py`                              answered with a JSON `{status, message}`
                                                                                                                   response

  **4**       TCP         Sense HAT Pi           HMI Pi           Event stream`<br/>`{=html}`event_server.py` →    Newline-delimited JSON
                          `192.168.5.83:5094`    `192.168.5.82`   `app.py`                                         `{timestamp, event, details}` (startup,
                                                                                                                   connection and sensor-error events),
                                                                                                                   displayed in HMI application logs

  **5**       UDP         Sense HAT Pi           Sense HAT Pi     Local event bus`<br/>`{=html}`sensor_server.py`  Internal JSON events handed from the
                          `127.0.0.1:5095`       `127.0.0.1`      → `event_server.py`                              sensor service to the event service.
                                                                                                                   Loopback only, never leaves the Pi

  **6**       TCP         HMI Pi                 HMI Pi or any    Flask dashboard (HTTP)                           `GET /` returns the dashboard page.
                          `192.168.5.82:8090`    LAN browser                                                       `GET /api/data` returns the latest state
                                                                                                                   as JSON and is polled every 2 s

  **7**       TCP         Classroom NAS          Sense HAT Pi     NFS shared storage                               Writes timestamped sensor readings to
                          `192.168.5.254:2049`   `192.168.5.83`                                                    `sensor_readings.csv` on the NAS-mounted
                                                                                                                   directory
  ---------------------------------------------------------------------------------------------------------------------------------------------------------

All project ports are unprivileged (1025--65535). SSH on port 22 is used
only for administration.

------------------------------------------------------------------------

## Data and messages

**Sensor reading** (socket 1 · TCP 5091)

``` json
{"timestamp": "2026-12-01T10:15:02.418", "temperature": 31.42, "humidity": 38.17, "pressure": 1009.86}
```

The default reporting interval is 5 seconds. The HMI receives the
readings and updates the live dashboard.

### Heartbeat messages (socket 2 · UDP 5092)

The heartbeat client sends a JSON message to the HMI every 2 seconds to
indicate that the Sense HAT Pi is running.

``` json
{
  "device": "RPiSH8",
  "status": "ALIVE",
  "timestamp": "2026-12-01T10:15:02.418"
}
```

If the HMI does not receive a heartbeat for more than 6 seconds, the
device is marked OFFLINE.

### Commands (socket 3 · TCP 5093)

The HMI command server accepts commands and forwards them to the Sense
HAT command client. The command sender uses a local Unix domain socket
to communicate with the HMI command server.

  -------------------------------------------------------------------------
  Command                 Fields                  Effect on the Sense HAT
                                                  Pi
  ----------------------- ----------------------- -------------------------
  `SET_INTERVAL`          `interval` (seconds)    Changes how often sensor
                                                  readings are reported.
                                                  The setting is saved in
                                                  `sensor_settings.json`.

  `REQUEST_READING`       None                    Takes a fresh sensor
                                                  reading and returns it to
                                                  the HMI.

  `DISCONNECT`            None                    Closes the command
                                                  connection. The command
                                                  client stays disconnected
                                                  until restarted.
  -------------------------------------------------------------------------

Commands and responses use JSON. Successful commands return a `SUCCESS`
status; invalid commands or connection problems return an `ERROR`
status.

After using `DISCONNECT`, the command client stops normally. To
reconnect it, run this on the Sense HAT Pi:
`sudo systemctl start command-client.service`.

### System events (sockets 4 and 5 · TCP 5094 and UDP 5095)

The sensor server sends local event messages to the event server through
UDP port 5095 on the Sense HAT Pi. The event server forwards these
messages to the HMI over TCP port 5094.

``` json
{
  "timestamp": "2026-12-01T10:15:02.418",
  "event": "SENSOR_SERVER_CONNECTED",
  "details": "Sense HAT event communication established."
}
```

Events can report server startup, successful connections, and sensor
errors. The HMI receives these events and displays them in its
application logs.

UDP port 5095 is restricted to the Sense HAT Pi's loopback interface and
is not exposed to the classroom LAN.

### Persistent sensor data storage (NFS · TCP 2049)

Sensor readings are saved as CSV records on the classroom NAS through an
NFS-mounted shared folder.

File location:

`/mnt/team_nas/sensor_readings.csv`

CSV columns:

``` text
timestamp,temperature,humidity,pressure
```

``` text
2026-12-01T10:15:02.418,31.42,38.17,1009.86
```

The sensor server appends each reading to the CSV file, allowing
measurements to remain available after the Raspberry Pi application
stops or restarts.

### Dashboard access (socket 6 · HTTP/TCP 8090)

The HMI Flask application provides the dashboard through HTTP. The
`/api/data` endpoint returns the latest sensor readings and device
status as JSON. The dashboard polls this endpoint every 2 seconds to
refresh the displayed information.

### Planned database integration

PostgreSQL integration was included in the application design, with
planned `sensor_readings` and `system_events` tables. However, the NAS
database connection has not been configured and verified. The current
implementation uses NFS-mounted CSV storage for persistent sensor
readings instead.

**Planned database tables (not currently created or populated)**

  -----------------------------------------------------------------------
  Table                               Planned columns
  ----------------------------------- -----------------------------------
  `sensor_readings`                   `id`, `timestamp`, `temperature`,
                                      `humidity`, `pressure`,
                                      `created_at`

  `system_events`                     `id`, `timestamp`, `event_type`,
                                      `message`, `created_at`
  -----------------------------------------------------------------------

If the database cannot be reached, the dashboard keeps running in
live-only mode and reports the problem in its logs. The sensor service
also appends each reading to `/mnt/team_nas/sensor_readings.csv` when
the NAS share is mounted on the Sense HAT Pi.

------------------------------------------------------------------------

## Repository layout

``` text
DistributedCyberPhysicalSystem/
│
├── docker-compose.yml
├── .env.example
│
├── hmi/                              # Runs on the HMI Pi
│   ├── app.py                        # Flask dashboard and network receivers
│   ├── command_server.py             # TCP command server and local Unix socket
│   ├── command_sender.py             # Terminal tool for sending commands
│   ├── event_client.py               # Standalone event receiver (not currently used)
│   ├── sensor_receiver.py            # Standalone sensor receiver (prototype)
│   ├── templates/
│   │   └── index.html                # Touchscreen dashboard interface
│   ├── Dockerfile                    # HMI Docker image
│   └── requirements.txt              # Python dependencies
│
├── sensehat/                         # Runs on the Sense HAT Pi
│   ├── sensor_server.py              # Socket 1 sensor server + NAS CSV logging
│   ├── event_server.py               # Socket 4 TCP server + socket 5 UDP receiver
│   ├── heartbeat_client.py           # Socket 2 heartbeat sender
│   ├── heartbeat_sender.py           # Earlier heartbeat sender
│   ├── command_client.py             # Socket 3 command client
│   ├── sensor_config.py              # Reporting interval configuration
│   └── sensehat_node.py              # Earlier standalone sensor node
│
├── deploy/
│   ├── hmi/                          # HMI Pi systemd services
│   │   ├── command-server.service    # HMI command server startup
│   │   └── install.sh                # HMI deployment installer
│   │
│   └── sensehat/
│       ├── sensor-server.service     # Sense HAT Pi systemd service
│       ├── heartbeat-client.service
│       ├── event-server.service
│       └── command-client.service
│
├── scripts/
│   └── audit.sh                      # Demo audit (ss, lsof, ip, ping, ethtool, tcpdump)
│
└── legacy/                           # Test files, kept for early testing
    └── test_sender.py
```

## Deployment

### Prerequisites

Both Raspberry Pis must be connected to the classroom LAN and able to
reach each other and the NAS.

  Device         IP address      Purpose
  -------------- --------------- ----------------------------------------
  HMI Pi         192.168.5.82    Dashboard and command server
  Sense HAT Pi   192.168.5.83    Sensor collection and network services
  NAS            192.168.5.254   Remote CSV storage

The project files are located at:

`/home/admin/DistributedCyberPhysicalSystem`

### NAS storage setup

The Sense HAT Pi mounts the NAS shared folder at `/mnt/team_nas` using
NFS.

The mount is configured in `/etc/fstab` so it is available automatically
after startup.

Sensor readings are saved to:

`/mnt/team_nas/sensor_readings.csv`

### Sense HAT Pi deployment

The following systemd services run automatically on the Sense HAT Pi:

  -----------------------------------------------------------------------
  Service                             Purpose
  ----------------------------------- -----------------------------------
  sensor-server.service               Collects and sends sensor readings

  heartbeat-client.service            Sends device heartbeat messages

  event-server.service                Receives local events and forwards
                                      them to the HMI

  command-client.service              Receives commands from the HMI
  -----------------------------------------------------------------------

To enable and start the services:

``` bash
sudo systemctl daemon-reload
sudo systemctl enable --now sensor-server.service heartbeat-client.service event-server.service command-client.service
```

### HMI Pi deployment

The HMI dashboard runs in Docker using Docker Compose.

From the project directory, build and start the dashboard:

``` bash
docker compose build
docker compose up -d
```

The command server runs separately as a systemd service:

``` bash
sudo systemctl enable --now command-server.service
```

Docker and the command server are configured to start automatically.

The dashboard is available at:

`http://192.168.5.82:8090`

### Automatic startup

The Sense HAT Pi services, HMI command server, and Docker dashboard are
configured for automatic startup. The NAS shared folder is configured to
mount automatically through `/etc/fstab`.

------------------------------------------------------------------------

## Operating the system

  ------------------------------------------------------------------------------------------------------------------------------------------------------------------------
  Task                    Where                   Command
  ----------------------- ----------------------- ------------------------------------------------------------------------------------------------------------------------
  View the dashboard from any LAN device          `http://192.168.5.82:8090`
  a laptop                                        

  Raw state as JSON       any LAN device          `curl http://192.168.5.82:8090/api/data`

  Request a fresh sensor  HMI Pi                  `python3 hmi/command_sender.py REQUEST_READING`
  reading                                         

  Change the sensor       HMI Pi                  `python3 hmi/command_sender.py SET_INTERVAL 5`
  reporting interval                              

  Disconnect the command  HMI Pi                  `python3 hmi/command_sender.py DISCONNECT`
  client                                          

  Dashboard logs          HMI Pi                  `docker compose logs -f hmi`

  Restart the dashboard   HMI Pi                  `docker compose restart hmi`

  Command server status   HMI Pi                  `sudo systemctl status command-server.service`

  Sense HAT service       Sense HAT Pi            `systemctl status sensor-server.service heartbeat-client.service event-server.service command-client.service`
  status                                          

  Sense HAT service logs  Sense HAT Pi            `journalctl -u sensor-server.service -u heartbeat-client.service -u event-server.service -u command-client.service -f`

  Recent readings on the  Sense HAT Pi or HMI Pi  `tail -n 5 /mnt/team_nas/sensor_readings.csv`
  NAS                                             
  ------------------------------------------------------------------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## Demo audit

Run the audit on each Pi. It detects which node it is on from the `eth0`
address:

``` bash
bash scripts/audit.sh
```

It runs the standard checks below. Each one can also be run by hand:

  -----------------------------------------------------------------------------------------------------------------------------------------
  Check                               Command
  ----------------------------------- -----------------------------------------------------------------------------------------------------
  Interface addresses (eth0           `ip -br addr`
  unchanged)                          

  Default route                       `ip route show default`

  Listening sockets with PIDs         `sudo ss -tulpn`

  All sockets and connections         `sudo ss -tunap`

  Port ownership                      `sudo lsof -nP -i`

  Map PIDs to project scripts         `pgrep -af 'sensor_server\|event_server\|heartbeat_client\|command_client\|command_server\|app.py'`

  Reachability                        `ping -c 4 192.168.5.83` (from the HMI)

  Ethernet link health                `sudo ethtool eth0`

  Interface counters and errors       `ip -s link show eth0`

  Heartbeat traffic                   `sudo tcpdump -i eth0 -nn udp port 5092 -c 10`

  Sensor traffic                      `sudo tcpdump -i eth0 -nn tcp port 5091 -c 10`

  Command traffic                     `sudo tcpdump -i eth0 -nn tcp port 5093 -c 10`

  Event traffic                       `sudo tcpdump -i eth0 -nn tcp port 5094 -c 10`

  NAS mount status                    `findmnt /mnt/team_nas`

  NAS filesystem usage                `df -hT /mnt/team_nas`

  NAS network traffic                 `sudo tcpdump -i eth0 -nn tcp port 2049 -c 10`

  Local event socket (UDP 5095)       `sudo ss -lunp \| grep ':5095'`
  -----------------------------------------------------------------------------------------------------------------------------------------

When presenting, separate **listening** sockets (`LISTEN` / `UNCONN`)
from **established** connections (`ESTAB`).

## Verification

  ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
  ID                Requirement       Procedure                                                                                                       Expected result
  ----------------- ----------------- --------------------------------------------------------------------------------------------------------------- ------------------------------
  T1                ≥ 6 TCP/UDP       `bash scripts/audit.sh` on both Pis                                                                             Application sockets 1--6 and
                    sockets                                                                                                                           NAS NFS connection visible
                                                                                                                                                      with owning PIDs where
                                                                                                                                                      applicable. Socket 5 (UDP
                                                                                                                                                      5095) is loopback-only.

  T2                Software on both  `systemctl status sensor-server.service heartbeat-client.service event-server.service command-client.service`   4 Sense HAT services
                    Pis               (Sense HAT) and `docker compose ps` (HMI)                                                                       `active (running)`, HMI
                                                                                                                                                      container `Up`.

  T3                Physical input    Cup a hand over the Sense HAT, or breathe on it                                                                 Temperature or humidity on the
                    causes a visible                                                                                                                  touchscreen changes.
                    change                                                                                                                            

  T4                Live HMI display  Watch the touchscreen                                                                                           Values refresh approximately
                                                                                                                                                      every 2 seconds, both status
                                                                                                                                                      badges show `ONLINE`.

  T5                Heartbeat loss    Run `sudo systemctl stop heartbeat-client.service`, wait at least 7 seconds while watching the HMI, then run    Device Status turns `OFFLINE`
                    detection         `sudo systemctl start heartbeat-client.service`                                                                 after the heartbeat timeout
                                                                                                                                                      (more than 6 seconds), then
                                                                                                                                                      returns to `ONLINE`.

  T6                Command channel   `python3 hmi/command_sender.py SET_INTERVAL 3`, then `python3 hmi/command_sender.py REQUEST_READING`            `SUCCESS` responses; reporting
                                                                                                                                                      interval changes to 3 seconds
                                                                                                                                                      and a fresh reading is
                                                                                                                                                      returned.

  T7                Event channel     `sudo systemctl restart sensor-server.service` on Sense HAT Pi                                                  Sensor server connection event
                                                                                                                                                      appears in
                                                                                                                                                      `docker logs hmi-dashboard`.

  T8                Persistent NAS    `wc -l /mnt/team_nas/sensor_readings.csv` twice, 10 seconds apart                                               CSV line count increases as
                    logging                                                                                                                           new readings are appended.

  T9                Docker deployment `docker compose ps`, `docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' hmi-dashboard`                     Container `Up`, restart policy
                                                                                                                                                      `unless-stopped`.

  T10               Reconnect after a `docker compose restart hmi`                                                                                    Dashboard reconnects and
                    restart                                                                                                                           returns to `ONLINE` without
                                                                                                                                                      restarting the Sense HAT Pi.

  T11               Unprivileged      `sudo ss -tulpn`                                                                                                Every project application port
                    ports                                                                                                                             is between 1025 and 65535.

  T12               eth0 and SSH      `ip -br addr`, `ip route show default`, then SSH in from a laptop                                               Addresses and route unchanged,
                    untouched                                                                                                                         SSH works.

  T13               Traffic stays on  `sudo tcpdump -i eth0 -nn '((portrange 5091-5095) or port 8090 or port 2049) and not net 192.168.5.0/24'`       No packets captured by this
                    the classroom LAN                                                                                                                 filter.

  T14               Cold boot under 3 Power-cycle both Pis and time it                                                                                Dashboard shows live values
                    minutes                                                                                                                           and `ONLINE` within 180
                                                                                                                                                      seconds.
  ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## Network rules

-   **Ports:** every application service binds an unprivileged port
    (5091--5095, 8090). NAS storage uses NFS over TCP 2049. PostgreSQL
    5432 is not currently configured or used.
-   **Interfaces:** `eth0` keeps its classroom address, default route
    and SSH access. Nothing is bridged or re-addressed, and `wlan0`
    carries no project traffic.
-   **LAN confinement:** project traffic stays inside `192.168.5.0/24`
    and goes only to the two project Pis and the NAS. There is no
    project network scanning or discovery, and heartbeats are unicast to
    the HMI Pi only.

------------------------------------------------------------------------

## Troubleshooting

  -----------------------------------------------------------------------------------
  Symptom                             Likely cause and fix
  ----------------------------------- -----------------------------------------------
  Sensor Status stays `OFFLINE`       `sensor-server.service` is not running, or the
                                      IP in `hmi/app.py` does not match the Sense HAT
                                      Pi. Check
                                      `sudo systemctl status sensor-server.service`
                                      and `journalctl -u sensor-server.service`.

  Device Status stays `OFFLINE`       Heartbeats are not reaching UDP 5092. Check the
                                      HMI address in `sensehat/heartbeat_client.py`,
                                      then run
                                      `sudo tcpdump -i eth0 -nn udp port 5092`.

  Logs say                            This is expected because PostgreSQL is not
  `Running in live-only mode`         configured. The dashboard uses live sensor
                                      data, while persistent readings are saved to
                                      the NAS CSV file.

  A service keeps restarting with     A hand-started copy of the script still holds
  `Address already in use`            the port. Find it with `sudo ss -tulpn` and
                                      stop the duplicate process.

  Commands do not receive a response  Check that `command-server.service` is active
                                      on the HMI Pi and `command-client.service` is
                                      active on the Sense HAT Pi. Check their logs
                                      with `journalctl`.

  NAS readings are not being saved    Check that `/mnt/team_nas` is mounted using
                                      `findmnt /mnt/team_nas`, and check the sensor
                                      server logs with
                                      `journalctl -u sensor-server.service`.
  -----------------------------------------------------------------------------------
