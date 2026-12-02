
import socket
import json
import os
import queue
import threading
import time

HOST = "0.0.0.0"
PORT = 5093
LOCAL_SOCKET = "/tmp/hmi_command.sock"

pending_commands = queue.Queue()
running = True


def send_json(connection, data):
    connection.sendall(
        (json.dumps(data) + "\n").encode("utf-8")
    )


def handle_local_request(connection):
    try:
        reader = connection.makefile("r", encoding="utf-8")
        line = reader.readline()

        if not line:
            return

        command_data = json.loads(line)
        command = command_data.get("command", "").upper()

        if command not in ("SET_INTERVAL", "REQUEST_READING", "DISCONNECT"):
            send_json(connection, {
                "status": "ERROR",
                "message": "Unknown command."
            })
            return

        if command == "SET_INTERVAL":
            interval = float(command_data.get("interval", 0))

            if interval <= 0:
                send_json(connection, {
                    "status": "ERROR",
                    "message": "Interval must be greater than zero."
                })
                return

            command_data["interval"] = interval

        response_queue = queue.Queue()
        expires_at = time.monotonic() + 20

        pending_commands.put(
            (command_data, response_queue, expires_at)
        )

        try:
            response = response_queue.get(timeout=20)
        except queue.Empty:
            response = {
                "status": "ERROR",
                "message": "No response from Sense HAT. Check its connection."
            }

        send_json(connection, response)

    except (ValueError, OSError, json.JSONDecodeError) as error:
        try:
            send_json(connection, {
                "status": "ERROR",
                "message": str(error)
            })
        except OSError:
            pass

    finally:
        connection.close()


def local_command_listener():
    if os.path.exists(LOCAL_SOCKET):
        os.remove(LOCAL_SOCKET)

    local_server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    local_server.bind(LOCAL_SOCKET)
    os.chmod(LOCAL_SOCKET, 0o600)
    local_server.listen(5)

    print("Local command interface ready.")

    while running:
        try:
            connection, _ = local_server.accept()
            threading.Thread(
                target=handle_local_request,
                args=(connection,),
                daemon=True
            ).start()
        except OSError:
            break

    local_server.close()


def main():
    global running

    threading.Thread(
        target=local_command_listener,
        daemon=True
    ).start()

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(1)

    print(f"HMI command server listening on TCP port {PORT}.")
    print("Waiting for Sense HAT Pi...")

    try:
        while True:
            connection, address = server.accept()
            print(f"Sense HAT connected: {address}")

            with connection:
                reader = connection.makefile("r", encoding="utf-8")

                while True:
                    try:
                        command_data, response_queue, expires_at = (
                            pending_commands.get(timeout=0.5)
                        )
                    except queue.Empty:
                        continue

                    if time.monotonic() > expires_at:
                        response_queue.put({
                            "status": "ERROR",
                            "message": "Command expired before delivery."
                        })
                        continue

                    try:
                        send_json(connection, command_data)
                        response_line = reader.readline()

                        if not response_line:
                            response_queue.put({
                                "status": "ERROR",
                                "message": "Sense HAT disconnected."
                            })
                            break

                        response = json.loads(response_line)
                        response_queue.put(response)

                        print(
                            f"Command {command_data['command']}: "
                            f"{response.get('status', 'UNKNOWN')}"
                        )

                        if command_data["command"] == "DISCONNECT":
                            print("Sense HAT command client disconnected.")
                            break

                    except (OSError, json.JSONDecodeError) as error:
                        response_queue.put({
                            "status": "ERROR",
                            "message": str(error)
                        })
                        break

            print("Waiting for Sense HAT connection...")

    except KeyboardInterrupt:
        print("Command server stopping.")

    finally:
        running = False
        server.close()

        if os.path.exists(LOCAL_SOCKET):
            os.remove(LOCAL_SOCKET)


if __name__ == "__main__":
    main()
