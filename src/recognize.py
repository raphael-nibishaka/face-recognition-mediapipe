from __future__ import annotations

import argparse
import sys

import cv2

from camera_utils import destroy_preview_windows, find_best_camera_index, format_camera_list, open_camera, read_frame, show_preview
from detect import MediaPipeFaceDetector
from embedder import ArcFaceEmbedder
from face_db import identify_face, list_enrolled, load_gallery
from face_utils import crop_face, draw_face_label

KNOWN_COLOR = (0, 220, 0)
UNKNOWN_COLOR = (0, 140, 255)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Recognize multiple faces and label enrolled identities.")
    parser.add_argument(
        "--camera-index",
        type=int,
        default=-1,
        help="Camera index (-1 = auto-select external USB / highest resolution)",
    )
    parser.add_argument("--min-confidence", type=float, default=0.6, help="Minimum face detection confidence")
    parser.add_argument(
        "--match-threshold",
        type=float,
        default=0.45,
        help="Cosine similarity threshold for known identity",
    )
    parser.add_argument(
        "--no-mirror",
        action="store_true",
        help="Disable horizontal flip (default: mirror mode)",
    )
    return parser.parse_args()


def draw_hud(frame, enrolled_names: list[str], mirror: bool) -> None:
    lines = [
        f"Enrolled: {len(enrolled_names)}",
        "Press r to reload database",
        "Press q to quit",
    ]
    if not enrolled_names:
        lines.insert(1, "No enrolled faces found. Run enroll.py first.")

    y = 28
    for line in lines:
        cv2.putText(
            frame,
            line,
            (12, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.58,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        y += 26


def main() -> int:
    args = parse_args()
    mirror = not args.no_mirror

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
    gallery = load_gallery()
    enrolled_names = list_enrolled()

    if not enrolled_names:
        print("Warning: no enrolled faces in data/db/. Labels will show as Unknown.", file=sys.stderr)

    try:
        while True:
            ok, frame = read_frame(cap)
            if not ok:
                break

            if mirror:
                frame = cv2.flip(frame, 1)

            detections = [face for face in detector.detect(frame) if face.confidence >= args.min_confidence]

            for face in detections:
                face_crop = crop_face(frame, face.bbox)
                if face_crop.size == 0:
                    continue

                try:
                    embedding = embedder.embed(face_crop)
                    match = identify_face(embedding, gallery, threshold=args.match_threshold)
                except ValueError:
                    continue

                if match.is_known:
                    label = f"{match.name} ({match.score:.2f})"
                    color = KNOWN_COLOR
                else:
                    label = f"Unknown ({match.score:.2f})"
                    color = UNKNOWN_COLOR

                draw_face_label(frame, face.bbox, label, color)

            draw_hud(frame, enrolled_names, mirror)
            show_preview("Face Recognition", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("r"):
                gallery = load_gallery()
                enrolled_names = list_enrolled()
    finally:
        detector.close()
        cap.release()
        destroy_preview_windows()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
