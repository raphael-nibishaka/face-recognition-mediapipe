from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from face_locking import LockState, TrackedFace
from servo_serial import ServoCommand

LOG_DIR = Path(__file__).resolve().parents[1] / "data" / "logs"

CSV_FIELDS = [
    "timestamp",
    "speaker_id",
    "confidence_score",
    "lock_status",
    "motor_command",
    "horizontal_offset",
    "faces_detected",
]


@dataclass
class SessionLogger:
    """Assessment evidence log: speaker ID, confidence, timestamps, motor commands."""

    speaker_id: str
    csv_path: Path
    json_path: Path
    _row_count: int = 0

    def __init__(self, speaker_id: str, log_dir: Path | None = None) -> None:
        directory = log_dir or LOG_DIR
        directory.mkdir(parents=True, exist_ok=True)

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        safe_name = speaker_id.replace(" ", "_")
        self.speaker_id = speaker_id
        self.csv_path = directory / f"{safe_name}_session_{stamp}.csv"
        self.json_path = directory / f"{safe_name}_session_{stamp}.json"

        with self.csv_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writeheader()

    def log_frame(
        self,
        state: LockState,
        servo_command: ServoCommand,
        tracked_faces: list[TrackedFace],
    ) -> None:
        confidence = 0.0
        if state.locked_face is not None:
            confidence = state.locked_face.identity.score

        horizontal_offset = ""
        if state.actions is not None:
            horizontal_offset = f"{state.actions.nose_offset:.4f}"

        row = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "speaker_id": state.target_name,
            "confidence_score": f"{confidence:.4f}",
            "lock_status": state.status,
            "motor_command": servo_command.motor_command,
            "horizontal_offset": horizontal_offset,
            "faces_detected": str(len(tracked_faces)),
        }

        with self.csv_path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writerow(row)

        self._row_count += 1

    def close(self) -> None:
        summary: dict = {
            "speaker_id": self.speaker_id,
            "rows_logged": self._row_count,
            "csv_log": str(self.csv_path),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }

        if self._row_count > 0:
            try:
                import pandas as pd

                frame = pd.read_csv(self.csv_path)
                summary["motor_command_counts"] = (
                    frame["motor_command"].value_counts().to_dict()
                )
                summary["mean_confidence_when_locked"] = float(
                    frame.loc[frame["lock_status"] == "LOCKED", "confidence_score"].mean()
                )
            except Exception:
                pass

        with self.json_path.open("w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2)

        print(f"Session log saved: {self.csv_path}")
