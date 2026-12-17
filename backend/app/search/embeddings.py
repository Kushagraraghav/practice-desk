import hashlib
import math
import re

from app.config import get_settings
from app.models.rag import EMBEDDING_DIM

TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


def compute_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """
    Deterministic fixed-dimensional (384-d) signed feature-hash embedding.
    Uses word unigrams, word bigrams, and character trigrams with L2 normalization.
    Lightweight deterministic hashing with no local embedding model.
    """
    settings = get_settings()
    if dim != settings.EMBEDDING_DIM:
        raise ValueError(f"Embedding dimension mismatch: expected {settings.EMBEDDING_DIM}, got {dim}")

    vec = [0.0] * dim
    tokens = tokenize(text)
    if not tokens:
        # Return deterministic non-zero unit fallback vector for empty/whitespace edge case
        vec[0] = 1.0
        return vec

    features: list[tuple[str, float]] = []
    for t in tokens:
        features.append((f"w:{t}", 2.0))
        if len(t) >= 3:
            padded = f"^{t}$"
            for i in range(len(padded) - 2):
                features.append((f"c:{padded[i:i+3]}", 0.7))

    for i in range(len(tokens) - 1):
        features.append((f"b:{tokens[i]}_{tokens[i+1]}", 1.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "little")
        bucket = val % dim
        sign = 1.0 if ((val >> 9) & 1) else -1.0
        vec[bucket] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [round(v / norm, 6) for v in vec]
    else:
        vec[0] = 1.0

    assert len(vec) == dim, f"Vector length {len(vec)} != {dim}"
    return vec
