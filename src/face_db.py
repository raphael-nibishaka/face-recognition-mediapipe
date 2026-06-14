from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

DB_ROOT = Path(__file__).resolve().parents[1] / "data" / "db"
EMBEDDINGS_FILE = "embeddings.npy"
META_FILE = "meta.json"
SAMPLES_DIR = "samples"


@dataclass(frozen=True)
class EnrollmentRecord:
    name: str
    sample_count: int
    enrolled_at: str
    person_dir: Path


def sanitize_person_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip())
    cleaned = cleaned.strip("_")
    if not cleaned:
        raise ValueError("Person name must contain letters, numbers, '_' or '-'.")
    return cleaned


def person_dir(name: str) -> Path:
    return DB_ROOT / sanitize_person_name(name)


def is_enrolled(name: str) -> bool:
    directory = person_dir(name)
    embeddings_path = directory / EMBEDDINGS_FILE
    return embeddings_path.exists() and embeddings_path.stat().st_size > 0


def list_enrolled() -> list[str]:
    if not DB_ROOT.exists():
        return []
    names: list[str] = []
    for entry in sorted(DB_ROOT.iterdir()):
        if entry.is_dir() and (entry / EMBEDDINGS_FILE).exists():
            names.append(entry.name)
    return names


def load_embeddings(name: str) -> np.ndarray:
    path = person_dir(name) / EMBEDDINGS_FILE
    if not path.exists():
        raise FileNotFoundError(f"No enrollment found for '{name}'.")
    embeddings = np.load(path)
    if embeddings.ndim != 2 or embeddings.shape[0] == 0:
        raise ValueError(f"Invalid embeddings file for '{name}'.")
    return embeddings.astype(np.float32)


def save_enrollment(
    name: str,
    embeddings: np.ndarray,
    sample_images: list[np.ndarray] | None = None,
) -> EnrollmentRecord:
    if embeddings.ndim != 2 or embeddings.shape[0] == 0:
        raise ValueError("At least one embedding is required.")

    directory = person_dir(name)
    samples_path = directory / SAMPLES_DIR
    directory.mkdir(parents=True, exist_ok=True)
    samples_path.mkdir(parents=True, exist_ok=True)

    np.save(directory / EMBEDDINGS_FILE, embeddings.astype(np.float32))

    if sample_images:
        for index, image in enumerate(sample_images, start=1):
            image_path = samples_path / f"sample_{index:03d}.jpg"
            cv2.imwrite(str(image_path), image)

    enrolled_at = datetime.now(timezone.utc).isoformat()
    meta = {
        "name": sanitize_person_name(name),
        "sample_count": int(embeddings.shape[0]),
        "embedding_dim": int(embeddings.shape[1]),
        "enrolled_at": enrolled_at,
    }
    with open(directory / META_FILE, "w", encoding="utf-8") as handle:
        json.dump(meta, handle, indent=2)

    return EnrollmentRecord(
        name=meta["name"],
        sample_count=meta["sample_count"],
        enrolled_at=enrolled_at,
        person_dir=directory,
    )


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))


def match_embedding(embedding: np.ndarray, gallery: np.ndarray) -> float:
    """Return best cosine similarity against a gallery of embeddings."""
    scores = gallery @ embedding
    return float(np.max(scores))


def verify_identity(name: str, embedding: np.ndarray, threshold: float = 0.45) -> tuple[bool, float]:
    gallery = load_embeddings(name)
    score = match_embedding(embedding, gallery)
    return score >= threshold, score


@dataclass(frozen=True)
class IdentityMatch:
    name: str | None
    score: float

    @property
    def is_known(self) -> bool:
        return self.name is not None


def load_gallery() -> dict[str, np.ndarray]:
    gallery: dict[str, np.ndarray] = {}
    for name in list_enrolled():
        gallery[name] = load_embeddings(name)
    return gallery


def identify_face(
    embedding: np.ndarray,
    gallery: dict[str, np.ndarray],
    threshold: float = 0.45,
) -> IdentityMatch:
    if not gallery:
        return IdentityMatch(name=None, score=0.0)

    best_name: str | None = None
    best_score = -1.0

    for name, embeddings in gallery.items():
        score = match_embedding(embedding, embeddings)
        if score > best_score:
            best_score = score
            best_name = name

    if best_name is not None and best_score >= threshold:
        return IdentityMatch(name=best_name, score=best_score)
    return IdentityMatch(name=None, score=max(best_score, 0.0))
