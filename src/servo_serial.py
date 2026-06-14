from __future__ import annotations

import time
from dataclasses import dataclass

try:
    import serial
except ImportError:  # pragma: no cover
    serial = None

from face_locking import LockState

# Assessment motor commands (Activity 3 / Section 1.2)
MOTOR_SCAN = "SCAN"
MOTOR_LEFT = "LEFT"
MOTOR_RIGHT = "RIGHT"
MOTOR_STOP = "STOP"
MOTOR_OUT_OF_FRAME = "OUT_OF_FRAME"

SCAN_HOLD_FRAMES = 10
STOP_RESEND_INTERVAL_S = 0.4

# Legacy aliases accepted by firmware
LEGACY_SEARCH = "SEARCH"
LEGACY_MOVE_LEFT = "MOVE_LEFT"
LEGACY_MOVE_RIGHT = "MOVE_RIGHT"
LEGACY_CENTERED = "CENTERED"


@dataclass(frozen=True)
class ServoCommand:
    """Motor command for MQTT, logs, and serial/ESP8266."""

    motor_command: str
    reason: str

    @property
    def name(self) -> str:
        """Alias used by vision_node HUD and dashboard."""
        return self.motor_command


def command_for_state(state: LockState, invert_servo: bool = False) -> ServoCommand:
    if state.status == "LOST":
        return ServoCommand(MOTOR_OUT_OF_FRAME, reason="SPEAKER_TEMPORARILY_OCCLUDED")

    if state.status == "SEARCHING" or state.locked_face is None:
        return ServoCommand(MOTOR_SCAN, reason=state.status)

    if state.actions is None:
        return ServoCommand(MOTOR_SCAN, reason="NO_TRACKING_DATA")

    horizontal = state.actions.horizontal
    if horizontal == "CENTERED":
        return ServoCommand(MOTOR_STOP, reason="FACE_CENTERED")

    if horizontal == "MOVE_LEFT":
        motor = MOTOR_RIGHT if invert_servo else MOTOR_LEFT
        return ServoCommand(motor, reason="FACE_LEFT_OF_CENTER")

    if horizontal == "MOVE_RIGHT":
        motor = MOTOR_LEFT if invert_servo else MOTOR_RIGHT
        return ServoCommand(motor, reason="FACE_RIGHT_OF_CENTER")

    return ServoCommand(MOTOR_STOP, reason="UNKNOWN")


def _stabilize_command(command: ServoCommand, searching_streak: int) -> tuple[ServoCommand, int]:
    """Avoid SCAN on brief dropouts; hold STOP while re-acquiring."""
    if command.motor_command == MOTOR_SCAN:
        searching_streak += 1
        if searching_streak < SCAN_HOLD_FRAMES:
            return ServoCommand(MOTOR_STOP, reason="HOLD_UNTIL_SCAN"), searching_streak
        return command, searching_streak
    return command, 0


class ServoSerialController:
    """Send face-tracking commands to Arduino over USB serial."""

    def __init__(
        self,
        port: str,
        baud_rate: int = 115200,
        invert_servo: bool = False,
        min_send_interval_ms: int = 80,
    ) -> None:
        if serial is None:
            raise RuntimeError("pyserial is required. Install with: pip install pyserial")

        self._invert_servo = invert_servo
        self._min_send_interval_s = min_send_interval_ms / 1000.0
        self._last_command: str | None = None
        self._last_sent_at = 0.0
        self._searching_streak = 0
        self._connection = serial.Serial(port, baud_rate, timeout=1)
        time.sleep(2.0)
        self._connection.reset_input_buffer()

    def close(self) -> None:
        if self._connection and self._connection.is_open:
            self.send_command(MOTOR_STOP, force=True)
            self._connection.close()

    def update(self, state: LockState) -> ServoCommand:
        command = command_for_state(state, invert_servo=self._invert_servo)
        command, self._searching_streak = _stabilize_command(command, self._searching_streak)
        self.send_command(command.motor_command)
        return command

    def send_command(self, command: str, force: bool = False) -> None:
        now = time.monotonic()
        if (
            not force
            and command == self._last_command
            and command == MOTOR_STOP
            and (now - self._last_sent_at) < STOP_RESEND_INTERVAL_S
        ):
            return
        if (
            not force
            and command == self._last_command
            and command != MOTOR_STOP
            and (now - self._last_sent_at) < self._min_send_interval_s
        ):
            return

        self._connection.write(f"{command}\n".encode("ascii"))
        self._connection.flush()
        self._last_command = command
        self._last_sent_at = now
        self._read_arduino_replies()

    def _read_arduino_replies(self) -> None:
        while self._connection.in_waiting:
            line = self._connection.readline().decode("ascii", errors="ignore").strip()
            if line:
                print(f"[arduino] {line}", flush=True)


class ServoDryRunController:
    """Console-only controller for testing without Arduino connected."""

    def __init__(self, invert_servo: bool = False) -> None:
        self._invert_servo = invert_servo
        self._last_printed: str | None = None
        self._searching_streak = 0

    def close(self) -> None:
        print("[motor] STOP")

    def update(self, state: LockState) -> ServoCommand:
        command = command_for_state(state, invert_servo=self._invert_servo)
        command, self._searching_streak = _stabilize_command(command, self._searching_streak)
        if command.motor_command != self._last_printed:
            print(f"[motor] {command.motor_command} ({command.reason})")
            self._last_printed = command.motor_command
        return command
