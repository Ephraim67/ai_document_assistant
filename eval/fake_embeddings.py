"""A deterministic, offline, dependency-free 'embedding' for DRY-RUN
evaluation only -- lets the eval harness produce genuinely meaningful
retrieval-recall numbers without calling a real embedding API.

"""

import hashlib
import math
import re

DIM = 1536
_WORD_RE = re.compile(r"[a-z0-9]+")


def _hash_bucket(word: str) -> int:
    return int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM


def deterministic_embed(text: str) -> list[float]:
    words = _WORD_RE.findall(text.lower())
    vec = [0.0] * DIM
    for w in words:
        vec[_hash_bucket(w)] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


async def deterministic_embed_texts(texts: list[str]) -> list[list[float]]:
    return [deterministic_embed(t) for t in texts]


async def deterministic_embed_query(text: str) -> list[float]:
    return deterministic_embed(text)