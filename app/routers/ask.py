"""Ask endpoint — the whole system, end to end, now conversation-aware:

    question (+ optional conversation_id)
        -> embed (contextualized if this is a follow-up)
        -> pgvector search
        -> prompt (with prior turns as real message history)
        -> LLM
        -> answer + sources
        -> persist both turns, return conversation_id

RETRIEVAL AND FOLLOW-UPS: a pronoun-heavy follow-up like "What about
international?" only makes sense next to "How long does shipping
take?" -- embedded alone, "What about international?" carries very
little retrievable signal. So when there IS a prior user turn, the
retrieval query text is the last user question + the new one
concatenated, not just the new one. The LLM still only ever SEES the
real, unmodified question (see build_user_message) -- this
concatenation is purely to make the embedding more likely to land near
the right chunks; it never changes what's shown to the user or the
model as "the question".
"""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.config import get_settings
from app.models import Conversation, Message, MessageRole
from app.schemas import AskRequest, AskResponse, SourceRead
from app.security import DB, ActiveUser
from app.services.embeddings import embed_query
from app.services.generation import generate_answer
from app.services.retrieval import retrieve_chunks
from app.services.token_budget import fit_to_budget

router = APIRouter(prefix="/ask", tags=["ask"])
SNIPPET_LEN = 200
settings = get_settings()

# How many prior messages to feed the LLM as history (5 turns = 10
# messages). Bounded so a very long conversation doesn't grow the
# prompt (and the bill) without limit.
MAX_HISTORY_MESSAGES = 10
TITLE_MAX_LEN = 60


async def _get_or_create_conversation(db, user, conversation_id: uuid.UUID | None) -> Conversation:
    if conversation_id is None:
        conv = Conversation(owner_id=user.id)
        db.add(conv)
        await db.flush()  # assigns conv.id without committing yet
        return conv

    conv = await db.get(Conversation, conversation_id)
    if conv is None or conv.owner_id != user.id:
        # Same 404-not-403 reasoning as documents.py: never confirm
        # another user's conversation id exists.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return conv


async def _recent_history(db, conversation_id: uuid.UUID) -> list[dict]:
    result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(MAX_HISTORY_MESSAGES)
    )
    messages = list(reversed(result.scalars().all()))  # back to chronological order
    return [{"role": m.role.value, "content": m.content} for m in messages]


@router.post("", response_model=AskResponse)
async def ask(body: AskRequest, user: ActiveUser, db: DB):
    conversation = await _get_or_create_conversation(db, user, body.conversation_id)
    history = await _recent_history(db, conversation.id)

    # Contextualize the retrieval query for a follow-up (see module
    # docstring) -- the LAST USER turn only, not the whole history,
    # keeps this cheap and avoids drifting the query with old topics.
    last_user_turn = next((h["content"] for h in reversed(history) if h["role"] == "user"), None)
    retrieval_query_text = f"{last_user_turn}\n{body.question}" if last_user_turn else body.question

    query_vector = await embed_query(retrieval_query_text)
    chunks = await retrieve_chunks(db, owner_id=user.id, query_vector=query_vector,
                                     top_k=body.top_k, document_id=body.document_id)

    if not chunks:
        answer = "I couldn't find any relevant content in your documents."
        sources: list[SourceRead] = []
    else:
        chunks = fit_to_budget(chunks, max_tokens=settings.max_context_tokens, model=settings.llm_model)
        answer = await generate_answer(body.question, chunks, history=history)
        sources = [
            SourceRead(number=i, chunk_id=c.chunk_id, document_id=c.document_id, filename=c.filename,
                       page=c.page, position=c.position, similarity=c.similarity, snippet=c.content[:SNIPPET_LEN])
            for i, c in enumerate(chunks, start=1)
        ]

    if conversation.title is None:
        conversation.title = body.question[:TITLE_MAX_LEN]
    conversation.updated_at = datetime.now(timezone.utc)  # explicit: onupdate alone won't fire from adding child rows

    db.add(Message(conversation_id=conversation.id, role=MessageRole.user, content=body.question))
    db.add(Message(
        conversation_id=conversation.id, role=MessageRole.assistant, content=answer,
        sources=[s.model_dump(mode="json") for s in sources],
    ))
    await db.commit()

    return AskResponse(answer=answer, sources=sources, conversation_id=conversation.id)