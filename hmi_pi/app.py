from datetime import datetime
import json
import socket
import threading
from flask import Flask, jsonify, render_template
import psycopg2

app = Flask(__name__)

# ==========================================
# NAS POSTGRESQL CONFIGURATION
# ==========================================
DB_HOST = "192.168.X.X"  # Replace with your NAS IP when ready
DB_NAME = "sensor_db"
DB_USER = "postgres"
DB_PASSWORD = "securepassword123"
DB_PORT = "5432"

latest_data = {
    "timestamp": "Never",
    "temperature": "--",
    "humidity": "--",
    "pressure": "--",
    "status": "OFFLINE",
}


def get_db_connection():
  return psycopg2.connect(
      host=DB_HOST,
      database=DB_NAME,
      user=DB_USER,
      password=DB_PASSWORD,
      port=DB_PORT,
      connect_timeout=2,
  )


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
    print("✅ Database connected and tables verified successfully!")
  except Exception as e:
    print(f"⚠️ Database not connected yet (running in live-only mode): {e}")


def save_to_database(data):
  try:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
            INSERT INTO sensor_readings (timestamp, temperature, humidity, pressure)
            VALUES (%s, %s, %s, %s)
        """,
        (
            str(data.get("timestamp")),
            float(data.get("temperature", 0)),
            float(data.get("humidity", 0)),
            float(data.get("pressure", 0)),
        ),
    )
    conn.commit()
    cur.close()
    conn.close()
  except Exception as e:
    print(f"⚠️ Database offline / skipping save: {e}")


def tcp_sensor_listener():
  server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
  server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
  server.bind(("0.0.0.0", 5091))
  server.listen(5)
  print("TCP Sensor Listener started on port 5091...")

  while True:
    client_sock, addr = server.accept()
    try:
      raw_data = client_sock.recv(1024).decode("utf-8")
      if raw_data:
        parsed = json.loads(raw_data)
        latest_data["timestamp"] = parsed.get("timestamp")
        latest_data["temperature"] = parsed.get("temperature")
        latest_data["humidity"] = parsed.get("humidity")
        latest_data["pressure"] = parsed.get("pressure")
        latest_data["status"] = "ONLINE"

        save_to_database(parsed)
    except Exception as e:
      print(f"Error processing packet: {e}")
    finally:
      client_sock.close()


@app.route("/")
def index():
  return render_template("index.html")


@app.route("/api/data")
def get_data():
  return jsonify(latest_data)


if __name__ == "__main__":
  init_db()
  t = threading.Thread(target=tcp_sensor_listener, daemon=True)
  t.start()
  app.run(host="0.0.0.0", port=8090)