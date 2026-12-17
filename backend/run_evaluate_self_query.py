"""Extract search filters for golden questions and check them against expected filters and gold chunks.

The key number is gold chunk survival: the share of gold chunks whose payload still passes the
extracted filters. A filter that drops a gold chunk makes retrieval worse, whatever else it gets right.

Usage: uv run python backend/run_evaluate_self_query.py [--golden-paths PATH ...] [--collection NAME]
"""
import argparse
from pathlib import Path

from agent.schemas import FilterValueVocabulary
from agent.self_query import extract_query_filters_from_question, load_filter_value_vocabulary
from evaluation.retrieval_evaluation import PROJECT_ROOT, load_golden_questions_from_jsonl
from evaluation.schemas import GoldenQuestion, SelfQueryEvaluationResult
from index.qdrant_store import DEFAULT_COLLECTION_NAME, load_all_chunk_payloads
from index.schemas import ChunkPointPayload
from retrieval.dense_search import get_local_qdrant_client
from retrieval.query_filters import chunk_payload_matches_query_filters
from retrieval.schemas import QueryFilters

DEFAULT_GOLDEN_PATHS = [
    PROJECT_ROOT / "data" / "golden" / "seed_golden.jsonl",
    PROJECT_ROOT / "data" / "golden" / "student_q.jsonl",
]
SEPARATOR_LINE = "-" * 60


def parse_self_query_evaluation_arguments() -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser()
    argument_parser.add_argument("--golden-paths", type=Path, nargs="+", default=DEFAULT_GOLDEN_PATHS)
    argument_parser.add_argument("--collection", default=DEFAULT_COLLECTION_NAME)

    return argument_parser.parse_args()


def load_chunk_payloads_by_chunk_id(collection_name: str) -> dict[str, ChunkPointPayload]:
    chunk_payloads = load_all_chunk_payloads(get_local_qdrant_client(), collection_name)

    return {chunk_payload.chunk_id: chunk_payload for chunk_payload in chunk_payloads}


def compare_query_filters_by_key(expected_filters: QueryFilters, extracted_filters: QueryFilters) -> dict[str, bool]:
    """Every key set on either side; a key set only on one side counts as a mismatch."""
    expected_values = expected_filters.model_dump(exclude_none=True)
    extracted_values = extracted_filters.model_dump(exclude_none=True)

    return {
        key: expected_values.get(key) == extracted_values.get(key)
        for key in dict.fromkeys([*expected_values, *extracted_values])
    }


def evaluate_question_self_query(
    question: GoldenQuestion,
    vocabulary: FilterValueVocabulary,
    chunk_payloads_by_chunk_id: dict[str, ChunkPointPayload],
) -> SelfQueryEvaluationResult:
    # Extract filters and compare them with the expected ones, when the question has them.
    extracted_filters = extract_query_filters_from_question(question.question, vocabulary=vocabulary)
    filter_key_matches = (
        compare_query_filters_by_key(question.expected_filters, extracted_filters)
        if question.expected_filters is not None else None
    )

    # Split the gold chunks by whether their payload passes the extracted filters.
    kept_gold_chunk_ids: list[str] = []
    dropped_gold_chunk_ids: list[str] = []
    for gold_chunk_id in question.gold_chunk_ids:
        gold_payload = chunk_payloads_by_chunk_id[gold_chunk_id]
        if chunk_payload_matches_query_filters(gold_payload, extracted_filters):
            kept_gold_chunk_ids.append(gold_chunk_id)
        else:
            dropped_gold_chunk_ids.append(gold_chunk_id)

    return SelfQueryEvaluationResult(
        question_id=question.id,
        extracted_filters=extracted_filters,
        filter_key_matches=filter_key_matches,
        kept_gold_chunk_ids=kept_gold_chunk_ids,
        dropped_gold_chunk_ids=dropped_gold_chunk_ids,
    )


def print_self_query_evaluation_result(question: GoldenQuestion, result: SelfQueryEvaluationResult) -> None:
    print(SEPARATOR_LINE)
    print(f"[{question.id}] {question.question}")
    print(f"추출: {result.extracted_filters.model_dump(exclude_none=True)}")

    if question.expected_filters is not None:
        print(f"기대: {question.expected_filters.model_dump(exclude_none=True)}")
        print(f"키별 일치: {result.filter_key_matches}")

    gold_chunk_count = len(result.kept_gold_chunk_ids) + len(result.dropped_gold_chunk_ids)
    print(f"정답 청크 보존: {len(result.kept_gold_chunk_ids)}/{gold_chunk_count}")
    for dropped_gold_chunk_id in result.dropped_gold_chunk_ids:
        print(f"  탈락 {dropped_gold_chunk_id}")


def print_self_query_summary(results: list[SelfQueryEvaluationResult]) -> None:
    # Key agreement over questions that carry expected filters.
    scored_results = [result for result in results if result.filter_key_matches is not None]
    key_matches = [matched for result in scored_results for matched in result.filter_key_matches.values()]
    exact_question_count = sum(all(result.filter_key_matches.values()) for result in scored_results)

    # Gold chunk survival over every question.
    kept_count = sum(len(result.kept_gold_chunk_ids) for result in results)
    gold_count = kept_count + sum(len(result.dropped_gold_chunk_ids) for result in results)
    dropping_question_ids = [result.question_id for result in results if result.dropped_gold_chunk_ids]

    print(SEPARATOR_LINE)
    print(f"[SUMMARY] 기대 필터 문항 {len(scored_results)}개 중 완전 일치 {exact_question_count}개 "
          f"| 키 일치 {sum(key_matches)}/{len(key_matches)}")
    print(f"[SUMMARY] 정답 청크 보존율: {kept_count}/{gold_count} ({kept_count / gold_count:.1%}) "
          f"| 탈락 문항: {', '.join(dropping_question_ids) or '없음'}")


def main() -> None:
    # Load the questions, the filter vocabulary and every indexed payload once.
    command_line_arguments = parse_self_query_evaluation_arguments()
    questions = [
        question
        for golden_path in command_line_arguments.golden_paths
        for question in load_golden_questions_from_jsonl(golden_path)
    ]
    vocabulary = load_filter_value_vocabulary(command_line_arguments.collection)
    chunk_payloads_by_chunk_id = load_chunk_payloads_by_chunk_id(command_line_arguments.collection)

    # Extract and score each question.
    results: list[SelfQueryEvaluationResult] = []
    for question in questions:
        result = evaluate_question_self_query(question, vocabulary, chunk_payloads_by_chunk_id)
        print_self_query_evaluation_result(question, result)
        results.append(result)

    # Summarise, then release the local Qdrant lock before interpreter shutdown.
    print_self_query_summary(results)
    get_local_qdrant_client().close()


if __name__ == "__main__":
    main()
