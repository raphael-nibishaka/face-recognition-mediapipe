from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"
DB = ROOT / "data" / "db"

REQUIRED_MODELS = [
    "blaze_face_short_range.tflite",
    "embedder_arcface.onnx",
]

PYTHON_PACKAGES = [
    "mediapipe",
    "numpy",
    "onnxruntime",
    "cv2",
    "paho.mqtt.client",
    "serial",
    "pandas",
]


def check(name: str, ok: bool, detail: str = "") -> bool:
    mark = "OK" if ok else "FAIL"
    line = f"[{mark}] {name}"
    if detail:
        line += f" — {detail}"
    print(line)
    return ok


def main() -> int:
    print("Face Locking verification\n")
    all_ok = True

    for package in PYTHON_PACKAGES:
        try:
            importlib.import_module(package)
            all_ok &= check(f"Python: {package}", True)
        except ImportError as exc:
            all_ok &= check(f"Python: {package}", False, str(exc))

    backend_pkg = ROOT / "backend" / "node_modules"
    all_ok &= check("Node backend", backend_pkg.exists(), str(backend_pkg))

    logs_dir = ROOT / "data" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    all_ok &= check("Session log directory", logs_dir.exists(), str(logs_dir))

    for model in REQUIRED_MODELS:
        path = MODELS / model
        all_ok &= check(f"Model: {model}", path.exists())

    if DB.exists():
        enrolled = [p.name for p in DB.iterdir() if p.is_dir() and (p / "embeddings.npy").exists()]
        all_ok &= check("Enrolled faces", len(enrolled) > 0, ", ".join(enrolled) or "none")
    else:
        all_ok &= check("Enrolled faces", False, "data/db missing")

    try:
        sys.path.insert(0, str(ROOT / "src"))
        from detect import MediaPipeFaceDetector
        from embedder import ArcFaceEmbedder

        detector = MediaPipeFaceDetector()
        detector.close()
        ArcFaceEmbedder()
        all_ok &= check("Vision pipeline", True)
    except Exception as exc:
        all_ok &= check("Vision pipeline", False, str(exc))

    print()
    if all_ok:
        print("All checks passed.")
        return 0

    print("Some checks failed. Fix the items above before hardware testing.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
