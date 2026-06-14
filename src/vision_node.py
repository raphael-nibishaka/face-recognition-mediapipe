from __future__ import annotations

import argparse
import sys

import cv2

from camera_utils import destroy_preview_windows, find_best_camera_index, format_camera_list, open_camera, read_frame, reopen_camera, show_preview, warmup_capture
from detect import MediaPipeFaceDetector
from embedder import ArcFaceEmbedder
from face_db import is_enrolled, list_enrolled, load_gallery, sanitize_person_name
from face_locking import FaceLockSession, LockState, TrackedFace
from face_utils import boxes_same_person, crop_face, draw_face_label


def _overlaps_locked(face: TrackedFace, locked_face: TrackedFace) -> bool:
    return boxes_same_person(face.bbox, locked_face.bbox)
from mqtt_publisher import VisionMqttPublisher
from session_logger import SessionLogger
from servo_serial import ServoDryRunController, ServoSerialController

LOCKED_COLOR = (0, 255, 255)
KNOWN_COLOR = (0, 220, 0)
UNKNOWN_COLOR = (0, 140, 255)
SEARCHING_COLOR = (0, 165, 255)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Face locking with multi-face recognition and action tracking.")
    parser.add_argument("--name", required=True, help="Enrolled person name to lock onto")
    parser.add_argument(
        "--camera-index",
        type=int,
        default=1,
        help="Camera index (default: 1 = external FalkonEye USB, use -1 for same)",
    )
    parser.add_argument("--min-confidence", type=float, default=0.6, help="Minimum face detection confidence")
    parser.add_argument("--match-threshold", type=float, default=0.45, help="Recognition match threshold")
    parser.add_argument(
        "--no-mirror",
        action="store_true",
        help="Disable horizontal flip (default: mirror mode)",
    )
    parser.add_argument(
        "--serial-port",
        default=None,
        help="Arduino UNO USB port (e.g. COM5). Omit for ESP8266 servo via MQTT.",
    )
    parser.add_argument("--baud-rate", type=int, default=115200, help="Serial baud rate")
    parser.add_argument(
        "--invert-servo",
        action="store_true",
        help="Invert left/right servo direction if the mount is reversed",
    )
    parser.add_argument("--mqtt-broker", default="localhost", help="MQTT broker host")
    parser.add_argument("--mqtt-port", type=int, default=1883, help="MQTT broker port")
    parser.add_argument("--mqtt-team", default="retinators", help="MQTT team namespace")
    parser.add_argument(
        "--no-mqtt",
        action="store_true",
        help="Disable MQTT publishing to dashboard",
    )
    parser.add_argument(
        "--no-log",
        action="store_true",
        help="Disable CSV session logging (assessment evidence)",
    )
    return parser.parse_args()


def encode_jpeg(face_crop) -> bytes | None:
    if face_crop is None or face_crop.size == 0:
        return None
    ok, encoded = cv2.imencode(".jpg", face_crop, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    if not ok:
        return None
    return encoded.tobytes()


def draw_locked_face(frame, face: TrackedFace, state: LockState) -> None:
    label = f"LOCKED: {state.target_name} ({face.identity.score:.2f})"
    draw_face_label(frame, face.bbox, label, LOCKED_COLOR)

    if state.actions is None:
        return

    x1, y1, x2, y2 = face.bbox
    action_lines = [
        f"Move: {state.actions.horizontal}",
        f"Smile: {'YES' if state.actions.smiling else 'no'}",
        f"Eyes: {'OPEN' if state.actions.eyes_open else 'CLOSED'}",
    ]
    if state.actions.blinked:
        action_lines.append("Blink detected")

    y = y2 + 22
    for line in action_lines:
        cv2.putText(
            frame,
            line,
            (x1, min(y, frame.shape[0] - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            LOCKED_COLOR,
            1,
            cv2.LINE_AA,
        )
        y += 18


def draw_other_faces(
    frame,
    faces: list[TrackedFace],
    locked_face: TrackedFace | None = None,
) -> None:
    for face in faces:
        if face.is_locked:
            continue
        if locked_face is not None and _overlaps_locked(face, locked_face):
            continue

        if face.identity.is_known:
            label = f"{face.identity.name} ({face.identity.score:.2f})"
            color = KNOWN_COLOR
        else:
            label = f"Unknown ({face.identity.score:.2f})"
            color = UNKNOWN_COLOR
        draw_face_label(frame, face.bbox, label, color)


def draw_center_guide(frame) -> None:
    center_x = frame.shape[1] // 2
    cv2.line(frame, (center_x, 0), (center_x, frame.shape[0]), (180, 180, 180), 1)
    cv2.putText(
        frame,
        "CENTER",
        (center_x - 34, 18),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (180, 180, 180),
        1,
        cv2.LINE_AA,
    )


def draw_hud(frame, state: LockState, enrolled_names: list[str], servo_command: str | None) -> None:
    lines = [
        f"Lock target: {state.target_name}",
        f"Status: {state.status}",
        f"Enrolled: {', '.join(enrolled_names) if enrolled_names else 'none'}",
        "Press r to reload database, q to quit",
    ]
    if servo_command:
        lines.insert(2, f"Motor: {servo_command}")
    if state.status == "SEARCHING":
        lines.insert(2, "Looking for target person...")
    elif state.status == "LOST":
        lines.insert(2, "Target temporarily lost...")

    y = 28
    for line in lines:
        cv2.putText(
            frame,
            line,
            (12, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        y += 24

    if state.action_log:
        y = frame.shape[0] - 12 - (len(state.action_log) * 20)
        for entry in state.action_log:
            cv2.putText(
                frame,
                entry,
                (12, y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (220, 220, 220),
                1,
                cv2.LINE_AA,
            )
            y += 20


def main() -> int:
    args = parse_args()
    mirror = not args.no_mirror
    target_name = sanitize_person_name(args.name)

    if not is_enrolled(target_name):
        print(f"'{target_name}' is not enrolled. Run: python src/enroll.py --name {target_name}", file=sys.stderr)
        return 1

    if args.camera_index < 0:
        print(format_camera_list(), flush=True)
        args.camera_index = find_best_camera_index(prefer_external=True)

    try:
        cap, camera_info = open_camera(args.camera_index, prefer_external=True)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    detector = MediaPipeFaceDetector(min_detection_confidence=args.min_confidence)
    embedder = ArcFaceEmbedder()
    gallery = load_gallery()
    session = FaceLockSession(target_name=target_name, match_threshold=args.match_threshold)
    session.set_gallery(gallery)
    enrolled_names = list_enrolled()

    servo = None
    if args.serial_port:
        try:
            servo = ServoSerialController(
                port=args.serial_port,
                baud_rate=args.baud_rate,
                invert_servo=args.invert_servo,
            )
            print(f"Servo connected on {args.serial_port} (USB serial)")
        except Exception as exc:
            print(f"Warning: could not open {args.serial_port}: {exc}", file=sys.stderr)
            print(
                "Close Arduino IDE Serial Monitor or any app using that port, then retry.\n"
                "Continuing with MQTT -> ESP8266 for servo control.",
                file=sys.stderr,
            )
            servo = ServoDryRunController(invert_servo=args.invert_servo)
    else:
        servo = ServoDryRunController(invert_servo=args.invert_servo)
        print(
            "Servo via MQTT -> ESP8266 (topic: vision/retinators/servo). "
            "Backend must be running; flash esp8266/face_servo/face_servo.ino first."
        )
        print("For Arduino UNO over USB instead, add: --serial-port COM5")

    session_logger = None
    if not args.no_log:
        session_logger = SessionLogger(speaker_id=target_name)
        print(f"Session logging enabled: {session_logger.csv_path}")

    mqtt_publisher = None
    if not args.no_mqtt:
        try:
            mqtt_publisher = VisionMqttPublisher(
                broker=args.mqtt_broker,
                port=args.mqtt_port,
                team_id=args.mqtt_team,
            )
            print(
                f"MQTT enabled for team '{args.mqtt_team}' "
                f"(servo: vision/{args.mqtt_team}/servo, dashboard: vision/{args.mqtt_team}/movement)"
            )
        except Exception as exc:
            print(f"MQTT disabled: {exc}", file=sys.stderr)

    try:
        warmup_capture(cap, frames=15)
        print("Camera warmup done. Press q in the Face Locking window to quit.", flush=True)

        failed_reads = 0
        while True:
            ok, frame = read_frame(cap)
            if not ok or frame is None:
                failed_reads += 1
                if failed_reads == 15:
                    print("Camera stream interrupted — attempting reconnect...", flush=True)
                    try:
                        cap.release()
                        cap, camera_info = reopen_camera(camera_info)
                        warmup_capture(cap, frames=10)
                        failed_reads = 0
                        continue
                    except RuntimeError:
                        pass
                if failed_reads >= 30:
                    print(
                        "Camera stopped delivering frames. Close other apps using the camera and retry.",
                        file=sys.stderr,
                    )
                    break
                continue
            failed_reads = 0

            if mirror:
                frame = cv2.flip(frame, 1)

            frame_height, frame_width = frame.shape[:2]
            detections = [face for face in detector.detect(frame) if face.confidence >= args.min_confidence]

            embeddings: list = []
            valid_detections = []
            for detection in detections:
                face_crop = crop_face(frame, detection.bbox)
                if face_crop.size == 0:
                    continue
                try:
                    embeddings.append(embedder.embed(face_crop))
                    valid_detections.append(detection)
                except ValueError:
                    continue

            tracked_faces, state = session.process_frame(
                detections=valid_detections,
                embeddings=embeddings,
                frame_bgr=frame,
                frame_width=frame_width,
                frame_height=frame_height,
            )

            servo_cmd = servo.update(state)

            snapshot_jpeg = None
            if state.locked_face is not None:
                locked_crop = crop_face(frame, state.locked_face.bbox)
                snapshot_jpeg = encode_jpeg(locked_crop)

            if session_logger is not None:
                session_logger.log_frame(state, servo_cmd, tracked_faces)

            if mqtt_publisher is not None:
                mqtt_publisher.publish_frame_state(
                    state=state,
                    tracked_faces=tracked_faces,
                    servo_command=servo_cmd,
                    enrolled_names=enrolled_names,
                    snapshot_jpeg=snapshot_jpeg,
                )

            draw_center_guide(frame)
            display_locked = state.locked_face if state.status == "LOCKED" else None
            draw_other_faces(frame, tracked_faces, locked_face=display_locked)
            if display_locked is not None:
                draw_locked_face(frame, display_locked, state)
            elif state.status == "SEARCHING":
                cv2.putText(
                    frame,
                    f"SEARCHING: {target_name}",
                    (12, frame.shape[0] - 20),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    SEARCHING_COLOR,
                    2,
                    cv2.LINE_AA,
                )

            draw_hud(frame, state, enrolled_names, servo_cmd.name)
            show_preview("Face Locking", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("r"):
                gallery = load_gallery()
                session.set_gallery(gallery)
                enrolled_names = list_enrolled()
    finally:
        if session_logger is not None:
            session_logger.close()
        if mqtt_publisher is not None:
            mqtt_publisher.close()
        if servo is not None:
            servo.close()
        detector.close()
        cap.release()
        destroy_preview_windows()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
