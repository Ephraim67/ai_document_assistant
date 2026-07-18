"""Ask endpoint

    question -> embed -> pgvector search -> prompt -> LLM -> answer + sources
"""

from fastapi import APIRouter

from app.schemas import AskRequest, AskResponse, SourceRead
from app.security import DB, ActiveUser
from app.services.embeddings import embed_query
from app.services.generation import generate_answer
from app.services.retrieval import retrieve_chunks

router = APIRouter(prefix="/ask", tags=["ask"])

SNIPPET_LEN = 200


@router.post("", response_model=AskResponse)
async def ask(body: AskRequest, user: ActiveUser, db: DB):
   # embed the question into a vector (same model as the document chunks)
    query_vector = await embed_query(body.question)

    # Retrieve the top-k most similar document chunks from the database
    chunks = await retrieve_chunks(
        db,
        owner_id=user.id,
        query_vector=query_vector,
        top_k=body.top_k,
        document_id=body.document_id,
    )

    if not chunks:
        return AskResponse(
            answer=(
                "I couldn't find any relevant content in your documents. "
                "Upload documents first, or try rephrasing your question."
            ),
            sources=[],
        )

    # Generate an answer using the retrieved chunks and the question
    answer = await generate_answer(body.question, chunks)

    return AskResponse(
        answer=answer,
        sources=[
            SourceRead(
                number=i,
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                filename=c.filename,
                page=c.page,
                position=c.position,
                similarity=c.similarity,
                snippet=c.content[:SNIPPET_LEN],
            )
            for i, c in enumerate(chunks, start=1)
        ],
    )