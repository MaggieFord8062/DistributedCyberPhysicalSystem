
import socket
import json
import threading
import time
import os

from flask import Flask, render_template, jsonify

# Database package is optional until database dependencies are installed.
try:
    import psycopg2
except ImportError:
    psycopg2 = None


app = Flask(__name__)

# --------------------------------------------------
# NETWORK SETTINGS
# --------------------------------------------------

SENSOR_HOST = "192.168.5.83"
SENSOR_PORT = 5091

HEARTBEAT_PORT = 5092

EVENT_HOST = "192.168.5.83"
EVENT_PORT = 5094

DASHBOARD_PORT = 8090


# --------------------------------------------------
# DATABASE SETTINGS
# Set these as environment variables on the HMI Pi.
# --------------------------------------------------

DB_HOST = os.getenv("DB_HOST")
DB_NAME = os.getenv("DB_NAME", "sensor_db")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_PORT = os.getenv("DB_PORT", "5432")


# --------------------------------------------------
# LATEST SENSOR AND DEVICE DATA
# --------------------------------------------------

latest_data = {
    "timestamp": "Waiting for data...",
    "temperature": "--",
    "humidity": "--",
    "pressure": "--",
    "status": "OFFLINE",
    "device_status": "OFFLINE",
    "heartbeat_timestamp": "Waiting for heartbeat..."
}

last_received_time = None
last_heartbeat_time = None

data_lock = threading.Lock()


# --------------------------------------------------
# DATABASE CONNECTION
# --------------------------------------------------

def get_db_connection():
    if psycopg2 is None:
        raise RuntimeError(
            "psycopg2 is not installed."
        )

#    if not DB_HOST or not DB_PASSWORD:
        raise RuntimeError(
            "DB_HOST or DB_PASSWORD environment variable is missing."
        )

    return psycopg2.connect(
        host=DB_HOST,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        port=DB_PORT,
        connect_timeout=2
    )


# Create database tables if they do not already exist.
def init_db():

    try:
        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS sensor_readings (
                id SERIAL PRIMARY KEY,
                timestamp VARCHAR(50),
                temperature FLOAT,
                humidity FLOAT,
                pressure FLOAT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS system_events (
                id SERIAL PRIMARY KEY,
                timestamp VARCHAR(50),
                event_type VARCHAR(50),
                message TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        conn.commit()
        cur.close()
        conn.close()

        print("Database connected successfully.")
        print("Database tables verified.")

    except Exception as error:
        print(
            f"Database unavailable. "
            f"Running in live-only mode: {error}"
        )


# Save one sensor reading.
def save_to_database(data):

    conn = None

    try:
        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute(
            """
            INSERT INTO sensor_readings
                (timestamp, temperature, humidity, pressure)
            VALUES (%s, %s, %s, %s)
            """,
            (
                str(data.get("timestamp")),
                data.get("temperature"),
                data.get("humidity"),
                data.get("pressure")
            )
        )

        conn.commit()
        cur.close()

    except Exception as error:
        pass
        #print(f"Could not save sensor reading: {error}") // for PostgreSQL

    finally:
        if conn is not None:
            conn.close()


# Save one system event.
def save_event_to_database(event):

    conn = None

    try:
        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute(
            """
            INSERT INTO system_events
                (timestamp, event_type, message)
            VALUES (%s, %s, %s)
            """,
            (
                str(event.get("timestamp")),
                str(event.get("event", "UNKNOWN")),
                str(event.get("details", ""))
            )
        )

        conn.commit()
        cur.close()

        print(
            "Saved system event:",
            event.get("event")
        )

    except Exception as error:
        pass
    #   print(f"Could not save system event: {error}") // for PostgreSQL

    finally:
        if conn is not None:
            conn.close()


# --------------------------------------------------
# SOCKET 1: RECEIVE SENSOR READINGS (TCP 5091)
# --------------------------------------------------

def start_sensor_receiver():

    global last_received_time

    print("Starting sensor receiver...")

    while True:
        try:
            with socket.create_connection(
                (SENSOR_HOST, SENSOR_PORT),
                timeout=10
            ) as connection:

                print("Connected to Sense HAT Pi!")

                with connection.makefile(
                    "r",
                    encoding="utf-8"
                ) as reader:

                    for line in reader:

                        if not line.strip():
                            continue

                        payload = json.loads(line)

                        with data_lock:
                            latest_data["timestamp"] = payload.get("timestamp")
                            latest_data["temperature"] = payload.get("temperature")
                            latest_data["humidity"] = payload.get("humidity")
                            latest_data["pressure"] = payload.get("pressure")
                            latest_data["status"] = "ONLINE"

                            last_received_time = time.monotonic()

                        print("Received sensor data:", payload)

                        # Save every received reading to PostgreSQL.
                        save_to_database(payload)

        except (ConnectionError, OSError) as error:
            print(f"Sensor connection lost: {error}")

        except json.JSONDecodeError as error:
            print(f"Invalid sensor JSON received: {error}")

        with data_lock:
            if (
                last_received_time is None
                or time.monotonic() - last_received_time > 6
            ):
                latest_data["status"] = "OFFLINE"

        print("Retrying sensor connection in 2 seconds...")
        time.sleep(2)


# --------------------------------------------------
# SOCKET 2: RECEIVE HEARTBEATS (UDP 5092)
# --------------------------------------------------

def start_heartbeat_receiver():

    global last_heartbeat_time

    heartbeat_socket = socket.socket(
        socket.AF_INET,
        socket.SOCK_DGRAM
    )

    heartbeat_socket.setsockopt(
        socket.SOL_SOCKET,
        socket.SO_REUSEADDR,
        1
    )

    heartbeat_socket.bind(("0.0.0.0", HEARTBEAT_PORT))

    print(
        f"Heartbeat receiver listening on UDP port "
        f"{HEARTBEAT_PORT}..."
    )

    while True:
        try:
            message, address = heartbeat_socket.recvfrom(4096)

            payload = json.loads(message.decode("utf-8"))

            with data_lock:
                last_heartbeat_time = time.monotonic()

                latest_data["device_status"] = "ONLINE"
                latest_data["heartbeat_timestamp"] = payload.get("timestamp")

            print("Received heartbeat:", payload)

        except (
            OSError,
            json.JSONDecodeError,
            UnicodeDecodeError
        ) as error:
            print(f"Heartbeat receive error: {error}")


# --------------------------------------------------
# SOCKET 4: RECEIVE SYSTEM EVENTS (TCP 5094)
# --------------------------------------------------

def start_event_receiver():

    print("Starting event receiver...")

    while True:
        try:
            with socket.create_connection(
                (EVENT_HOST, EVENT_PORT),
                timeout=10
            ) as connection:

                print("Connected to Sense HAT event server!")

                connection.settimeout(None)

                with connection.makefile(
                    "r",
                    encoding="utf-8"
                ) as reader:

                    for line in reader:

                        if not line.strip():
                            continue

                        event = json.loads(line)

                        print("Received system event:", event)

                        # Save received events to PostgreSQL.
                        save_event_to_database(event)

        except (ConnectionError, OSError) as error:
            print(f"Event connection unavailable: {error}")

        except json.JSONDecodeError as error:
            print(f"Invalid event JSON received: {error}")

        print("Retrying event connection in 3 seconds...")
        time.sleep(3)


# --------------------------------------------------
# CHECK SENSOR AND DEVICE STATUS
# --------------------------------------------------

def get_current_data():

    with data_lock:
        data = latest_data.copy()

        if (
            last_received_time is None
            or time.monotonic() - last_received_time > 6
        ):
            data["status"] = "OFFLINE"

        if (
            last_heartbeat_time is None
            or time.monotonic() - last_heartbeat_time > 6
        ):
            data["device_status"] = "OFFLINE"

        return data


# --------------------------------------------------
# SOCKET 5: DASHBOARD WEB SERVER (TCP 8090)
# --------------------------------------------------

@app.route("/")
def index():

    return render_template(
        "index.html",
        data=get_current_data()
    )


@app.route("/api/data")
def get_data():

    return jsonify(get_current_data())


# --------------------------------------------------
# START APPLICATION
# --------------------------------------------------

if __name__ == "__main__":

    # Attempt database initialization.
    init_db()

    # Start sensor receiver.
    sensor_thread = threading.Thread(
        target=start_sensor_receiver,
        daemon=True
    )

    # Start heartbeat receiver.
    heartbeat_thread = threading.Thread(
        target=start_heartbeat_receiver,
        daemon=True
    )

    # Start event receiver.
    event_thread = threading.Thread(
        target=start_event_receiver,
        daemon=True
    )

    sensor_thread.start()
    heartbeat_thread.start()
    event_thread.start()

    # Start Flask dashboard.
    app.run(
        host="0.0.0.0",
        port=DASHBOARD_PORT,
        debug=False
    )
