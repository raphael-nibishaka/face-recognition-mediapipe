from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

INPUT_SIZE = 112
DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "embedder_arcface.onnx"


class ArcFaceEmbedder:
    """Generate 512-d face embeddings from aligned face crops."""

    def __init__(self, model_path: str | Path | None = None) -> None:
        resolved_path = Path(model_path or DEFAULT_MODEL_PATH).resolve()
        if not resolved_path.exists():
            raise FileNotFoundError(f"ArcFace model not found at '{resolved_path}'.")

        self._session = ort.InferenceSession(
            str(resolved_path),
            providers=["CPUExecutionProvider"],
        )
        self._input_name = self._session.get_inputs()[0].name
        self._output_name = self._session.get_outputs()[0].name

    def embed(self, face_bgr: np.ndarray) -> np.ndarray:
        if face_bgr is None or face_bgr.size == 0:
            raise ValueError("Face crop is empty.")

        resized = cv2.resize(face_bgr, (INPUT_SIZE, INPUT_SIZE), interpolation=cv2.INTER_LINEAR)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32)
        chw = np.transpose(rgb, (2, 0, 1))
        normalized = (chw - 127.5) / 127.5
        batch = np.expand_dims(normalized, axis=0)

        embedding = self._session.run([self._output_name], {self._input_name: batch})[0][0]
        norm = np.linalg.norm(embedding)
        if norm <= 0.0:
            raise ValueError("Embedding norm is zero.")
        return (embedding / norm).astype(np.float32)
