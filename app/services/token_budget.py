"""Token-budget management for the /ask prompt."""

from dataclasses import replace

from app.services.retrieval import RetrievedChunk


_FALLBACK_CHARS_PER_TOKEN = 3.5

# Small fixed overhead per chunk for the "[n] (filename, page X)\n"

PER_CHUNK_OVERHEAD_TOKENS = 12


def _fallback_count(text: str) -> int:
    return max(1, int(len(text) / _FALLBACK_CHARS_PER_TOKEN))


def count_tokens(text: str, model: str) -> int:
    """Count tokens for `text` as the given model would see them.
    Falls back to a conservative character-based estimate if tiktoken
    can't load an encoding (no cached vocab file and no network).
    """
    try:
        import tiktoken

        try:
            encoding = tiktoken.encoding_for_model(model)
        except KeyError:
           
            encoding = tiktoken.get_encoding("cl100k_base")
        return len(encoding.encode(text))
    except Exception:  # noqa: BLE001
       
        return _fallback_count(text)


def fit_to_budget(
    chunks: list[RetrievedChunk],
    max_tokens: int,
    model: str,
    count_fn=count_tokens,
) -> list[RetrievedChunk]:
    """Trim `chunks` (assumed sorted best-similarity-first) to fit
    within `max_tokens` total. Drops the weakest (last) chunks first.

    `count_fn` is injectable for testing -- pass a fast fake counter
    to test the trimming ALGORITHM without needing a real tokenizer.
    Production code should just use the default.
    """
    if not chunks:
        return []

    kept: list[RetrievedChunk] = []
    used = 0

    for chunk in chunks:
        cost = count_fn(chunk.content, model) + PER_CHUNK_OVERHEAD_TOKENS
        if used + cost <= max_tokens:
            kept.append(chunk)
            used += cost
            continue

        if not kept:
            
            remaining = max(0, max_tokens - PER_CHUNK_OVERHEAD_TOKENS)
            truncated_text = _truncate_to_tokens(chunk.content, remaining, model, count_fn)
            kept.append(replace(chunk, content=truncated_text))
        break  # anything after this is even less relevant; stop here

    return kept


def _truncate_to_tokens(text: str, max_tokens: int, model: str, count_fn) -> str:
    """Binary-search the longest character prefix of `text` that fits
    within max_tokens, per count_fn. Simple and correct; this only
    runs in the rare single-oversized-chunk edge case, so it doesn't
    need to be fast.
    """
    if max_tokens <= 0 or count_fn(text, model) <= max_tokens:
        return text if count_fn(text, model) <= max_tokens else ""

    lo, hi = 0, len(text)
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = text[:mid]
        if count_fn(candidate, model) <= max_tokens:
            best = candidate
            lo = mid + 1
        else:
            hi = mid - 1
    return best