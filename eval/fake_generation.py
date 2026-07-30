"""Fake LLM generation for DRY-RUN evaluation -- simulates realistic
latency and produces answers with citations, WITHOUT calling a real
API. Only used when the harness is run without --live.
"""

import asyncio
import random

from app.services.retrieval import RetrievedChunk


BROKEN_CASES = {
    "q05": "wrong_citation",     
    "q13": "hallucination",      
    "q24": "missing_citation",   
}


def _pick_supporting_chunk(chunks: list[RetrievedChunk], keyword: str) -> int | None:
    """Return the 1-based index of the first chunk whose content
    actually contains `keyword` (case-insensitive), or None."""
    for i, c in enumerate(chunks, start=1):
        if keyword.lower() in c.content.lower():
            return i
    return None


async def fake_generate_answer(
    question: str, chunks: list[RetrievedChunk], question_id: str, expected_keywords: list[str],
) -> str:
    await asyncio.sleep(random.uniform(0.05, 0.15))

    if not chunks:
        return "I couldn't find any relevant content in your documents."

    defect = BROKEN_CASES.get(question_id)

    if defect == "hallucination":
        return f"The warranty period is 36 months for all products [1]."

    if defect == "wrong_citation":

        return f"Refunds are processed within 5 to 7 business days [{len(chunks) + 5}]."

    if defect == "missing_citation":
        
        return "No partial refunds are issued for unused subscription time."

  
    primary_keyword = expected_keywords[0] if expected_keywords else ""
    idx = _pick_supporting_chunk(chunks, primary_keyword) or 1
    kw_text = ", ".join(expected_keywords) if expected_keywords else chunks[0].content[:60]
    return f"Based on the document: {kw_text} [{idx}]."