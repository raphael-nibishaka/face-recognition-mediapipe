from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from detect import FaceKeypoint

RIGHT_EYE = 0
LEFT_EYE = 1
NOSE_TIP = 2
MOUTH_CENTER = 3

CALIBRATION_FRAMES = 24
OFFSET_SMOOTHING_ALPHA = 0.35
CENTER_ENTER_BAND = 0.15
CENTER_EXIT_BAND = 0.22
SMILE_RATIO_BOOST = 1.07
SMILE_MOUTH_DROP = 0.93
EYE_CLOSED_RATIO = 0.68
EYE_OPEN_RATIO = 0.82
BLINK_COOLDOWN_FRAMES = 8


@dataclass(frozen=True)
class FaceActions:
    horizontal: str
    smiling: bool
    eyes_open: bool
    blinked: bool
    smile_ratio: float
    eye_openness: float
    nose_offset: float


def _pixel(point: FaceKeypoint, width: int, height: int) -> tuple[float, float]:
    return point.x * width, point.y * height


def _distance(a: FaceKeypoint, b: FaceKeypoint, width: int, height: int) -> float:
    ax, ay = _pixel(a, width, height)
    bx, by = _pixel(b, width, height)
    return float(np.hypot(ax - bx, ay - by))


def _crop_point(
    point: FaceKeypoint,
    bbox: tuple[int, int, int, int],
    frame_width: int,
    frame_height: int,
) -> tuple[int, int]:
    x1, y1, _, _ = bbox
    px = int(point.x * frame_width) - x1
    py = int(point.y * frame_height) - y1
    return px, py


def _eye_patch_score(face_crop: np.ndarray, center_x: int, center_y: int) -> float:
    if face_crop.size == 0:
        return 0.0

    height, width = face_crop.shape[:2]
    patch_w = max(int(width * 0.18), 8)
    patch_h = max(int(height * 0.12), 6)

    left = max(center_x - patch_w // 2, 0)
    right = min(center_x + patch_w // 2, width)
    top = max(center_y - patch_h // 2, 0)
    bottom = min(center_y + patch_h // 2, height)

    if right <= left or bottom <= top:
        return 0.0

    patch = face_crop[top:bottom, left:right]
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    vertical_edges = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=3)
    return float(np.mean(np.abs(vertical_edges)))


def _mouth_smile_score(face_crop: np.ndarray) -> float:
    if face_crop.size == 0:
        return 0.0

    height, width = face_crop.shape[:2]
    top = int(height * 0.58)
    mouth_region = face_crop[top:, :]
    if mouth_region.size == 0:
        return 0.0

    gray = cv2.cvtColor(mouth_region, cv2.COLOR_BGR2GRAY)
    horizontal_edges = cv2.Sobel(gray, cv2.CV_64F, 1, 0, ksize=3)
    return float(np.mean(np.abs(horizontal_edges)))


class ActionAnalyzer:
    def __init__(self, center_band: float = CENTER_ENTER_BAND) -> None:
        self.center_band = center_band
        self._smoothed_offset = 0.0
        self._is_centered = False
        self._calibration_frames = 0
        self._baseline_smile_ratio = 0.0
        self._baseline_nose_mouth = 0.0
        self._baseline_mouth_score = 0.0
        self._baseline_eye_openness = 0.0
        self._eyes_closed = False
        self._blink_cooldown = 0
        self._smile_hold = 0

    def analyze(
        self,
        keypoints: tuple[FaceKeypoint, ...],
        frame_width: int,
        frame_height: int,
        face_crop: np.ndarray,
        bbox: tuple[int, int, int, int],
    ) -> FaceActions:
        right_eye = keypoints[RIGHT_EYE]
        left_eye = keypoints[LEFT_EYE]
        nose = keypoints[NOSE_TIP]
        mouth = keypoints[MOUTH_CENTER]

        nose_x, _ = _pixel(nose, frame_width, frame_height)
        raw_offset = (nose_x - (frame_width / 2.0)) / max(frame_width / 2.0, 1.0)

        if abs(raw_offset) < self.center_band:
            self._smoothed_offset *= 0.6
        else:
            self._smoothed_offset = (
                (1.0 - OFFSET_SMOOTHING_ALPHA) * self._smoothed_offset
                + OFFSET_SMOOTHING_ALPHA * raw_offset
            )
        normalized_offset = self._smoothed_offset

        band = CENTER_EXIT_BAND if self._is_centered else CENTER_ENTER_BAND
        if abs(normalized_offset) <= band:
            horizontal = "CENTERED"
            self._is_centered = True
        elif normalized_offset <= -band:
            horizontal = "MOVE_LEFT"
            self._is_centered = False
        elif normalized_offset >= band:
            horizontal = "MOVE_RIGHT"
            self._is_centered = False
        else:
            horizontal = "CENTERED"
            self._is_centered = True

        eye_distance = _distance(left_eye, right_eye, frame_width, frame_height)
        nose_mouth_distance = _distance(nose, mouth, frame_width, frame_height)
        smile_ratio = eye_distance / max(nose_mouth_distance, 1.0)
        mouth_score = _mouth_smile_score(face_crop)

        left_x, left_y = _crop_point(left_eye, bbox, frame_width, frame_height)
        right_x, right_y = _crop_point(right_eye, bbox, frame_width, frame_height)
        left_eye_score = _eye_patch_score(face_crop, left_x, left_y)
        right_eye_score = _eye_patch_score(face_crop, right_x, right_y)
        eye_openness = (left_eye_score + right_eye_score) / 2.0

        if self._calibration_frames < CALIBRATION_FRAMES:
            alpha = 1.0 / (self._calibration_frames + 1)
            self._baseline_smile_ratio = (1 - alpha) * self._baseline_smile_ratio + alpha * smile_ratio
            self._baseline_nose_mouth = (1 - alpha) * self._baseline_nose_mouth + alpha * nose_mouth_distance
            self._baseline_mouth_score = (1 - alpha) * self._baseline_mouth_score + alpha * mouth_score
            self._baseline_eye_openness = (1 - alpha) * self._baseline_eye_openness + alpha * eye_openness
            self._calibration_frames += 1
            smiling = False
            eyes_open = True
            blinked = False
        else:
            smile_ratio_signal = smile_ratio >= self._baseline_smile_ratio * SMILE_RATIO_BOOST
            mouth_raise_signal = nose_mouth_distance <= self._baseline_nose_mouth * SMILE_MOUTH_DROP
            mouth_curve_signal = mouth_score >= self._baseline_mouth_score * 1.12
            smile_hits = sum([smile_ratio_signal, mouth_raise_signal, mouth_curve_signal])

            if smile_hits >= 2:
                self._smile_hold = 6
            elif self._smile_hold > 0:
                self._smile_hold -= 1
            smiling = self._smile_hold > 0

            openness_ratio = eye_openness / max(self._baseline_eye_openness, 1e-6)
            eyes_open = openness_ratio >= EYE_OPEN_RATIO
            blinked = False

            if openness_ratio <= EYE_CLOSED_RATIO:
                self._eyes_closed = True
            elif self._eyes_closed and openness_ratio >= EYE_OPEN_RATIO and self._blink_cooldown == 0:
                blinked = True
                self._eyes_closed = False
                self._blink_cooldown = BLINK_COOLDOWN_FRAMES

            if self._blink_cooldown > 0:
                self._blink_cooldown -= 1

            self._baseline_eye_openness = (0.97 * self._baseline_eye_openness) + (0.03 * eye_openness)
            if not smiling:
                self._baseline_smile_ratio = (0.98 * self._baseline_smile_ratio) + (0.02 * smile_ratio)
                self._baseline_nose_mouth = (0.98 * self._baseline_nose_mouth) + (0.02 * nose_mouth_distance)
                self._baseline_mouth_score = (0.98 * self._baseline_mouth_score) + (0.02 * mouth_score)

        return FaceActions(
            horizontal=horizontal,
            smiling=smiling,
            eyes_open=eyes_open,
            blinked=blinked,
            smile_ratio=smile_ratio,
            eye_openness=eye_openness,
            nose_offset=normalized_offset,
        )
