"""Send test motor commands over MQTT to verify ESP8266 servo wiring."""
from __future__ import annotations

import json
import sys
import time

import paho.mqtt.client as mqtt

TOPIC = "vision/retinators/servo"
BROKER = "localhost"
PORT = 1883

COMMANDS = ("LEFT", "STOP", "RIGHT", "STOP", "SCAN")


def main() -> int:
    print(f"Publishing test commands to {TOPIC} on {BROKER}:{PORT}")
    print("Watch the ESP8266 servo — it should move left, stop, right, stop, then scan.\n")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect(BROKER, PORT, 60)

    for command in COMMANDS:
        payload = {
            "motor_command": command,
            "servo_command": command,
            "status": "TEST",
            "speaker_id": "test",
            "confidence_score": 1.0,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        client.publish(TOPIC, json.dumps(payload))
        print(f"  -> {command}")
        time.sleep(2)

    client.disconnect()
    print("\nDone. If the servo did not move, check:")
    print("  1. Backend running: .\\scripts\\start-backend.ps1")
    print("  2. ESP8266 flashed with esp8266/face_servo/face_servo.ino")
    print("  3. ESP8266 on same WiFi as PC (MQTT_BROKER in face_servo.ino)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
