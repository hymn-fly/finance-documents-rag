"""Run dense retrieval for each golden question and print where the gold chunks rank.

Usage: uv run python src/run_evaluate_retrieval.py [--golden-path PATH] [--collection NAME] [--top-k N]
"""
import argparse
import time
from pathlib import Path

from evaluation.retrieval_evaluation import (
    GOLDEN_QUESTIONS_PATH,
    get_first_rank,
    load_golden_questions_from_jsonl,
    rank_gold_chunks_in_retrieved_ids,
)
from evaluation.schemas import GoldenQuestion, QuestionRetrievalResult
from index.qdrant_store import DEFAULT_COLLECTION_NAME, find_unindexed_chunk_ids
from retrieval.dense_search import DEFAULT_TOP_K, get_local_qdrant_client, search_chunks_by_query

PREVIEW_HIT_COUNT = 5
PREVIEW_TEXT_CHARS = 80
SEPARATOR_LINE = "-" * 60


def parse_evaluation_arguments() -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser()
    argument_parser.add_argument("--golden-path", type=Path, default=GOLDEN_QUESTIONS_PATH)
    argument_parser.add_argument("--collection", default=DEFAULT_COLLECTION_NAME)
    argument_parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)

    return argument_parser.parse_args()


def raise_if_gold_chunks_are_not_indexed(questions: list[GoldenQuestion], collection_name: str) -> None:
    gold_chunk_ids = list(dict.fromkeys(chunk_id for question in questions for chunk_id in question.gold_chunk_ids))
    unindexed_chunk_ids = find_unindexed_chunk_ids(get_local_qdrant_client(), collection_name, gold_chunk_ids)

    if unindexed_chunk_ids:
        raise ValueError(f"Gold chunk ids not found in {collection_name}: {', '.join(unindexed_chunk_ids)}")


def evaluate_question_retrieval(
    question: GoldenQuestion, collection_name: str, top_k: int,
) -> QuestionRetrievalResult:
    start_time = time.perf_counter()
    retrieved_chunks = search_chunks_by_query(question.question, top_k=top_k, collection_name=collection_name)
    elapsed_ms = round(1000 * (time.perf_counter() - start_time), 1)

    retrieved_chunk_ids = [retrieved_chunk.payload.chunk_id for retrieved_chunk in retrieved_chunks]
    ranks_by_gold_chunk_id = rank_gold_chunks_in_retrieved_ids(question.gold_chunk_ids, retrieved_chunk_ids)

    return QuestionRetrievalResult(
        question_id=question.id,
        first_rank=get_first_rank(ranks_by_gold_chunk_id),
        ranks_by_gold_chunk_id=ranks_by_gold_chunk_id,
        retrieved_chunks=retrieved_chunks,
        elapsed_ms=elapsed_ms,
    )


def print_question_retrieval_result(question: GoldenQuestion, result: QuestionRetrievalResult, top_k: int) -> None:
    # Question and where its gold chunks landed.
    first_rank_label = result.first_rank if result.first_rank is not None else f"상위 {top_k}개에 없음"
    print(SEPARATOR_LINE)
    print(f"[{question.id}] ({question.type}) {question.question}")
    print(f"정답 위치: {first_rank_label} / 경과(ms): {result.elapsed_ms}")
    for gold_chunk_id, rank in result.ranks_by_gold_chunk_id.items():
        print(f"  정답 {gold_chunk_id}: {rank if rank is not None else '없음'}")

    # Preview of the top hits.
    print(f"상위 {PREVIEW_HIT_COUNT}개:")
    for rank, retrieved_chunk in enumerate(result.retrieved_chunks[:PREVIEW_HIT_COUNT], start=1):
        gold_marker = "*" if retrieved_chunk.payload.chunk_id in result.ranks_by_gold_chunk_id else " "
        preview_text = retrieved_chunk.payload.text[:PREVIEW_TEXT_CHARS].replace("\n", " ")
        print(f" {gold_marker}{rank} {retrieved_chunk.score:.3f} {retrieved_chunk.payload.chunk_id} | {preview_text}")


def print_first_rank_summary(results: list[QuestionRetrievalResult]) -> None:
    print(SEPARATOR_LINE)
    found_count = sum(1 for result in results if result.first_rank is not None)
    first_ranks = ", ".join(f"{result.question_id}={result.first_rank}" for result in results)

    print(f"[SUMMARY] {found_count}/{len(results)} 문항에서 정답 검색 | first_rank: {first_ranks}")


def main() -> None:
    # Load the questions and make sure every gold chunk is searchable.
    command_line_arguments = parse_evaluation_arguments()
    questions = load_golden_questions_from_jsonl(command_line_arguments.golden_path)
    raise_if_gold_chunks_are_not_indexed(questions, command_line_arguments.collection)

    # Retrieve and report each question.
    results: list[QuestionRetrievalResult] = []
    for question in questions:
        result = evaluate_question_retrieval(question, command_line_arguments.collection, command_line_arguments.top_k)
        print_question_retrieval_result(question, result, command_line_arguments.top_k)
        results.append(result)

    # Summarise, then release the local Qdrant lock before interpreter shutdown.
    print_first_rank_summary(results)
    get_local_qdrant_client().close()


if __name__ == "__main__":
    main()
