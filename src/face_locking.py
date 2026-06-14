from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np

from actions import ActionAnalyzer, FaceActions
from detect import FaceDetection
from face_db import IdentityMatch, identify_face, sanitize_person_name
from face_utils import boxes_same_person, crop_face


@dataclass
class TrackedFace:
    bbox: tuple[int, int, int, int]
    detection_confidence: float
    identity: IdentityMatch
    keypoints: tuple | None = None
    is_locked: bool = False


@dataclass
class LockState:
    target_name: str
    status: str = "SEARCHING"
    locked_face: TrackedFace | None = None
    actions: FaceActions | None = None
    lost_frames: int = 0
    action_log: list[str] = field(default_factory=list)


def bbox_center(bbox: tuple[int, int, int, int]) -> tuple[float, float]:
    x1, y1, x2, y2 = bbox
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def center_distance(
    bbox_a: tuple[int, int, int, int],
    bbox_b: tuple[int, int, int, int],
) -> float:
    ax, ay = bbox_center(bbox_a)
    bx, by = bbox_center(bbox_b)
    return float(np.hypot(ax - bx, ay - by))


class FaceLockSession:
    def __init__(
        self,
        target_name: str,
        match_threshold: float = 0.45,
        max_lost_frames: int = 45,
        track_distance_px: float = 180.0,
    ) -> None:
        self.target_name = sanitize_person_name(target_name)
        self.match_threshold = match_threshold
        self.max_lost_frames = max_lost_frames
        self.track_distance_px = track_distance_px
        self.state = LockState(target_name=self.target_name)
        self.action_analyzer = ActionAnalyzer()
        self.gallery: dict[str, np.ndarray] = {}
        self._last_action_signature: str | None = None

    def set_gallery(self, gallery: dict[str, np.ndarray]) -> None:
        self.gallery = gallery

    def process_frame(
        self,
        detections: list[FaceDetection],
        embeddings: list[np.ndarray],
        frame_bgr: np.ndarray,
        frame_width: int,
        frame_height: int,
    ) -> tuple[list[TrackedFace], LockState]:
        tracked_faces: list[TrackedFace] = []

        for detection, embedding in zip(detections, embeddings):
            identity = identify_face(embedding, self.gallery, threshold=self.match_threshold)
            tracked_faces.append(
                TrackedFace(
                    bbox=detection.bbox,
                    detection_confidence=detection.confidence,
                    identity=identity,
                    keypoints=detection.keypoints,
                )
            )

        tracked_faces = self._dedupe_tracked_faces(tracked_faces)
        tracked_faces = self._upgrade_near_target_matches(tracked_faces)
        locked_candidate = self._select_locked_face(tracked_faces)
        if locked_candidate is None:
            self.state.lost_frames += 1
            if self.state.locked_face is not None and self.state.lost_frames <= self.max_lost_frames:
                self.state.status = "LOST"
            else:
                self.state.status = "SEARCHING"
                self.state.locked_face = None
                self.state.actions = None
        else:
            locked_candidate.is_locked = True
            self.state.locked_face = locked_candidate
            self.state.lost_frames = 0
            self.state.status = "LOCKED"
            tracked_faces = self._suppress_overlapping_faces(tracked_faces, locked_candidate)

            if locked_candidate.keypoints and len(locked_candidate.keypoints) >= 4:
                face_crop = crop_face(frame_bgr, locked_candidate.bbox)
                actions = self.action_analyzer.analyze(
                    locked_candidate.keypoints,
                    frame_width,
                    frame_height,
                    face_crop,
                    locked_candidate.bbox,
                )
                self.state.actions = actions
                self._record_action_changes(actions)
            else:
                self.state.actions = None

        if self.state.locked_face is not None:
            tracked_faces = self._suppress_overlapping_faces(tracked_faces, self.state.locked_face)

        return tracked_faces, self.state

    def _dedupe_tracked_faces(self, tracked_faces: list[TrackedFace]) -> list[TrackedFace]:
        """Keep one box per face — prefer target match, then best identity score."""
        if len(tracked_faces) <= 1:
            return tracked_faces

        def priority(face: TrackedFace) -> tuple:
            return (
                face.identity.name == self.target_name,
                face.identity.is_known,
                face.identity.score,
                face.detection_confidence,
            )

        ranked = sorted(tracked_faces, key=priority, reverse=True)
        kept: list[TrackedFace] = []
        for face in ranked:
            if all(not boxes_same_person(face.bbox, existing.bbox) for existing in kept):
                kept.append(face)
        return kept

    def _upgrade_near_target_matches(self, tracked_faces: list[TrackedFace]) -> list[TrackedFace]:
        """Single-speaker mode: treat strong near-matches as the enrolled target."""
        if len(self.gallery) != 1 or self.target_name not in self.gallery:
            return tracked_faces

        relaxed_threshold = max(0.38, self.match_threshold - 0.08)
        upgraded: list[TrackedFace] = []
        for face in tracked_faces:
            if face.identity.name is None and face.identity.score >= relaxed_threshold:
                upgraded.append(
                    TrackedFace(
                        bbox=face.bbox,
                        detection_confidence=face.detection_confidence,
                        identity=IdentityMatch(name=self.target_name, score=face.identity.score),
                        keypoints=face.keypoints,
                    )
                )
            else:
                upgraded.append(face)
        return upgraded

    def _suppress_overlapping_faces(
        self,
        tracked_faces: list[TrackedFace],
        locked_face: TrackedFace,
    ) -> list[TrackedFace]:
        """Hide duplicate boxes on the same person (one LOCKED, one Unknown)."""
        return [
            face
            for face in tracked_faces
            if face.is_locked or not boxes_same_person(face.bbox, locked_face.bbox)
        ]

    def _select_locked_face(self, tracked_faces: list[TrackedFace]) -> TrackedFace | None:
        candidates = [face for face in tracked_faces if face.identity.name == self.target_name]
        if not candidates:
            if self.state.locked_face is None:
                return None
            previous_bbox = self.state.locked_face.bbox
            nearby = [
                face
                for face in tracked_faces
                if boxes_same_person(face.bbox, previous_bbox)
            ]
            if not nearby:
                return None
            return max(nearby, key=lambda face: face.identity.score)

        if self.state.locked_face is not None:
            previous_bbox = self.state.locked_face.bbox
            candidates.sort(key=lambda face: center_distance(face.bbox, previous_bbox))
            nearest = candidates[0]
            if (
                center_distance(nearest.bbox, previous_bbox) <= self.track_distance_px
                or boxes_same_person(nearest.bbox, previous_bbox)
            ):
                return nearest
            return None

        return max(candidates, key=lambda face: face.identity.score)

    def _record_action_changes(self, actions: FaceActions) -> None:
        parts: list[str] = [actions.horizontal]
        if actions.smiling:
            parts.append("SMILE")
        if actions.blinked:
            parts.append("BLINK")
        if not actions.eyes_open:
            parts.append("EYES_CLOSED")

        signature = "|".join(parts)
        if signature == self._last_action_signature:
            return

        self._last_action_signature = signature
        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        message = f"[{timestamp}] {signature}"
        self.state.action_log.append(message)
        if len(self.state.action_log) > 8:
            self.state.action_log = self.state.action_log[-8:]
