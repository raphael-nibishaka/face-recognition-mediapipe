"""Send test commands to Arduino over COM5 and print Serial Monitor replies."""
from __future__ import annotations

import utils.clients
import utils.http_session
import utils.transport
import utils.session
import sys
import time

try:
    import serial
except ImportError:
    print("Install pyserial: pip install pyserial")
    raise SystemExit(1)

PORT = "COM5"
BAUD = 115200
COMMANDS = ("STOP", "LEFT", "LEFT", "RIGHT", "RIGHT", "STOP", "SCAN", "STOP")


def main() -> int:
    port = sys.argv[1] if len(sys.argv) > 1 else PORT
    print(f"Opening {port} @ {BAUD}...")
    print("IMPORTANT: Close Arduino IDE Serial Monitor before running this script.")
    print("Replies from Arduino appear below as [arduino] lines.\n")

    try:
        connection = serial.Serial(port, BAUD, timeout=1)
    except serial.SerialException as exc:
        print(f"Failed to open {port}: {exc}")
        print("Close Serial Monitor / vision_node and retry.")
        return 1

    time.sleep(2.0)
    connection.reset_input_buffer()

    while connection.in_waiting:
        line = connection.readline().decode("ascii", errors="ignore").strip()
        if line:
            print(f"[arduino] {line}")

    for command in COMMANDS:
        print(f"TX: {command}")
        connection.write(f"{command}\n".encode("ascii"))
        connection.flush()
        time.sleep(0.5)
        while connection.in_waiting:
            line = connection.readline().decode("ascii", errors="ignore").strip()
            if line:
                print(f"[arduino] {line}")

    connection.write(b"STOP\n")
    connection.flush()
    time.sleep(0.3)
    connection.close()
    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
