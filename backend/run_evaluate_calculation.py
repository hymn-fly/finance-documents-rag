"""Answer the calculation golden questions with the whole agent and score every expected value.

Unlike run_evaluate_retrieval.py, which calls single steps, this runs the graph a customer's question goes through,
so version filtering and retries count. Each question is asked --runs times because the model's extraction varies.
Records are appended to the output file one by one, so an interrupted evaluation keeps what it finished.
Questions are answered --workers at a time; use --workers 1 when the answer times matter.

Usage: uv run python backend/run_evaluate_calculation.py [--only QUESTION_ID ...] [--runs N] [--workers N]
    [--golden-path PATH] [--output PATH]
Output: data/eval/calculation_<golden file stem>_<YYYYMMDD_HHMMSS>.jsonl by default.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from statistics import mean

from agent.agent_graph import stream_customer_answer
from agent.schemas import AnswerProgress, CustomerAnswer
from evaluation.calculation_evaluation import (
    CALCULATION_GOLDEN_PATH,
    list_calculation_targets,
    load_calculation_golden_questions,
    score_calculation_targets,
)
from evaluation.retrieval_evaluation import PROJECT_ROOT
from evaluation.schemas import CalculationEvaluationRecord, CalculationGoldenQuestion
from retrieval.dense_search import get_local_qdrant_client

DEFAULT_RUN_COUNT = 3
DEFAULT_WORKER_COUNT = 6


def parse_evaluation_arguments() -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser()
    argument_parser.add_argument("--only", nargs="+", metavar="QUESTION_ID", help="evaluate only these questions")
    argument_parser.add_argument("--runs", type=int, default=DEFAULT_RUN_COUNT, help="times to ask each question")
    argument_parser.add_argument("--workers", type=int, default=DEFAULT_WORKER_COUNT, help="questions answered at once")
    argument_parser.add_argument("--golden-path", type=Path, default=CALCULATION_GOLDEN_PATH)
    argument_parser.add_argument("--output", type=Path, metavar="PATH", help="JSONL output path")

    return argument_parser.parse_args()


def build_default_output_path(golden_path: Path, created_at: datetime) -> Path:
    return PROJECT_ROOT / "data" / "eval" / f"calculation_{golden_path.stem}_{created_at:%Y%m%d_%H%M%S}.jsonl"


def select_questions_by_id(
    questions: list[CalculationGoldenQuestion], question_ids: list[str] | None,
) -> list[CalculationGoldenQuestion]:
    if question_ids is None:
        return questions

    unknown_ids = set(question_ids) - {question.id for question in questions}
    if unknown_ids:
        raise ValueError(f"Unknown question ids: {', '.join(sorted(unknown_ids))}")

    return [question for question in questions if question.id in question_ids]


def evaluate_calculation_question(question: CalculationGoldenQuestion, run: int) -> CalculationEvaluationRecord:
    # The final answer holds only the cited chunks, so take the evidence from the last search step.
    retrieved_chunks = []
    for answer_event in stream_customer_answer(question.question):
        if isinstance(answer_event, AnswerProgress):
            retrieved_chunks = answer_event.state_update.get("retrieved_chunks", retrieved_chunks)
        elif isinstance(answer_event, CustomerAnswer):
            customer_answer = answer_event

    return CalculationEvaluationRecord(
        run=run,
        question_id=question.id,
        question=question.question,
        answer=customer_answer.answer,
        abstained=customer_answer.abstained,
        grade=customer_answer.grade,
        trace=customer_answer.trace,
        notices=customer_answer.notices,
        query_filters=customer_answer.query_filters,
        retrieved_chunk_ids=[chunk.payload.chunk_id for chunk in retrieved_chunks],
        calculations=customer_answer.calculations,
        target_scores=score_calculation_targets(
            list_calculation_targets(question), customer_answer.calculations, customer_answer.answer,
        ),
        elapsed_ms=customer_answer.elapsed_ms,
    )


def append_evaluation_record(record: CalculationEvaluationRecord, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("a", encoding="utf-8") as output_file:
        output_file.write(record.model_dump_json() + "\n")


def report_evaluation_record(record: CalculationEvaluationRecord, output_path: Path) -> None:
    """Save one record and print each case with its value, so a person can see swapped cases."""
    append_evaluation_record(record, output_path)

    values = " / ".join(
        f"{calculation.case_label or calculation.tool_label} = {calculation.result.value}"
        for calculation in record.calculations
    )
    print(f"[RUN {record.run}] {record.question_id}: {values or '계산 없음'} ({record.elapsed_ms / 1000:.1f}초)", flush=True)


def format_hit_count(hits: list[bool | None]) -> str:
    return "수동 확인" if hits[0] is None else f"{sum(hits)}/{len(hits)}"


def print_calculation_summary(records: list[CalculationEvaluationRecord]) -> None:
    """Per question and expected value, in how many runs it was calculated and stated in the answer."""
    records_by_question_id: dict[str, list[CalculationEvaluationRecord]] = defaultdict(list)
    for record in records:
        records_by_question_id[record.question_id].append(record)

    print("\n[SUMMARY] 질문 | 정답 | 계산 결과 | 답변 본문")
    for question_id, question_records in records_by_question_id.items():
        mean_seconds = mean(record.elapsed_ms for record in question_records) / 1000
        print(f"{question_id} (평균 {mean_seconds:.1f}초)")

        for target_scores in zip(*(record.target_scores for record in question_records), strict=True):
            target = target_scores[0].target
            calculated = format_hit_count([score.in_calculations for score in target_scores])
            stated = format_hit_count([score.in_answer for score in target_scores])
            print(f"  {target.label}: {target.value} {target.unit} | {calculated} | {stated}")


def main() -> None:
    # Read the options and the questions.
    command_line_arguments = parse_evaluation_arguments()
    golden_path = command_line_arguments.golden_path
    questions = select_questions_by_id(load_calculation_golden_questions(golden_path), command_line_arguments.only)
    output_path = command_line_arguments.output or build_default_output_path(golden_path, datetime.now())

    # Answer the first question alone: it opens the index and loads the reranker, which must happen only once.
    first_task, *remaining_tasks = [
        (question, run) for run in range(1, command_line_arguments.runs + 1) for question in questions
    ]
    records = [evaluate_calculation_question(*first_task)]
    report_evaluation_record(records[0], output_path)

    # Answer the rest in parallel and save each record as it finishes.
    with ThreadPoolExecutor(max_workers=command_line_arguments.workers) as executor:
        futures = [executor.submit(evaluate_calculation_question, *task) for task in remaining_tasks]
        for future in as_completed(futures):
            records.append(future.result())
            report_evaluation_record(records[-1], output_path)

    records.sort(key=lambda record: (record.question_id, record.run))
    print_calculation_summary(records)
    print(f"JSONL 저장: {output_path}")

    # Release the local Qdrant lock before interpreter shutdown.
    get_local_qdrant_client().close()


if __name__ == "__main__":
    main()
