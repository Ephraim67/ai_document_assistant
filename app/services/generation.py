"""Generation — the RAG prompt template and LLM call, now with
optional conversation history for follow-up questions.

History is inserted as real prior turns in the messages list (not
folded into one giant string) -- this is what lets a follow-up like
"What about international?" resolve correctly: the model sees the
actual previous user question and its own previous answer as separate
turns, the same way a human conversation works, rather than a single
prompt that mashes everything together.

Retrieval itself still runs on the current question (see ask.py) --
history changes what the LLM sees when GENERATING the answer, not
what gets embedded for search. See ask.py's docstring for the
retrieval-side consideration this implies for pronoun-heavy follow-ups.
"""

from openai import AsyncOpenAI
from app.config import get_settings

settings = get_settings()
_client = None


def _get_client():
    global _client
    if _client is None:
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not set -- add it to your .env file")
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
- If sources conflict, mention the conflict and cite both.
- If this is a follow-up question, use the earlier turns in this \
conversation for context, but still ground every factual claim in the \
numbered sources for THIS turn -- sources are refreshed each turn and \
may differ from earlier ones."""


def build_context(chunks) -> str:
    parts = []
    for i, c in enumerate(chunks, start=1):
        location = f"{c.filename}" + (f", page {c.page}" if c.page else "")
        parts.append(f"[{i}] ({location})\n{c.content}")
    return "\n\n---\n\n".join(parts)


def build_user_message(question: str, chunks) -> str:
    return f"Sources:\n\n{build_context(chunks)}\n\nQuestion: {question}"


async def generate_answer(question: str, chunks, history: list[dict] | None = None) -> str:
    """`history` is a list of {"role": "user"|"assistant", "content": str}
    dicts for prior turns in the conversation, oldest first. Pass None
    (or []) for a fresh conversation with no prior context.
    """
    client = _get_client()
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": build_user_message(question, chunks)})

    response = await client.chat.completions.create(
        model=settings.llm_model, temperature=0.2, messages=messages,
    )
    return response.choices[0].message.content or ""