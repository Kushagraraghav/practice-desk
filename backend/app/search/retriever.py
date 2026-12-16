from dataclasses import dataclass
import math
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.documents import Document, DocumentStatus
from app.models.rag import SearchChunk
from app.search.embeddings import compute_embedding, tokenize

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
    "in", "is", "it", "of", "on", "or", "our", "that", "the", "to", "was", "were",
    "what", "when", "where", "which", "who", "whom", "whose", "why", "will", "with",
    "does", "do", "did", "can", "could", "should", "would", "this", "these", "those",
}


@dataclass
class RetrievedEvidence:
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int
    section: str | None
    chunk_type: str
    passage: str
    anchor: str
    bbox: list[float] | None
    score: float
    lexical_hits: int


def _cosine_distance_py(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 1.0
    return 1.0 - (dot / (na * nb))


def _meaningful_terms(query: str) -> list[str]:
    tokens = tokenize(query)
    terms = [t for t in tokens if t not in STOPWORDS and len(t) >= 2]
    return terms if terms else tokens


def _lexical_score(query: str, query_terms: list[str], content: str, doc_df: dict[str, int], total_docs: int) -> tuple[float, int]:
    low = content.lower()
    content_tokens = set(tokenize(content))
    hits = 0
    bm25_like = 0.0

    for term in set(query_terms):
        tf = low.count(term)
        if term in content_tokens or (len(term) >= 4 and term in low):
            hits += 1
            df = doc_df.get(term, 1)
            idf = math.log(1.0 + (total_docs + 1.0) / (df + 0.5))
            bm25_like += idf * min(tf, 4)

    # Boost exact multi-word subphrases (2-grams of meaningful terms)
    for i in range(len(query_terms) - 1):
        phrase = f"{query_terms[i]} {query_terms[i + 1]}"
        if phrase in low:
            bm25_like += 2.5

    # Boost explicit uppercase/alphanumeric identifiers like GSTINs or invoice codes if present in query
    for code in re.findall(r"\b[A-Z0-9-]{5,}\b", query):
        if code.lower() in low:
            bm25_like += 4.0
            hits += 1

    return bm25_like, hits


def retrieve_workspace_evidence(
    db: Session,
    *,
    firm_id: str,
    client_workspace_id: str,
    query: str,
    document_ids: list[str] | None = None,
    document_type: str | None = None,
    top_k: int = 8,
) -> list[RetrievedEvidence]:
    """
    READY-only, strictly tenant-scoped hybrid retrieval (pgvector cosine_distance + lexical BM25 RRF).
    """
    settings = get_settings()
    query_vec = compute_embedding(query, dim=settings.EMBEDDING_DIM)
    query_terms = _meaningful_terms(query)
    if not query_terms:
        return []

    base_filters = [
        SearchChunk.firm_id == firm_id,
        SearchChunk.client_workspace_id == client_workspace_id,
        Document.firm_id == firm_id,
        Document.client_workspace_id == client_workspace_id,
        Document.status == DocumentStatus.READY,
    ]
    if document_ids:
        base_filters.append(Document.id.in_(document_ids))

    is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"

    # 1. Vector retrieval (uses real pgvector .cosine_distance() on PostgreSQL)
    vec_candidates: list[tuple[SearchChunk, str, float]] = []
    if is_pg:
        dist_expr = SearchChunk.embedding.cosine_distance(query_vec)
        rows = db.execute(
            select(SearchChunk, Document.original_filename, dist_expr.label("dist"))
            .join(Document, Document.id == SearchChunk.document_id)
            .where(*base_filters)
            .order_by(dist_expr.asc())
            .limit(45)
        ).all()
        vec_candidates = [(chunk, fname, float(dist)) for chunk, fname, dist in rows]

    # 2. Fetch workspace READY chunks for lexical scoring (and vector fallback on SQLite unit tests)
    all_rows = db.execute(
        select(SearchChunk, Document.original_filename)
        .join(Document, Document.id == SearchChunk.document_id)
        .where(*base_filters)
    ).all()

    if not all_rows:
        return []

    if not is_pg:
        scored_py = [
            (chunk, fname, _cosine_distance_py(list(chunk.embedding), query_vec))
            for chunk, fname in all_rows
        ]
        scored_py.sort(key=lambda item: item[2])
        vec_candidates = scored_py[:45]

    # Compute document frequency across READY chunks in workspace for IDF weighting
    total_chunks = len(all_rows)
    doc_df: dict[str, int] = {}
    unique_terms = set(query_terms)
    for chunk, _ in all_rows:
        low = chunk.content.lower()
        for t in unique_terms:
            if t in low:
                doc_df[t] = doc_df.get(t, 0) + 1

    # Lexical ranking across READY chunks
    lex_scored: list[tuple[SearchChunk, str, float, int]] = []
    for chunk, fname in all_rows:
        lscore, hits = _lexical_score(query, query_terms, chunk.content, doc_df, total_chunks)
        if hits > 0:
            lex_scored.append((chunk, fname, lscore, hits))
    lex_scored.sort(key=lambda item: (-item[2], -item[3]))

    # Reciprocal Rank Fusion (RRF) combining vector rank + lexical rank
    rrf_k = 20.0
    combined: dict[str, dict] = {}

    for rank, (chunk, fname, dist) in enumerate(vec_candidates):
        entry = combined.setdefault(
            chunk.id,
            {
                "chunk": chunk,
                "fname": fname,
                "rrf": 0.0,
                "vec_sim": max(0.0, 1.0 - dist),
                "lex_score": 0.0,
                "hits": 0,
            },
        )
        entry["rrf"] += 1.0 / (rrf_k + rank + 1)

    for rank, (chunk, fname, lscore, hits) in enumerate(lex_scored[:45]):
        entry = combined.setdefault(
            chunk.id,
            {
                "chunk": chunk,
                "fname": fname,
                "rrf": 0.0,
                "vec_sim": 0.0,
                "lex_score": lscore,
                "hits": hits,
            },
        )
        # Weight lexical slightly higher so exact IDs, GSTINs, and buried clause terms surface reliably
        entry["rrf"] += 1.5 / (rrf_k + rank + 1)
        entry["lex_score"] = lscore
        entry["hits"] = hits

    # Require sufficient distinct query-term hits so a single repeated word (e.g. "number")
    # on a multi-term unrelated query never fabricates evidence.
    min_required_hits = 1 if len(unique_terms) <= 2 else max(2, math.ceil(len(unique_terms) * 0.34))
    has_strong_match = any(item["hits"] >= min_required_hits for item in combined.values())
    if not has_strong_match:
        return []

    filtered = [
        item
        for item in combined.values()
        if item["hits"] >= min(2, min_required_hits)
    ]
    if not filtered:
        return []

    filtered.sort(key=lambda item: (-item["hits"], -item["rrf"], -item["vec_sim"]))

    # Diversity pass: ensure distinct matching documents are represented before filling remaining slots
    selected: list[dict] = []
    seen_ids: set[str] = set()
    per_doc_counts: dict[str, int] = {}
    for max_per_doc in (2, 4, top_k):
        for item in filtered:
            cid = item["chunk"].id
            did = item["chunk"].document_id
            if cid in seen_ids:
                continue
            if per_doc_counts.get(did, 0) < max_per_doc:
                selected.append(item)
                seen_ids.add(cid)
                per_doc_counts[did] = per_doc_counts.get(did, 0) + 1
                if len(selected) >= top_k:
                    break
        if len(selected) >= top_k:
            break

    results: list[RetrievedEvidence] = []
    for item in selected[:top_k]:
        chunk: SearchChunk = item["chunk"]
        prov = chunk.provenance_json or {}
        results.append(
            RetrievedEvidence(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_name=item["fname"],
                page_number=chunk.page_start,
                section=chunk.section_title,
                chunk_type=chunk.chunk_type,
                passage=chunk.content,
                anchor=chunk.anchor,
                bbox=prov.get("bbox"),
                score=round(item["rrf"] + item["vec_sim"] * 0.1, 4),
                lexical_hits=item["hits"],
            )
        )
    return results
