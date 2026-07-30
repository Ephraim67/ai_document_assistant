"""RAG evaluation harness — retrieval recall, groundedness, citation
correctness, latency, and cost, run against a small ground-truthed
question set.

USAGE:

    python eval/eval_harness.py                # dry run (default)
    python eval/eval_harness.py --live          # real embeddings + LLM

"""


import argparse
import asyncio
import json
import re
import statistics
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.db import SessionLocal
from app.models import Document, DocumentStatus, User
from app.services.ingestion import ingest_document
from app.services.retrieval import retrieve_chunks
from app.services.token_budget import count_tokens, fit_to_budget

from eval.corpus import CORPUS
from eval.fake_embeddings import deterministic_embed_query, deterministic_embed_texts
from eval.fake_generation import fake_generate_answer
from eval.pricing import cost_usd

CITATION_RE = re.compile(r"\[(\d+)\]")


def normalize(text: str) -> str:
    """Collapse whitespace/case AND tolerate common, MEANING-PRESERVING
    reformattings an LLM naturally applies when stating a fact in
    prose instead of copying a document's exact wording:
      - thousand-separator commas in numbers ("32,000" == "32000")
      - underscores vs spaces ("out_of_stock" == "out of stock")
      - hyphens vs spaces ("12-month" == "12 month", which is a
        substring of "12 months" -- catches the noun/adjective
        rewording GPT naturally makes)
    This does NOT make matching fuzzy in a way that could mask a
    genuinely wrong fact -- it only normalizes formatting, the actual
    digits/words being compared are unchanged.
    """
    text = re.sub(r"(?<=\d),(?=\d)", "", text)  # 32,000 -> 32000
    text = text.replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


@dataclass
class QuestionResult:
    id: str
    category: str
    question: str
    unanswerable: bool
    retrieval_recall: bool | None  # None = not applicable (unanswerable)
    correctly_declined: bool | None  # None = not applicable (answerable)
    groundedness_pass: bool
    citation_valid: bool
    citation_supports_answer: bool
    embed_latency_s: float
    retrieval_latency_s: float
    generation_latency_s: float
    total_latency_s: float
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    answer: str
    num_sources: int
    failure_notes: list[str] = field(default_factory=list)


async def ingest_corpus(db, owner_id) -> None:
    for filename, text in CORPUS.items():
        doc = Document(
            owner_id=owner_id, filename=filename,
            mime_type="text/plain" if filename.endswith((".txt",)) else "text/csv",
            size_bytes=len(text), storage_key=f"eval/{filename}", status=DocumentStatus.processing,
        )
        db.add(doc)
        await db.flush()
        await ingest_document(doc.id, text.encode(), filename, db)


def check_groundedness(expected_keywords: list[str], answer: str, sources_content: str) -> bool:
    """Every expected fact must appear BOTH in the final answer AND in
    the content of the sources actually returned -- an answer that
    states the right fact without it coming from retrieved evidence
    (or omits a fact that was retrieved) fails this."""
    if not expected_keywords:
        return True
    ans, src = normalize(answer), normalize(sources_content)
    return all(normalize(kw) in ans and normalize(kw) in src for kw in expected_keywords)


def check_citations(answer: str, num_sources: int, expected_keywords: list[str], sources: list) -> tuple[bool, bool]:
    """Returns (citation_valid, citation_supports_answer).
    citation_valid: every [n] marker in the answer is in-range and at
        least one marker exists if sources were provided at all.
    citation_supports_answer: for each expected fact, at least one of
        the SPECIFICALLY CITED sources (not just any retrieved source)
        actually contains that fact.
    """
    if num_sources == 0:
        return True, True  # nothing to cite

    cited = [int(n) for n in CITATION_RE.findall(answer)]
    citation_valid = len(cited) > 0 and all(1 <= n <= num_sources for n in cited)

    if not expected_keywords or not cited:
        return citation_valid, citation_valid

    cited_content = normalize(" ".join(sources[n - 1].content for n in cited if 1 <= n <= num_sources))
    supports = all(normalize(kw) in cited_content for kw in expected_keywords)
    return citation_valid, supports


async def run_question(db, owner_id, q: dict, live: bool, embed_model: str, llm_model: str) -> QuestionResult:
    t_start = time.perf_counter()

    if live:
        from app.services.embeddings import embed_query
        t0 = time.perf_counter()
        query_vector = await embed_query(q["question"])
        embed_latency = time.perf_counter() - t0
    else:
        t0 = time.perf_counter()
        query_vector = await deterministic_embed_query(q["question"])
        embed_latency = time.perf_counter() - t0

    t0 = time.perf_counter()
    chunks = await retrieve_chunks(db, owner_id=owner_id, query_vector=query_vector, top_k=5,
                                     embedding_model=embed_model)
    retrieval_latency = time.perf_counter() - t0

    settings = get_settings()
    chunks = fit_to_budget(chunks, max_tokens=settings.max_context_tokens, model=llm_model)

    prompt_tokens = completion_tokens = 0
    cost = 0.0
    generation_latency = 0.0
    answer = ""

    if q.get("unanswerable"):
        # Correct behavior: retrieval should find nothing (or the
        # threshold should exclude weak matches); if chunks DID come
        # back, that's a retrieval-precision problem worth flagging,
        # but we still let generation run so the LLM has a chance to
        # decline anyway.
        pass

    if chunks:
        from app.services.generation import SYSTEM_PROMPT, build_user_message
        prompt_text = SYSTEM_PROMPT + "\n" + build_user_message(q["question"], chunks)
        prompt_tokens = count_tokens(prompt_text, llm_model)

        t0 = time.perf_counter()
        if live:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=settings.openai_api_key)
            response = await client.chat.completions.create(
                model=llm_model, temperature=0.2,
                messages=[{"role": "system", "content": SYSTEM_PROMPT},
                          {"role": "user", "content": build_user_message(q["question"], chunks)}],
            )
            answer = response.choices[0].message.content or ""
            prompt_tokens = response.usage.prompt_tokens
            completion_tokens = response.usage.completion_tokens
        else:
            answer = await fake_generate_answer(
                q["question"], chunks, q["id"], q.get("expected_keywords", []),
            )
            completion_tokens = count_tokens(answer, llm_model)
        generation_latency = time.perf_counter() - t0
        cost = cost_usd(llm_model, prompt_tokens, completion_tokens)
    else:
        answer = "I couldn't find any relevant content in your documents."

    total_latency = time.perf_counter() - t_start

    notes: list[str] = []
    retrieval_recall = correctly_declined = None
    groundedness_pass = citation_valid = citation_supports = True

    if q.get("unanswerable"):
        decline_markers = ["couldn't find", "don't", "not", "no information", "cannot", "no relevant"]
        correctly_declined = any(m in answer.lower() for m in decline_markers) or not chunks
        if not correctly_declined:
            notes.append("Expected a decline but got what looks like an attempted answer")
    else:
        retrieval_recall = any(c.filename == q["expected_source_filename"] for c in chunks)
        if not retrieval_recall:
            notes.append(f"Expected source {q['expected_source_filename']!r} not in top-{len(chunks)} retrieved")

        sources_content = " ".join(c.content for c in chunks)
        groundedness_pass = check_groundedness(q.get("expected_keywords", []), answer, sources_content)
        if not groundedness_pass:
            notes.append("Answer or cited content missing an expected fact")

        citation_valid, citation_supports = check_citations(
            answer, len(chunks), q.get("expected_keywords", []), chunks,
        )
        if not citation_valid:
            notes.append("Citation marker out of range or missing entirely")
        if not citation_supports:
            notes.append("Cited source does not actually contain the claimed fact")

    return QuestionResult(
        id=q["id"], category=q["category"], question=q["question"], unanswerable=bool(q.get("unanswerable")),
        retrieval_recall=retrieval_recall, correctly_declined=correctly_declined,
        groundedness_pass=groundedness_pass, citation_valid=citation_valid,
        citation_supports_answer=citation_supports,
        embed_latency_s=embed_latency, retrieval_latency_s=retrieval_latency,
        generation_latency_s=generation_latency, total_latency_s=total_latency,
        prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, cost_usd=cost,
        answer=answer, num_sources=len(chunks), failure_notes=notes,
    )


def _pctl(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, int(len(s) * p))
    return s[idx]


def print_report(results: list[QuestionResult], live: bool) -> None:
    answerable = [r for r in results if not r.unanswerable]
    unanswerable = [r for r in results if r.unanswerable]

    recall_hits = sum(1 for r in answerable if r.retrieval_recall)
    decline_hits = sum(1 for r in unanswerable if r.correctly_declined)
    grounded_hits = sum(1 for r in answerable if r.groundedness_pass)
    citation_valid_hits = sum(1 for r in answerable if r.citation_valid)
    citation_support_hits = sum(1 for r in answerable if r.citation_supports_answer)

    total_lat = [r.total_latency_s for r in results]
    total_cost = sum(r.cost_usd for r in results)

    print(f"\n{'=' * 60}")
    print(f"  RAG EVALUATION REPORT  ({'LIVE' if live else 'DRY RUN'})")
    print(f"{'=' * 60}")
    print(f"  Questions: {len(results)}  ({len(answerable)} answerable, {len(unanswerable)} unanswerable)\n")

    print(f"  Retrieval recall@5:        {recall_hits}/{len(answerable)}  ({100*recall_hits/max(1,len(answerable)):.1f}%)")
    print(f"  Correct-decline rate:      {decline_hits}/{len(unanswerable)}  ({100*decline_hits/max(1,len(unanswerable)):.1f}%)")
    print(f"  Groundedness pass rate:    {grounded_hits}/{len(answerable)}  ({100*grounded_hits/max(1,len(answerable)):.1f}%)")
    print(f"  Citation validity:         {citation_valid_hits}/{len(answerable)}  ({100*citation_valid_hits/max(1,len(answerable)):.1f}%)")
    print(f"  Citation correctness:      {citation_support_hits}/{len(answerable)}  ({100*citation_support_hits/max(1,len(answerable)):.1f}%)")

    print(f"\n  Latency (total, seconds):")
    print(f"    mean={statistics.mean(total_lat):.3f}  p50={_pctl(total_lat,0.5):.3f}  p95={_pctl(total_lat,0.95):.3f}  max={max(total_lat):.3f}")

    print(f"\n  Cost:")
    print(f"    total=${total_cost:.6f}   avg/question=${total_cost/len(results):.6f}")

    failures = [r for r in results if r.failure_notes]
    if failures:
        print(f"\n  Failing questions ({len(failures)}):")
        for r in failures:
            print(f"    [{r.id}] {r.category}: {'; '.join(r.failure_notes)}")

    print(f"\n{'=' * 60}\n")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Use real embeddings + LLM (costs money, needs OPENAI_API_KEY)")
    parser.add_argument("--out", default="eval/results.json", help="Path to write per-question results JSON")
    parser.add_argument(
        "--dry-threshold", type=float, default=None,
        help=(
            "DRY-RUN ONLY: override similarity_threshold for the toy "
            "bag-of-words embedding, which scores on a much lower scale "
            "than real embeddings (a genuine match often lands ~0.25, "
            "below the real default of 0.3). Ignored entirely in --live "
            "mode -- never use this to tune the real production threshold."
        ),
    )
    args = parser.parse_args()

    settings = get_settings()
    if args.dry_threshold is not None and not args.live:
        settings.similarity_threshold = args.dry_threshold
        print(f"[dry-run] similarity_threshold overridden to {args.dry_threshold} "
              f"(toy embedding only -- this does NOT apply to --live mode)\n")
    questions = json.load(open(Path(__file__).parent / "eval_questions.json"))["questions"]

    async with SessionLocal() as db:
        user = User(email=f"eval-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x")
        db.add(user)
        await db.flush()
        owner_id = user.id

        if args.live:
            await ingest_corpus(db, owner_id)
        else:
            with patch("app.services.ingestion.embed_texts", side_effect=deterministic_embed_texts):
                await ingest_corpus(db, owner_id)

    results = []
    async with SessionLocal() as db:
        for q in questions:
            r = await run_question(db, owner_id, q, args.live, settings.embedding_model, settings.llm_model)
            results.append(r)
            mark = "OK" if not r.failure_notes else "FAIL"
            print(f"  [{mark}] {r.id} ({r.category}): {r.total_latency_s:.3f}s  ${r.cost_usd:.6f}")

    print_report(results, args.live)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps([r.__dict__ for r in results], indent=2, default=str))
    print(f"Per-question results written to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())