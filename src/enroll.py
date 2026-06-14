from __future__ import annotations

import argparse
import sys
import time

import cv2
import numpy as np

from camera_utils import destroy_preview_windows, find_best_camera_index, format_camera_list, open_camera, read_frame, show_preview
from detect import MediaPipeFaceDetector
from embedder import ArcFaceEmbedder
from face_db import is_enrolled, save_enrollment, verify_identity
from face_utils import crop_face


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Enroll a face into data/db/<name>/")
    parser.add_argument("--name", required=True, help="Person name for enrollment")
    parser.add_argument(
        "--camera-index",
        type=int,
        default=-1,
        help="Camera index (-1 = auto-select external USB / highest resolution)",
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=15,
        help="Number of face samples to capture (assessment: 10-30)",
    )
    parser.add_argument("--min-confidence", type=float, default=0.7, help="Minimum detection confidence")
    parser.add_argument(
        "--verify-samples",
        type=int,
        default=3,
        help="Verification captures after enrollment",
    )
    parser.add_argument(
        "--match-threshold",
        type=float,
        default=0.45,
        help="Cosine similarity threshold for verification",
    )
    parser.add_argument(
        "--no-mirror",
        action="store_true",
        help="Disable horizontal flip (default: mirror mode)",
    )
    return parser.parse_args()


def pick_best_face(detections):
    if not detections:
        return None
    return max(detections, key=lambda item: item.confidence)


def draw_status(frame: np.ndarray, lines: list[str]) -> None:
    y = 28
    for line in lines:
        cv2.putText(
            frame,
            line,
            (12, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.62,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        y += 28


def capture_samples(
    cap: cv2.VideoCapture,
    detector: MediaPipeFaceDetector,
    embedder: ArcFaceEmbedder,
    target_count: int,
    min_confidence: float,
    mirror: bool,
    person_name: str,
) -> tuple[list[np.ndarray], list[np.ndarray]]:
    embeddings: list[np.ndarray] = []
    crops: list[np.ndarray] = []
    last_capture_at = 0.0
    cooldown_seconds = 0.35

    while len(embeddings) < target_count:
        ok, frame = read_frame(cap)
        if not ok:
            raise RuntimeError("Camera read failed during enrollment.")

        if mirror:
            frame = cv2.flip(frame, 1)

        detections = [d for d in detector.detect(frame) if d.confidence >= min_confidence]
        best_face = pick_best_face(detections)

        display = frame.copy()
        status = [
            f"Enrolling: {person_name}",
            f"Samples: {len(embeddings)}/{target_count}",
            "Press SPACE to capture (one face only)",
            "Press q to cancel",
        ]

        if len(detections) > 1:
            status.append("Show only one face")
        elif best_face is None:
            status.append("No face detected")
        else:
            x1, y1, x2, y2 = best_face.bbox
            cv2.rectangle(display, (x1, y1), (x2, y2), (0, 220, 0), 2)
            status.append(f"Ready ({best_face.confidence:.2f})")

        draw_status(display, status)
        show_preview("Face Enrollment", display)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            raise KeyboardInterrupt("Enrollment cancelled.")
        if key != ord(" "):
            continue
        if len(detections) != 1 or best_face is None:
            continue

        now = time.monotonic()
        if now - last_capture_at < cooldown_seconds:
            continue

        face_crop = crop_face(frame, best_face.bbox)
        if face_crop.size == 0:
            continue

        embedding = embedder.embed(face_crop)
        embeddings.append(embedding)
        crops.append(face_crop)
        last_capture_at = now

    return crops, embeddings


def verify_enrollment(
    cap: cv2.VideoCapture,
    detector: MediaPipeFaceDetector,
    embedder: ArcFaceEmbedder,
    person_name: str,
    verify_samples: int,
    min_confidence: float,
    mirror: bool,
    threshold: float,
) -> tuple[bool, list[float]]:
    scores: list[float] = []
    passed = 0

    for _ in range(verify_samples):
        ok, frame = read_frame(cap)
        if not ok:
            break

        if mirror:
            frame = cv2.flip(frame, 1)

        detections = [d for d in detector.detect(frame) if d.confidence >= min_confidence]
        best_face = pick_best_face(detections)
        if best_face is None:
            scores.append(0.0)
            continue

        face_crop = crop_face(frame, best_face.bbox)
        if face_crop.size == 0:
            scores.append(0.0)
            continue

        embedding = embedder.embed(face_crop)
        matched, score = verify_identity(person_name, embedding, threshold=threshold)
        scores.append(score)
        if matched:
            passed += 1

        display = frame.copy()
        x1, y1, x2, y2 = best_face.bbox
        color = (0, 220, 0) if matched else (0, 0, 220)
        cv2.rectangle(display, (x1, y1), (x2, y2), color, 2)
        draw_status(
            display,
            [
                f"Verifying: {person_name}",
                f"Score: {score:.3f} (need >= {threshold:.2f})",
                f"Checks passed: {passed}/{verify_samples}",
            ],
        )
        show_preview("Face Enrollment", display)
        cv2.waitKey(350)

    required_passes = max(1, verify_samples // 2 + verify_samples % 2)
    return passed >= required_passes, scores


def main() -> int:
    args = parse_args()
    mirror = not args.no_mirror
    person_name = args.name.strip()

    if args.samples < 3:
        print("Use at least 3 samples for stable enrollment.", file=sys.stderr)
        return 1

    if args.camera_index < 0:
        print(format_camera_list(), flush=True)
        args.camera_index = find_best_camera_index(prefer_external=True)

    try:
        cap, _ = open_camera(args.camera_index, prefer_external=True)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    detector = MediaPipeFaceDetector(min_detection_confidence=args.min_confidence)
    embedder = ArcFaceEmbedder()

    try:
        crops, embedding_list = capture_samples(
            cap=cap,
            detector=detector,
            embedder=embedder,
            target_count=args.samples,
            min_confidence=args.min_confidence,
            mirror=mirror,
            person_name=person_name,
        )

        record = save_enrollment(
            name=person_name,
            embeddings=np.stack(embedding_list, axis=0),
            sample_images=crops,
        )

        verified, scores = verify_enrollment(
            cap=cap,
            detector=detector,
            embedder=embedder,
            person_name=record.name,
            verify_samples=args.verify_samples,
            min_confidence=args.min_confidence,
            mirror=mirror,
            threshold=args.match_threshold,
        )

        if not is_enrolled(record.name):
            print("Enrollment files were not saved correctly.", file=sys.stderr)
            return 1

        if verified:
            print(f"Enrollment successful for '{record.name}'.")
            print(f"Saved to: {record.person_dir}")
            print(f"Samples stored: {record.sample_count}")
            if scores:
                print(f"Verification scores: {', '.join(f'{s:.3f}' for s in scores)}")
            return 0

        print(f"Enrollment saved for '{record.name}', but verification failed.", file=sys.stderr)
        print(f"Saved to: {record.person_dir}", file=sys.stderr)
        if scores:
            print(f"Verification scores: {', '.join(f'{s:.3f}' for s in scores)}", file=sys.stderr)
        print("Try enrolling again with better lighting and a clear front-facing pose.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Enrollment cancelled.", file=sys.stderr)
        return 130
    finally:
        detector.close()
        cap.release()
        destroy_preview_windows()


if __name__ == "__main__":
    raise SystemExit(main())
