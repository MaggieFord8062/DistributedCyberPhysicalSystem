
from sense_hat import SenseHat
from datetime import datetime
import socket
import json
import time
import csv
import os

from sensor_config import get_reporting_interval

sense = SenseHat()

HOST = "0.0.0.0"
PORT = 5091

# Local event forwarding address
EVENT_HOST = "127.0.0.1"
EVENT_PORT = 5095

# NAS shared storage
NAS_CSV_FILE = "/mnt/team_nas/sensor_readings.csv"


def send_event(event_name, details):
    """Send an event to the local event server."""
    event = {
        "timestamp": datetime.now().isoformat(),
        "event": event_name,
        "details": details
    }

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as event_socket:
            event_socket.sendto(
                json.dumps(event).encode("utf-8"),
                (EVENT_HOST, EVENT_PORT)
            )

        print(f"Sent event: {event_name}")

    except OSError as error:
        print(f"Could not send event: {error}")


def save_to_nas(data):
    """Append sensor readings to the shared NAS CSV file."""
    try:
        with open(NAS_CSV_FILE, "a+", newline="") as csv_file:
            csv_file.seek(0, os.SEEK_END)

            writer = csv.writer(csv_file)

            # Create the header if the file is empty
            if csv_file.tell() == 0:
                writer.writerow([
                    "timestamp",
                    "temperature",
                    "humidity",
                    "pressure"
                ])

            writer.writerow([
                data["timestamp"],
                data["temperature"],
                data["humidity"],
                data["pressure"]
            ])

            csv_file.flush()

        print("Sensor reading saved to NAS.")

    except OSError as error:
        print(f"NAS storage unavailable; reading not saved: {error}")


server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind((HOST, PORT))
server.listen(1)

print(f"Sensor server listening on port {PORT}...")
print("Waiting for HMI connection...")

# Report successful sensor initialization
send_event(
    "SENSOR_SERVER_STARTED",
    "Sense HAT initialized successfully."
)

try:
    while True:
        connection, address = server.accept()
        print(f"HMI connected: {address}")

        try:
            while True:
                interval = get_reporting_interval()

                # Read the Sense HAT sensors
                try:
                    data = {
                        "timestamp": datetime.now().isoformat(),
                        "temperature": sense.get_temperature(),
                        "humidity": sense.get_humidity(),
                        "pressure": sense.get_pressure()
                    }

                except Exception as error:
                    send_event(
                        "SENSOR_READ_ERROR",
                        str(error)
                    )
                    print(f"Sensor read error: {error}")
                    time.sleep(interval)
                    continue

                # Save readings to the NAS
                save_to_nas(data)

                # Send readings to the HMI
                try:
                    message = json.dumps(data) + "\n"
                    connection.sendall(message.encode("utf-8"))

                    print(
                        f"Sent sensor data | "
                        f"Temperature: {data['temperature']:.2f} °C | "
                        f"Interval: {interval} seconds"
                    )

                except (BrokenPipeError, ConnectionResetError, OSError) as error:
                    print(f"HMI connection lost: {error}")
                    break

                time.sleep(interval)

        finally:
            connection.close()
            print("Closed HMI connection. Waiting for reconnection...")

except KeyboardInterrupt:
    print("\nSensor server stopped.")

finally:
    server.close()
