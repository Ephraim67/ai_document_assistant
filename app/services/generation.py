"""
Generation

Builds the RAG prompt and calls the LLM.

"""

from openai import AsyncOpenAI

from app.config import get_settings
from app.services.retrieval import RetrievedChunk

settings = get_settings()

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not set — add it to your .env file")
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


SYSTEM_PROMPT = """\
You are a document assistant. Answer the user's question using ONLY the \
numbered sources provided below.

Rules:
- Base every claim on the sources. Cite them inline with markers like [1] or [2].
- If the sources do not contain the answer, say so plainly. Never invent \
information that is not in the sources.
- Be concise and direct.
- If sources conflict, mention the conflict and cite both."""


def build_context(chunks: list[RetrievedChunk]) -> str:
    """Number the retrieved chunks so the LLM can cite them."""
    parts = []
    for i, c in enumerate(chunks, start=1):
        location = f"{c.filename}" + (f", page {c.page}" if c.page else "")
        parts.append(f"[{i}] ({location})\n{c.content}")
    return "\n\n---\n\n".join(parts)


def build_user_message(question: str, chunks: list[RetrievedChunk]) -> str:
    return f"Sources:\n\n{build_context(chunks)}\n\nQuestion: {question}"


async def generate_answer(question: str, chunks: list[RetrievedChunk]) -> str:
    client = _get_client()
    response = await client.chat.completions.create(
        model=settings.llm_model,
        temperature=0.2,  # factual Q&A wants low creativity
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_message(question, chunks)},
        ],
    )
    return response.choices[0].message.content or ""