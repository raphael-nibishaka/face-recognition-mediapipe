from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List
from urllib.request import urlretrieve

import cv2
import mediapipe as mp
import numpy as np

from face_utils import nms_by_bbox


@dataclass(frozen=True)
class FaceKeypoint:
    x: float
    y: float


@dataclass(frozen=True)
class FaceDetection:
    bbox: tuple[int, int, int, int]
    confidence: float
    keypoints: tuple[FaceKeypoint, ...] | None = None


class MediaPipeFaceDetector:
    """Face detector wrapper around MediaPipe Face Detection."""

    def __init__(
        self,
        min_detection_confidence: float = 0.6,
        model_selection: int = 0,
        model_path: str | None = None,
    ) -> None:
        self._backend: str
        self._face_detection = None
        self._face_detector = None

        if hasattr(mp, "solutions"):
            self._backend = "solutions"
            self._mp_face_detection = mp.solutions.face_detection
            self._face_detection = self._mp_face_detection.FaceDetection(
                model_selection=model_selection,
                min_detection_confidence=min_detection_confidence,
            )
            return

        self._backend = "tasks"
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        resolved_model_path = self._ensure_model(model_path=model_path, model_selection=model_selection)
        options = vision.FaceDetectorOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(resolved_model_path)),
            min_detection_confidence=min_detection_confidence,
        )
        self._face_detector = vision.FaceDetector.create_from_options(options)

    def _ensure_model(self, model_path: str | None, model_selection: int) -> Path:
        if model_path:
            candidate = Path(model_path).expanduser().resolve()
            if candidate.exists():
                return candidate
            raise FileNotFoundError(f"MediaPipe face model not found at '{candidate}'.")

        project_root = Path(__file__).resolve().parents[1]
        models_dir = project_root / "models"
        models_dir.mkdir(parents=True, exist_ok=True)

        if model_selection == 1:
            filename = "blaze_face_full_range.tflite"
            model_url = (
                "https://storage.googleapis.com/mediapipe-models/face_detector/"
                "blaze_face_full_range/float16/1/blaze_face_full_range.tflite"
            )
        else:
            filename = "blaze_face_short_range.tflite"
            model_url = (
                "https://storage.googleapis.com/mediapipe-models/face_detector/"
                "blaze_face_short_range/float16/1/blaze_face_short_range.tflite"
            )

        destination = models_dir / filename
        if not destination.exists():
            try:
                urlretrieve(model_url, destination)
            except Exception as exc:
                raise RuntimeError(
                    "Unable to download MediaPipe face model. "
                    f"Please download it manually from {model_url} to '{destination}'."
                ) from exc

        return destination

    def detect(self, frame_bgr: np.ndarray) -> List[FaceDetection]:
        if frame_bgr is None or frame_bgr.size == 0:
            return []

        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        frame_height, frame_width = frame_bgr.shape[:2]
        detections: List[FaceDetection] = []

        if self._backend == "solutions":
            result = self._face_detection.process(frame_rgb)
            if not result.detections:
                return []

            for detection in result.detections:
                rel_bbox = detection.location_data.relative_bounding_box
                x_min = int(rel_bbox.xmin * frame_width)
                y_min = int(rel_bbox.ymin * frame_height)
                width = int(rel_bbox.width * frame_width)
                height = int(rel_bbox.height * frame_height)

                x1 = max(0, x_min)
                y1 = max(0, y_min)
                x2 = min(frame_width - 1, x_min + max(0, width))
                y2 = min(frame_height - 1, y_min + max(0, height))

                if x2 <= x1 or y2 <= y1:
                    continue

                confidence = float(detection.score[0]) if detection.score else 0.0
                detections.append(
                    FaceDetection(bbox=(x1, y1, x2, y2), confidence=confidence, keypoints=None)
                )
            return nms_by_bbox(
                detections,
                bbox_getter=lambda det: det.bbox,
                score_getter=lambda det: det.confidence,
                iou_threshold=0.35,
            )

        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
        result = self._face_detector.detect(mp_image)
        for detection in result.detections:
            bbox = detection.bounding_box
            x_min = int(bbox.origin_x)
            y_min = int(bbox.origin_y)
            width = int(bbox.width)
            height = int(bbox.height)

            x1 = max(0, x_min)
            y1 = max(0, y_min)
            x2 = min(frame_width - 1, x_min + max(0, width))
            y2 = min(frame_height - 1, y_min + max(0, height))

            if x2 <= x1 or y2 <= y1:
                continue

            confidence = float(detection.categories[0].score) if detection.categories else 0.0
            keypoints = None
            if detection.keypoints:
                keypoints = tuple(
                    FaceKeypoint(x=float(point.x), y=float(point.y)) for point in detection.keypoints
                )
            detections.append(
                FaceDetection(bbox=(x1, y1, x2, y2), confidence=confidence, keypoints=keypoints)
            )

        return nms_by_bbox(
            detections,
            bbox_getter=lambda det: det.bbox,
            score_getter=lambda det: det.confidence,
            iou_threshold=0.35,
        )

    def close(self) -> None:
        if self._backend == "solutions" and self._face_detection is not None:
            self._face_detection.close()
            return
        if self._face_detector is not None:
            self._face_detector.close()
