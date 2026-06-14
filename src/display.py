from __future__ import annotations

import cv2
import numpy as np

from face_locking import LockState, TrackedFace
from face_utils import draw_face_label

PANEL_BG = (24, 24, 24)
PANEL_FG = (240, 240, 240)
PANEL_MUTED = (160, 160, 160)
LOCKED_COLOR = (0, 220, 255)
LOST_COLOR = (0, 180, 255)
KNOWN_COLOR = (80, 220, 80)
UNKNOWN_COLOR = (80, 160, 255)
SEARCHING_COLOR = (0, 200, 255)
CENTER_GUIDE_COLOR = (100, 100, 100)


def _panel_size(lines: list[str], font_scale: float, line_height: int, padding: int) -> tuple[int, int]:
    font = cv2.FONT_HERSHEY_SIMPLEX
    max_width = 0
    for line in lines:
        (text_width, _), _ = cv2.getTextSize(line, font, font_scale, 1)
        max_width = max(max_width, text_width)
    width = max_width + padding * 2
    height = len(lines) * line_height + padding * 2
    return width, height


def draw_text_panel(
    frame: np.ndarray,
    origin: tuple[int, int],
    lines: list[str],
    *,
    font_scale: float = 0.52,
    line_height: int = 22,
    padding: int = 10,
    fg: tuple[int, int, int] = PANEL_FG,
    muted_lines: set[int] | None = None,
) -> None:
    if not lines:
        return

    x, y = origin
    width, height = _panel_size(lines, font_scale, line_height, padding)
    height = min(height, frame.shape[0] - y)
    width = min(width, frame.shape[1] - x)
    if width <= 0 or height <= 0:
        return

    roi = frame[y : y + height, x : x + width]
    overlay = roi.copy()
    cv2.rectangle(overlay, (0, 0), (width, height), PANEL_BG, cv2.FILLED)
    cv2.addWeighted(overlay, 0.78, roi, 0.22, 0, roi)

    font = cv2.FONT_HERSHEY_SIMPLEX
    text_y = y + padding + line_height - 6
    muted = muted_lines or set()
    for index, line in enumerate(lines):
        color = PANEL_MUTED if index in muted else fg
        cv2.putText(
            frame,
            line,
            (x + padding, text_y),
            font,
            font_scale,
            color,
            1,
            cv2.LINE_AA,
        )
        text_y += line_height


def draw_center_guide(frame: np.ndarray) -> None:
    center_x = frame.shape[1] // 2
    cv2.line(frame, (center_x, 0), (center_x, frame.shape[0]), CENTER_GUIDE_COLOR, 1, cv2.LINE_AA)


def draw_other_faces(frame: np.ndarray, faces: list[TrackedFace]) -> None:
    for face in faces:
        if face.is_locked:
            continue
        if face.identity.is_known:
            label = f"{face.identity.name} ({face.identity.score:.2f})"
            color = KNOWN_COLOR
        else:
            label = f"Unknown ({face.identity.score:.2f})"
            color = UNKNOWN_COLOR
        draw_face_label(frame, face.bbox, label, color)


def draw_locked_face(frame: np.ndarray, face: TrackedFace, state: LockState) -> None:
    if state.status == "LOST":
        label = f"LOST: {state.target_name}"
        color = LOST_COLOR
    else:
        label = f"LOCKED: {state.target_name} ({face.identity.score:.2f})"
        color = LOCKED_COLOR
    draw_face_label(frame, face.bbox, label, color)


def draw_status_hud(
    frame: np.ndarray,
    state: LockState,
    servo_command: str | None,
) -> None:
    status_line = state.status
    if state.status == "LOCKED" and state.actions is not None:
        move = state.actions.horizontal.replace("MOVE_", "")
        status_line = f"{state.status} · offset {state.actions.nose_offset:+.2f} · {move}"

    lines = [
        f"Target: {state.target_name}",
        f"Status: {status_line}",
    ]
    if servo_command:
        lines.append(f"Motor: {servo_command}")
    if state.status == "SEARCHING":
        lines.append("Scanning for enrolled speaker...")
    elif state.status == "LOST":
        lines.append("Speaker briefly out of frame")

    draw_text_panel(frame, (12, 12), lines)

    hint = "q quit  ·  r reload"
    draw_text_panel(frame, (12, frame.shape[0] - 44), [hint], font_scale=0.45, line_height=18, padding=8)
