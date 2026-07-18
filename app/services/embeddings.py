from openai import AsyncOpenAI

from app.config import get_settings

settings = get_settings()

_client: AsyncOpenAI | None = None

BATCH_SIZE = 100


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        if not settings.openai_api_key:
            raise RuntimeError(
               
            )
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed many texts (document chunks), batched."""
    client = _get_client()
    vectors: list[list[float]] = []
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i : i + BATCH_SIZE]
        response = await client.embeddings.create(
            model=settings.embedding_model,
            input=batch,
        )
        # API returns items with an index
        for item in sorted(response.data, key=lambda d: d.index):
            vectors.append(item.embedding)
    return vectors


async def embed_query(text: str) -> list[float]:
    """Embed a single query string (used by /ask in Step 5).

    Same model as the documents — MUST stay that way, or the
    query vector and chunk vectors live in different spaces.
    """
    result = await embed_texts([text])
    return result[0]