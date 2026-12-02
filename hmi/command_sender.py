
import socket
import json
import sys

LOCAL_SOCKET = "/tmp/hmi_command.sock"


def send_command(command_data):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(25)
            connection.connect(LOCAL_SOCKET)

            connection.sendall(
                (json.dumps(command_data) + "\n").encode("utf-8")
            )

            reader = connection.makefile("r", encoding="utf-8")
            response_line = reader.readline()

            if not response_line:
                print("No response from command server.")
                return

            response = json.loads(response_line)
            print(json.dumps(response, indent=4))

    except (ConnectionError, OSError) as error:
        print("Could not contact command server:", error)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python command_sender.py SET_INTERVAL 5")
        print("  python command_sender.py REQUEST_READING")
        print("  python command_sender.py DISCONNECT")
        sys.exit(1)

    command = sys.argv[1].upper()

    if command == "SET_INTERVAL":
        if len(sys.argv) != 3:
            print("Usage: python command_sender.py SET_INTERVAL 5")
            sys.exit(1)

        try:
            interval = float(sys.argv[2])
        except ValueError:
            print("Interval must be a number.")
            sys.exit(1)

        send_command({
            "command": "SET_INTERVAL",
            "interval": interval
        })

    elif command in ("REQUEST_READING", "DISCONNECT"):
        send_command({"command": command})

    else:
        print("Unknown command:", command)
        sys.exit(1)
