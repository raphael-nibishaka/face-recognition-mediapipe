from __future__ import annotations

import sys
import time

import cv2

MIN_USABLE_WIDTH = 160
MIN_USABLE_HEIGHT = 120
TARGET_WIDTH = 1280
TARGET_HEIGHT = 720
PROBE_WARMUP_FRAMES = 8
OPEN_WARMUP_FRAMES = 15
MIN_FRAME_BRIGHTNESS = 10.0

MJPG_FOURCC = cv2.VideoWriter_fourcc(*"MJPG")

EXTERNAL_CAMERA_INDEX = 1
EXTERNAL_BACKEND = "DSHOW"

# FalkonEye USB camera: index 1 + DSHOW only (MSMF on index 1 can show the wrong feed).
_EXTERNAL_TRIES: tuple[tuple[int, str, bool, int, int], ...] = (
    (EXTERNAL_CAMERA_INDEX, EXTERNAL_BACKEND, False, 640, 480),
    (EXTERNAL_CAMERA_INDEX, EXTERNAL_BACKEND, False, 320, 240),
    (EXTERNAL_CAMERA_INDEX, EXTERNAL_BACKEND, True, TARGET_WIDTH, TARGET_HEIGHT),
)

_BUILTIN_TRIES: tuple[tuple[int, str, bool, int, int], ...] = (
    (0, "MSMF", False, 640, 480),
    (0, "DSHOW", False, 640, 480),
)

_FAST_TRIES = _EXTERNAL_TRIES + _BUILTIN_TRIES

_BACKEND_MAP = {
    "DSHOW": cv2.CAP_DSHOW,
    "MSMF": cv2.CAP_MSMF,
    "DEFAULT": cv2.CAP_ANY,
}

_PREVIEW_WINDOWS: set[str] = set()


def _backend_candidates() -> list[tuple[str, int]]:
    if sys.platform == "win32":
        return [("DSHOW", cv2.CAP_DSHOW), ("MSMF", cv2.CAP_MSMF)]
    return [("DEFAULT", cv2.CAP_ANY)]


def normalize_frame(frame):
    """Upscale small camera frames so detection and preview use a consistent size."""
    if frame is None or frame.size == 0:
        return frame
    height, width = frame.shape[:2]
    if width >= TARGET_WIDTH and height >= TARGET_HEIGHT:
        return frame

    scale = max(TARGET_WIDTH / width, TARGET_HEIGHT / height)
    interpolation = cv2.INTER_CUBIC if scale <= 2.5 else cv2.INTER_LANCZOS4
    return cv2.resize(frame, (TARGET_WIDTH, TARGET_HEIGHT), interpolation=interpolation)


def _configure_capture(cap: cv2.VideoCapture, width: int, height: int, use_mjpg: bool) -> None:
    if use_mjpg and sys.platform == "win32":
        cap.set(cv2.CAP_PROP_FOURCC, MJPG_FOURCC)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)


def _warmup_and_read(cap: cv2.VideoCapture, warmup_frames: int):
    for _ in range(warmup_frames):
        cap.read()
    return cap.read()


def _frame_score(frame, *, require_brightness: bool = True) -> float:
    if frame is None or frame.size == 0:
        return -1.0
    height, width = frame.shape[:2]
    if width < MIN_USABLE_WIDTH or height < MIN_USABLE_HEIGHT:
        return -1.0
    brightness = float(frame.mean())
    if require_brightness and brightness < MIN_FRAME_BRIGHTNESS:
        return -1.0
    return float(width * height) + max(brightness, 1.0)


def _try_capture(
    index: int,
    backend_name: str,
    width: int,
    height: int,
    *,
    use_mjpg: bool,
    warmup_frames: int,
    require_brightness: bool = True,
) -> tuple[cv2.VideoCapture, dict] | None:
    backend = _BACKEND_MAP[backend_name]
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        return None

    _configure_capture(cap, width, height, use_mjpg=use_mjpg)
    ok, frame = _warmup_and_read(cap, warmup_frames)
    if not ok or frame is None:
        cap.release()
        return None

    score = _frame_score(frame, require_brightness=require_brightness)
    if score < 0:
        cap.release()
        return None

    actual_height, actual_width = frame.shape[:2]
    camera = {
        "index": index,
        "backend": backend_name,
        "width": actual_width,
        "height": actual_height,
        "pixels": actual_width * actual_height,
        "brightness": float(frame.mean()),
        "score": score,
        "requested_width": width,
        "requested_height": height,
        "use_mjpg": use_mjpg,
    }
    return cap, camera


def _tries_for_index(index: int) -> tuple[tuple[str, bool, int, int], ...]:
    if index == EXTERNAL_CAMERA_INDEX:
        return tuple((backend, use_mjpg, width, height) for _, backend, use_mjpg, width, height in _EXTERNAL_TRIES)
    return tuple(
        (backend, use_mjpg, width, height)
        for cam_index, backend, use_mjpg, width, height in _BUILTIN_TRIES
        if cam_index == index
    )


def _fast_open(prefer_external: bool = True) -> tuple[cv2.VideoCapture, dict] | None:
    order = _EXTERNAL_TRIES if prefer_external else _BUILTIN_TRIES

    for index, backend_name, use_mjpg, width, height in order:
        attempt = _try_capture(
            index,
            backend_name,
            width,
            height,
            use_mjpg=use_mjpg,
            warmup_frames=OPEN_WARMUP_FRAMES,
            require_brightness=False,
        )
        if attempt is not None:
            return attempt
    return None


def _best_capture_for_index(index: int, warmup_frames: int) -> tuple[cv2.VideoCapture, dict] | None:
    best: tuple[cv2.VideoCapture, dict] | None = None

    for require_brightness in (True, False):
        for backend_name, use_mjpg, width, height in _tries_for_index(index):
            attempt = _try_capture(
                index,
                backend_name,
                width,
                height,
                use_mjpg=use_mjpg,
                warmup_frames=warmup_frames,
                require_brightness=require_brightness,
            )
            if attempt is None:
                continue
            cap, camera = attempt
            if best is None or camera["score"] > best[1]["score"]:
                if best is not None:
                    best[0].release()
                best = (cap, camera)
            else:
                cap.release()

        if best is not None:
            break

    return best


def probe_cameras(max_index: int = 2) -> list[dict]:
    results: list[dict] = []
    seen: set[tuple[int, str]] = set()

    for index in range(max_index):
        best = _best_capture_for_index(index, warmup_frames=5)
        if best is None:
            continue

        cap, camera = best
        key = (camera["index"], camera["backend"])
        if key in seen:
            cap.release()
            continue

        seen.add(key)
        cap.release()
        results.append(camera)

    if not results:
        opened = _fast_open(prefer_external=True)
        if opened is not None:
            cap, camera = opened
            cap.release()
            results.append(camera)

    results.sort(key=lambda item: (item["index"] > 0, item["score"]), reverse=True)
    return results


def find_best_camera(prefer_external: bool = True) -> dict:
    if prefer_external:
        opened = _fast_open(prefer_external=True)
        if opened is not None:
            _, camera = opened
            opened[0].release()
            return camera
        raise RuntimeError(
            f"External USB camera (index {EXTERNAL_CAMERA_INDEX}, {EXTERNAL_BACKEND}) not found. "
            "Connect the FalkonEye USB camera and retry."
        )

    candidates = probe_cameras()
    if not candidates:
        raise RuntimeError("No usable camera found.")
    return candidates[0]


def find_best_camera_index(prefer_external: bool = True) -> int:
    return EXTERNAL_CAMERA_INDEX if prefer_external else find_best_camera(prefer_external=False)["index"]


def resolve_camera(camera_index: int, prefer_external: bool = True) -> dict:
    if camera_index >= 0:
        best = _best_capture_for_index(camera_index, warmup_frames=PROBE_WARMUP_FRAMES)
        if best is not None:
            _, camera = best
            return camera
        return {
            "index": camera_index,
            "backend": "DSHOW" if sys.platform == "win32" else "DEFAULT",
            "width": TARGET_WIDTH,
            "height": TARGET_HEIGHT,
        }
    return find_best_camera(prefer_external=prefer_external)


# Resolution attempts on one open handle — never release/reopen between tries.
_EXTERNAL_OPEN_TRIES: tuple[tuple[int, int, bool], ...] = (
    (640, 480, True),
    (640, 480, False),
    (320, 240, True),
    (1280, 720, True),
)


def _read_stable_frame(cap: cv2.VideoCapture, attempts: int = 25) -> tuple[bool, object]:
    for _ in range(attempts):
        ok, frame = cap.read()
        if ok and frame is not None and frame.size > 0:
            return True, frame
        time.sleep(0.02)
    return False, None


def _open_single_capture(index: int, backend_name: str) -> tuple[cv2.VideoCapture, dict] | None:
    """Open once and negotiate resolution without release/reopen cycles."""
    backend = _BACKEND_MAP[backend_name]
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        cap.release()
        return None

    best_frame = None
    best_camera: dict | None = None

    tries = _EXTERNAL_OPEN_TRIES if index == EXTERNAL_CAMERA_INDEX else ((640, 480, False),)
    for width, height, use_mjpg in tries:
        _configure_capture(cap, width, height, use_mjpg=use_mjpg)
        for _ in range(12):
            cap.read()
        ok, frame = _read_stable_frame(cap, attempts=15)
        if not ok or frame is None:
            continue

        actual_height, actual_width = frame.shape[:2]
        pixels = actual_width * actual_height
        if best_camera is None or pixels > best_camera["pixels"]:
            best_frame = frame
            best_camera = {
                "index": index,
                "backend": backend_name,
                "width": actual_width,
                "height": actual_height,
                "pixels": pixels,
                "brightness": float(frame.mean()),
                "requested_width": width,
                "requested_height": height,
                "use_mjpg": use_mjpg,
            }
        if actual_width >= 640 and actual_height >= 480:
            break

    if best_camera is None or best_frame is None:
        cap.release()
        return None

    # Confirm the stream keeps delivering after negotiation.
    sustained = 0
    for _ in range(12):
        ok, frame = cap.read()
        if ok and frame is not None and frame.size > 0:
            sustained += 1
    if sustained < 4:
        cap.release()
        return None

    height, width = best_frame.shape[:2]
    best_camera["width"] = width
    best_camera["height"] = height
    best_camera["pixels"] = width * height
    return cap, best_camera


def open_camera(camera_index: int, prefer_external: bool = True) -> tuple[cv2.VideoCapture, dict]:
    if camera_index < 0:
        camera_index = EXTERNAL_CAMERA_INDEX

    if prefer_external and camera_index != EXTERNAL_CAMERA_INDEX:
        print(
            f"Warning: index {camera_index} is not the external USB camera. "
            f"Using index {EXTERNAL_CAMERA_INDEX} ({EXTERNAL_BACKEND}) instead.",
            flush=True,
        )
        camera_index = EXTERNAL_CAMERA_INDEX

    best: tuple[cv2.VideoCapture, dict] | None = None
    for attempt in range(3):
        best = _open_single_capture(camera_index, EXTERNAL_BACKEND)
        if best is not None:
            break
        time.sleep(0.5)

    if best is None:
        raise RuntimeError(
            f"Camera index {camera_index} opened but delivers no frames. "
            "Close other apps using the camera and retry."
        )

    cap, camera = best
    label = "external USB (FalkonEye)" if camera_index == EXTERNAL_CAMERA_INDEX else "built-in"
    upscale_note = ""
    if camera["width"] < TARGET_WIDTH or camera["height"] < TARGET_HEIGHT:
        upscale_note = f" (upscaled to {TARGET_WIDTH}x{TARGET_HEIGHT})"

    print(
        f"Camera index {camera_index} ({EXTERNAL_BACKEND}): "
        f"{camera['width']}x{camera['height']} -> preview {TARGET_WIDTH}x{TARGET_HEIGHT} [{label}]{upscale_note}",
        flush=True,
    )
    if camera["pixels"] < 640 * 480:
        print(
            "Tip: Camera reports low resolution. Close other camera apps, replug the USB camera, "
            "or set 640x480 in Windows Camera settings.",
            flush=True,
        )
    return cap, camera


def warmup_capture(cap: cv2.VideoCapture, frames: int = OPEN_WARMUP_FRAMES) -> None:
    """Discard initial frames so the camera delivers stable images."""
    for _ in range(frames):
        cap.grab()


def read_frame(cap: cv2.VideoCapture, retries: int = 3):
    """Read one frame and normalize to the shared working resolution."""
    for _ in range(retries):
        ok, frame = cap.read()
        if ok and frame is not None and frame.size > 0:
            return True, normalize_frame(frame)
        time.sleep(0.02)
    return False, None


def reopen_camera(camera_info: dict) -> tuple[cv2.VideoCapture, dict]:
    """Re-open the last known camera after a stream dropout."""
    index = int(camera_info.get("index", EXTERNAL_CAMERA_INDEX))
    backend = str(camera_info.get("backend", EXTERNAL_BACKEND))
    opened = _open_single_capture(index, backend)
    if opened is None:
        raise RuntimeError(f"Could not reopen camera index {index}.")
    return opened


def show_preview(window_name: str, frame) -> None:
    """Show a consistently sized preview window across all tools."""
    if window_name not in _PREVIEW_WINDOWS:
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window_name, TARGET_WIDTH, TARGET_HEIGHT)
        _PREVIEW_WINDOWS.add(window_name)

    display = normalize_frame(frame)
    cv2.imshow(window_name, display)


def destroy_preview_windows() -> None:
    cv2.destroyAllWindows()
    _PREVIEW_WINDOWS.clear()


def format_camera_list() -> str:
    lines = ["External USB camera (FalkonEye) — always index 1 + DSHOW:"]
    opened = _fast_open(prefer_external=True)
    if opened is not None:
        cap, camera = opened
        cap.release()
        lines.append(
            f"  Active: index {camera['index']} ({camera['backend']}) "
            f"{camera['width']}x{camera['height']} -> {TARGET_WIDTH}x{TARGET_HEIGHT}"
        )
    else:
        lines.append("  NOT DETECTED — plug in the FalkonEye USB camera")
    lines.append(f"Use: --camera-index {EXTERNAL_CAMERA_INDEX}  (default when omitted or -1)")
    return "\n".join(lines)
