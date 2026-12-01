from datetime import datetime, timezone
import json
import os
import socket
import threading
from flask import Flask, jsonify, render_template

try:
    import psycopg2
except ImportError:
    psycopg2 = None

TCP_HOST = "0.0.0.0"
TCP_PORT = int(os.getenv("HMI_TCP_PORT", "5091"))
HTTP_PORT = int(os.getenv("HMI_HTTP_PORT", "8090"))

DB_HOST = os.getenv("DB_HOST", "")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "dcps_db")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

app = Flask(__name__)

state_lock = threading.Lock()
latest_state = {
    "status": "OFFLINE",
    "temperature": None,
    "humidity": None,
    "pressure": None,
    "timestamp": None,
    "db_connected": False,
    "db_message": "Live-only mode (no database configured)",
}


def try_connect_db():
    if not DB_HOST or DB_HOST == "192.168.X.X" or psycopg2 is None:
        return False, "Live-only mode (PostgreSQL host not configured)"
    try:
        conn = psycopg2.connect(
            host=DB_HOST,
            port=DB_PORT,
            dbname=DB_NAME,
            user=DB_USER,
            password=DB_PASSWORD,
            connect_timeout=3,
        )
        conn.close()
        return True, f"Connected to PostgreSQL at {DB_HOST}:{DB_PORT}"
    except Exception as exc:
        return False, f"Live-only mode: {exc}"


def save_reading_to_db(reading: dict):
    if not DB_HOST or DB_HOST == "192.168.X.X" or psycopg2 is None:
        return
    try:
        conn = psycopg2.connect(
            host=DB_HOST,
            port=DB_PORT,
            dbname=DB_NAME,
            user=DB_USER,
            password=DB_PASSWORD,
            connect_timeout=3,
        )
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS sensor_readings (
                        id SERIAL PRIMARY KEY,
                        recorded_at TIMESTAMPTZ NOT NULL,
                        temperature DOUBLE PRECISION,
                        humidity DOUBLE PRECISION,
                        pressure DOUBLE PRECISION
                    );
                    """
                )
                cur.execute(
                    """
                    INSERT INTO sensor_readings (recorded_at, temperature, humidity, pressure)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (
                        reading["timestamp"],
                        reading["temperature"],
                        reading["humidity"],
                        reading["pressure"],
                    ),
                )
        conn.close()
    except Exception as exc:
        with state_lock:
            latest_state["db_connected"] = False
            latest_state["db_message"] = f"DB insert skipped: {exc}"


def handle_client(conn: socket.socket, addr):
    try:
        chunks = []
        while True:
            data = conn.recv(4096)
            if not data:
                break
            chunks.append(data)
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not raw:
            return

        payload = json.loads(raw)
        now_iso = payload.get("timestamp") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

        reading = {
            "status": "ONLINE",
            "temperature": payload.get("temperature"),
            "humidity": payload.get("humidity"),
            "pressure": payload.get("pressure"),
            "timestamp": now_iso,
        }

        with state_lock:
            latest_state.update(reading)

        save_reading_to_db(reading)
        print(f"[TCP {addr}] Received: {reading}")
    except Exception as exc:
        print(f"[TCP {addr}] Error handling packet: {exc}")
    finally:
        conn.close()


def tcp_listener_loop():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((TCP_HOST, TCP_PORT))
    server.listen(16)
    print(f"TCP Sensor Listener started on port {TCP_PORT}...")
    while True:
        conn, addr = server.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()


@app.route("/")
def index():
    with state_lock:
        snapshot = dict(latest_state)
    return render_template("index.html", data=snapshot)


@app.route("/api/data")
def api_data():
    with state_lock:
        snapshot = dict(latest_state)
    return jsonify(snapshot)


if __name__ == "__main__":
    db_ok, db_msg = try_connect_db()
    with state_lock:
        latest_state["db_connected"] = db_ok
        latest_state["db_message"] = db_msg

    if not db_ok:
        print(f"⚠️ Database not connected yet ({db_msg})")

    listener_thread = threading.Thread(target=tcp_listener_loop, daemon=True)
    listener_thread.start()

    app.run(host="0.0.0.0", port=HTTP_PORT, debug=False)