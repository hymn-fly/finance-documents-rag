"""Rank golden chunks within retrieval results."""

from collections.abc import Sequence
from pathlib import Path

from evaluation.schemas import GoldenQuestion

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
GOLDEN_QUESTIONS_PATH = PROJECT_ROOT / "data" / "golden" / "student_q.jsonl"


def load_golden_questions_from_jsonl(input_path: Path = GOLDEN_QUESTIONS_PATH) -> list[GoldenQuestion]:
    with input_path.open(encoding="utf-8") as jsonl_file:
        return [GoldenQuestion.model_validate_json(line) for line in jsonl_file if line.strip()]


def rank_gold_chunks_in_retrieved_ids(
    gold_chunk_ids: Sequence[str], retrieved_chunk_ids: Sequence[str],
) -> dict[str, int | None]:
    rank_by_chunk_id = {chunk_id: rank for rank, chunk_id in enumerate(retrieved_chunk_ids, start=1)}

    return {gold_chunk_id: rank_by_chunk_id.get(gold_chunk_id) for gold_chunk_id in gold_chunk_ids}


def get_first_rank(ranks_by_gold_chunk_id: dict[str, int | None]) -> int | None:
    return min((rank for rank in ranks_by_gold_chunk_id.values() if rank is not None), default=None)


def calculate_recall_at_k(ranks_by_gold_chunk_id: dict[str, int | None], cutoff: int) -> float:
    if not ranks_by_gold_chunk_id:
        return 0.0

    found_count = sum(rank is not None and rank <= cutoff for rank in ranks_by_gold_chunk_id.values())
    return found_count / len(ranks_by_gold_chunk_id)
