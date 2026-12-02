"""Optional Sentence-BERT similarity. The service must work without this dependency."""

from __future__ import annotations

import logging
import threading
from typing import Any

from ..config import settings
from .text import normalize

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_model = None
_state = "unloaded"  # unloaded | ready | unavailable


def status() -> str:
    return _state


def enabled() -> bool:
    return settings.semantic_enabled and _state != "unavailable"


def _load_model():
    global _model, _state
    if not settings.semantic_enabled:
        _state = "unavailable"
        return None
    if _state == "ready":
        return _model
    with _lock:
        if _state == "ready":
            return _model
        try:
            from sentence_transformers import SentenceTransformer

            _model = SentenceTransformer(settings.semantic_model)
            _state = "ready"
            logger.info("Loaded semantic model %s", settings.semantic_model)
        except Exception as exc:  # pragma: no cover - depends on optional install
            _state = "unavailable"
            _model = None
            logger.warning("Semantic model unavailable, continuing with lexical features: %s", exc)
    return _model


def encode_texts(texts: list[str]) -> tuple[Any | None, str]:
    n = len(texts)
    indexes = [i for i, text in enumerate(texts) if len(normalize(text)) >= 8]
    if len(indexes) < 2:
        return None, _state

    model = _load_model()
    if model is None:
        return None, _state

    try:
        import numpy as np

        corpus = [normalize(texts[i]) for i in indexes]
        encoded = model.encode(corpus, normalize_embeddings=True, batch_size=16)
        embeddings = np.zeros((n, np.asarray(encoded).shape[1]), dtype=float)
        embeddings[indexes] = np.asarray(encoded)
        return embeddings, "sbert"
    except Exception as exc:  # pragma: no cover
        logger.warning("Semantic encoding failed, continuing without it: %s", exc)
        return None, "error"


def pairwise_similarity(texts: list[str]) -> tuple[list[list[float]] | None, str]:
    embeddings, state = encode_texts(texts)
    if embeddings is None:
        return None, state

    import numpy as np

    matrix = embeddings @ embeddings.T
    result = [[0.0] * len(texts) for _ in texts]
    for i in range(len(texts)):
        result[i][i] = 1.0
    for a in range(len(texts)):
        for b in range(len(texts)):
            result[a][b] = float(max(0.0, min(1.0, matrix[a][b])))
    return result, "sbert"
