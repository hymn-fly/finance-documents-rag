"""Number the retrieved chunks for the grade, calculation and answer prompts, and map citations back to them."""

import re

from index.schemas import ChunkPointPayload, RetrievedChunk

CITATION_PATTERN = re.compile(r"\[(\d+)\]")


def format_evidence_header(payload: ChunkPointPayload) -> str:
    """Issuer and effective date are in the header because answers must state the reference date."""
    header_parts = [
        payload.doc_id,
        " ".join(part for part in (payload.issuer, payload.product, payload.doc_type) if part),
        f"시행일 {payload.effective_from.isoformat()}" if payload.effective_from else "시행일 표시 없음",
        f"{payload.article} (p{payload.page_start})".strip(),
    ]

    return " | ".join(header_parts)


def format_retrieved_chunks_as_evidence_context(retrieved_chunks: list[RetrievedChunk]) -> str:
    return "\n\n".join(
        f"[{position}] {format_evidence_header(chunk.payload)}\n{chunk.payload.text}"
        for position, chunk in enumerate(retrieved_chunks, start=1)
    )


def get_cited_chunks_by_position(answer: str, retrieved_chunks: list[RetrievedChunk]) -> dict[int, RetrievedChunk]:
    """Chunks the answer cites as [n], keyed by n; numbers outside the evidence are ignored."""
    cited_positions = sorted({int(position) for position in CITATION_PATTERN.findall(answer)})

    return {
        position: retrieved_chunks[position - 1]
        for position in cited_positions
        if 1 <= position <= len(retrieved_chunks)
    }
