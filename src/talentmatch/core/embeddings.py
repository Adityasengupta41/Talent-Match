"""Text to vectors, with a small model that runs on this machine."""

import threading
from collections.abc import Callable, Iterable, Sequence
from functools import lru_cache
from typing import Protocol

import numpy as np

from talentmatch.config import EMBEDDING_CACHE_DIR, EMBEDDING_DIMENSIONS, EMBEDDING_MODEL
from talentmatch.core.models import CandidateProfile, JobRubric

# Skill names repeat all the time, whole profiles do not. 10,000 vectors take about 15 MB.
MAX_CACHED_TEXT_LENGTH = 100
MAX_CACHED_VECTORS = 10_000


class EmbeddingModel(Protocol):
    def embed(self, documents: list[str]) -> Iterable[Sequence[float]]: ...


def load_embedding_model() -> EmbeddingModel:
    # Imported here because it pulls in onnxruntime, which other commands do not need.
    from fastembed import TextEmbedding

    return TextEmbedding(EMBEDDING_MODEL, cache_dir=str(EMBEDDING_CACHE_DIR))


class Embedder:
    """Loads the model on first use and remembers the vectors of short texts."""

    def __init__(self, load_model: Callable[[], EmbeddingModel] = load_embedding_model) -> None:
        self._load_model = load_model
        self._model: EmbeddingModel | None = None
        self._cache: dict[str, np.ndarray] = {}
        # Held while the model runs too: the live server has no memory for two runs at once.
        self._lock = threading.Lock()

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        """Return one row per text, each of length 1, so a dot product is a cosine similarity."""
        if not texts:
            return np.empty((0, EMBEDDING_DIMENSIONS), dtype=np.float32)
        with self._lock:
            known = {text: self._cache[text] for text in texts if text in self._cache}
            new = [text for text in dict.fromkeys(texts) if text not in known]
            if new:
                vectors = dict(zip(new, self._run_model(new), strict=True))
                known |= vectors
                self._remember(vectors)
        return np.stack([known[text] for text in texts])

    def _run_model(self, texts: list[str]) -> np.ndarray:
        if self._model is None:
            self._model = self._load_model()
        vectors = np.asarray(list(self._model.embed(texts)), dtype=np.float32)
        lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.maximum(lengths, 1e-12)

    def _remember(self, vectors: dict[str, np.ndarray]) -> None:
        short = {k: v for k, v in vectors.items() if len(k) <= MAX_CACHED_TEXT_LENGTH}
        if len(self._cache) + len(short) > MAX_CACHED_VECTORS:
            self._cache.clear()
        self._cache |= short


@lru_cache
def get_embedder() -> Embedder:
    """The process-wide embedder, so the model is loaded once and shared by every session."""
    return Embedder()


def profile_text(profile: CandidateProfile) -> str:
    skills = ", ".join(skill.name for skill in profile.skills)
    return _join(profile.summary, ", ".join(profile.titles), skills)


def rubric_text(rubric: JobRubric) -> str:
    return _join(rubric.title, ", ".join(rubric.must_have_skills + rubric.nice_to_have_skills))


def _join(*parts: str) -> str:
    return "\n".join(part for part in parts if part)
