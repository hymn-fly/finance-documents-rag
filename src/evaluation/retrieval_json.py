"""Save what each evaluated question retrieved, extracted and answered as one JSON record per run and question."""

import json
from datetime import datetime
from pathlib import Path

from agent.schemas import AgentState, merge_notices
from evaluation.retrieval_evaluation import PROJECT_ROOT
from evaluation.schemas import GoldenQuestion, QuestionRetrievalResult, RetrievalEvaluationRecord
from retrieval.schemas import QueryFilters

RETRIEVAL_JSON_DIRECTORY = PROJECT_ROOT / "data" / "eval"


def build_default_retrieval_json_path(golden_path: Path, created_at: datetime) -> Path:
    return RETRIEVAL_JSON_DIRECTORY / f"retrieval_{golden_path.stem}_{created_at:%Y%m%d_%H%M%S}.json"


def build_retrieval_evaluation_record(
    question: GoldenQuestion,
    result: QuestionRetrievalResult,
    run_name: str,
    query_filters: QueryFilters | None,
    calculation_update: AgentState | None,
    answer_update: AgentState | None,
) -> RetrievalEvaluationRecord:
    """The updates are what the agent's nodes returned; None means that step was off."""
    # The calc node leaves out "calculation" when the question needs none; the tool is "" when no calculator fits.
    calculation_update = calculation_update or {}
    answer_update = answer_update or {}
    calculation = calculation_update.get("calculation")
    has_calculation_tool = calculation is not None and calculation.tool != ""

    return RetrievalEvaluationRecord(
        run=run_name,
        question_id=question.id,
        question=question.question,
        expected_answer=question.answer,
        generated_answer=answer_update.get("answer"),
        # The graph merges notices the same way; the answer node repeats one per cited chunk.
        answer_notices=merge_notices([], answer_update.get("notices", [])),
        evidence_grade=answer_update.get("grade"),
        gold_chunk_ids=question.gold_chunk_ids,
        retrieved_chunk_ids=[chunk.payload.chunk_id for chunk in result.retrieved_chunks],
        extracted_filters=query_filters.model_dump(exclude_none=True) if query_filters is not None else None,
        calculation_tool=calculation.tool if has_calculation_tool else None,
        filled_parameters=calculation.params if has_calculation_tool else None,
        missing_parameters=calculation.missing if has_calculation_tool else [],
        calculation_notices=calculation_update.get("notices", []),
        first_rank=result.first_rank,
        reciprocal_rank=result.reciprocal_rank,
        recall_at_5=result.recall_at_5,
    )


def save_retrieval_json(records: list[RetrievalEvaluationRecord], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    serialized_records = json.dumps([record.model_dump() for record in records], ensure_ascii=False, indent=2)
    output_path.write_text(serialized_records + "\n", encoding="utf-8")
