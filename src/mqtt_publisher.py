from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

from face_locking import LockState, TrackedFace
from servo_serial import ServoCommand


class VisionMqttPublisher:
    """Publish face-locking state to MQTT for the live dashboard."""

    def __init__(
        self,
        broker: str = "localhost",
        port: int = 1883,
        team_id: str = "retinators",
        heartbeat_interval_s: float = 2.0,
        snapshot_interval_s: float = 0.5,
    ) -> None:
        self._team_id = team_id
        self._prefix = f"vision/{team_id}"
        self._heartbeat_interval_s = heartbeat_interval_s
        self._snapshot_interval_s = snapshot_interval_s
        self._last_heartbeat_at = 0.0
        self._last_snapshot_at = 0.0

        self._broker = broker
        self._port = port
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self._connect_with_retry()

    def _connect_with_retry(self, attempts: int = 10, delay_s: float = 1.0) -> None:
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                self._client.connect(self._broker, self._port, keepalive=60)
                self._client.loop_start()
                return
            except Exception as exc:
                last_error = exc
                if attempt < attempts:
                    time.sleep(delay_s)
        raise RuntimeError(
            f"MQTT broker unavailable at {self._broker}:{self._port}. "
            "Start the backend first: .\\scripts\\start-backend.ps1"
        ) from last_error

    def close(self) -> None:
        payload = json.dumps({"status": "offline", "timestamp": _utc_now()})
        self._client.publish(f"{self._prefix}/heartbeat", payload, qos=0, retain=False)
        self._client.loop_stop()
        self._client.disconnect()

    def publish_frame_state(
        self,
        state: LockState,
        tracked_faces: list[TrackedFace],
        servo_command: ServoCommand,
        enrolled_names: list[str],
        snapshot_jpeg: bytes | None = None,
    ) -> None:
        confidence_score = 0.0
        if state.locked_face is not None:
            confidence_score = state.locked_face.identity.score

        movement_payload = {
            "status": state.status,
            "target": state.target_name,
            "speaker_id": state.target_name,
            "locked": state.status == "LOCKED",
            "confidence_score": round(confidence_score, 4),
            "motor_command": servo_command.motor_command,
            "servo_command": servo_command.motor_command,
            "servo_reason": servo_command.reason,
            "faces_detected": len(tracked_faces),
            "faces": [
                {
                    "name": face.identity.name or "Unknown",
                    "score": round(face.identity.score, 3),
                    "locked": face.is_locked,
                    "confidence": round(face.detection_confidence, 3),
                }
                for face in tracked_faces
            ],
            "enrolled_names": enrolled_names,
            "enrolled_count": len(enrolled_names),
            "action_log": list(state.action_log),
            "timestamp": _utc_now(),
        }

        if state.actions is not None:
            movement_payload["actions"] = {
                "horizontal": state.actions.horizontal,
                "smiling": state.actions.smiling,
                "eyes_open": state.actions.eyes_open,
                "blinked": state.actions.blinked,
                "smile_ratio": round(state.actions.smile_ratio, 3),
                "nose_offset": round(state.actions.nose_offset, 3),
            }
        else:
            movement_payload["actions"] = None

        self._client.publish(
            f"{self._prefix}/movement",
            json.dumps(movement_payload),
            qos=0,
            retain=False,
        )

        # Tiny payload every frame — ESP8266 receives this reliably (movement is ~500+ bytes).
        servo_payload = {
            "motor_command": servo_command.motor_command,
            "reason": servo_command.reason,
            "timestamp": _utc_now(),
        }
        self._client.publish(
            f"{self._prefix}/servo",
            json.dumps(servo_payload),
            qos=0,
            retain=False,
        )

        now = time.monotonic()
        if now - self._last_heartbeat_at >= self._heartbeat_interval_s:
            heartbeat_payload = {
                "status": "online",
                "team": self._team_id,
                "lock_status": state.status,
                "timestamp": _utc_now(),
            }
            self._client.publish(
                f"{self._prefix}/heartbeat",
                json.dumps(heartbeat_payload),
                qos=0,
                retain=False,
            )
            self._last_heartbeat_at = now

        if snapshot_jpeg and (now - self._last_snapshot_at) >= self._snapshot_interval_s:
            snapshot_payload = {
                "image": base64.b64encode(snapshot_jpeg).decode("ascii"),
                "target": state.target_name,
                "status": state.status,
                "timestamp": _utc_now(),
            }
            self._client.publish(
                f"{self._prefix}/snapshot",
                json.dumps(snapshot_payload),
                qos=0,
                retain=False,
            )
            self._last_snapshot_at = now


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
