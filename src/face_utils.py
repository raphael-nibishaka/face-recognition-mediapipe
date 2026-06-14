from __future__ import annotations

from typing import TypeVar

import cv2
import numpy as np

T = TypeVar("T")


def bbox_iou(
    bbox_a: tuple[int, int, int, int],
    bbox_b: tuple[int, int, int, int],
) -> float:
    ax1, ay1, ax2, ay2 = bbox_a
    bx1, by1, bx2, by2 = bbox_b
    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)
    if inter_x2 <= inter_x1 or inter_y2 <= inter_y1:
        return 0.0
    inter_area = (inter_x2 - inter_x1) * (inter_y2 - inter_y1)
    area_a = max(0, ax2 - ax1) * max(0, ay2 - ay1)
    area_b = max(0, bx2 - bx1) * max(0, by2 - by1)
    union = area_a + area_b - inter_area
    return inter_area / union if union > 0 else 0.0


def boxes_same_person(
    bbox_a: tuple[int, int, int, int],
    bbox_b: tuple[int, int, int, int],
    iou_threshold: float = 0.2,
    center_scale: float = 0.55,
) -> bool:
    """True when two boxes likely belong to the same face."""
    if bbox_iou(bbox_a, bbox_b) >= iou_threshold:
        return True

    ax1, ay1, ax2, ay2 = bbox_a
    bx1, by1, bx2, by2 = bbox_b
    avg_width = ((ax2 - ax1) + (bx2 - bx1)) / 2.0
    avg_height = ((ay2 - ay1) + (by2 - by1)) / 2.0
    max_center_dist = max(avg_width, avg_height) * center_scale

    acx = (ax1 + ax2) / 2.0
    acy = (ay1 + ay2) / 2.0
    bcx = (bx1 + bx2) / 2.0
    bcy = (by1 + by2) / 2.0
    return float(np.hypot(acx - bcx, acy - bcy)) <= max_center_dist


def nms_by_bbox(
    items: list[T],
    bbox_getter,
    score_getter,
    iou_threshold: float = 0.45,
) -> list[T]:
    """Drop overlapping boxes, keeping the highest-scoring detection."""
    if len(items) <= 1:
        return items

    ranked = sorted(items, key=score_getter, reverse=True)
    kept: list[T] = []
    for item in ranked:
        bbox = bbox_getter(item)
        if all(bbox_iou(bbox, bbox_getter(existing)) < iou_threshold for existing in kept):
            kept.append(item)
    return kept


def crop_face(frame: np.ndarray, bbox: tuple[int, int, int, int], padding: float = 0.15) -> np.ndarray:
    x1, y1, x2, y2 = bbox
    width = x2 - x1
    height = y2 - y1
    pad_x = int(width * padding)
    pad_y = int(height * padding)

    frame_height, frame_width = frame.shape[:2]
    left = max(0, x1 - pad_x)
    top = max(0, y1 - pad_y)
    right = min(frame_width, x2 + pad_x)
    bottom = min(frame_height, y2 + pad_y)
    return frame[top:bottom, left:right].copy()


def draw_face_label(
    frame: np.ndarray,
    bbox: tuple[int, int, int, int],
    label: str,
    color: tuple[int, int, int],
) -> None:
    x1, y1, x2, y2 = bbox
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.55
    thickness = 2
    (text_width, text_height), baseline = cv2.getTextSize(label, font, scale, thickness)
    label_top = max(y1 - text_height - baseline - 8, 0)
    label_bottom = label_top + text_height + baseline + 8
    label_right = min(x1 + text_width + 12, frame.shape[1] - 1)

    cv2.rectangle(frame, (x1, label_top), (label_right, label_bottom), color, cv2.FILLED)
    cv2.putText(
        frame,
        label,
        (x1 + 6, label_bottom - baseline - 4),
        font,
        scale,
        (0, 0, 0),
        thickness,
        cv2.LINE_AA,
    )
