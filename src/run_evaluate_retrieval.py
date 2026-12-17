"""Run dense, BM25, or hybrid retrieval for golden questions and report ranks, MRR, and Recall@5.

With --rerank, the same candidates are also reranked by bge-reranker-v2-m3 and both runs are reported side by side.
With --self-query, filters extracted from each question by the self-query model narrow the retrieval.

Usage: uv run python src/run_evaluate_retrieval.py [--golden-path PATH] [--collection NAME] [--top-k N]
    [--retriever {dense,bm25,hybrid}] [--rerank] [--rerank-candidate-k N] [--self-query]
"""
import argparse
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from statistics import mean

from agent.self_query import extract_query_filters_from_question, load_filter_value_vocabulary
from evaluation.retrieval_evaluation import (
    GOLDEN_QUESTIONS_PATH,
    calculate_recall_at_k,
    get_first_rank,
    load_golden_questions_from_jsonl,
    rank_gold_chunks_in_retrieved_ids,
)
from evaluation.schemas import GoldenQuestion, QuestionRetrievalResult
from index.qdrant_store import DEFAULT_COLLECTION_NAME, find_unindexed_chunk_ids
from index.schemas import RetrievedChunk
from retrieval.bm25_search import search_chunks_by_bm25
from retrieval.dense_search import DEFAULT_TOP_K, get_local_qdrant_client, search_chunks_by_query
from retrieval.hybrid_search import search_chunks_by_hybrid_query
from retrieval.rerank import DEFAULT_RERANK_CANDIDATE_K, rerank_chunks_by_bge_reranker

PREVIEW_HIT_COUNT = 5
RECALL_CUTOFF = 5
PREVIEW_TEXT_CHARS = 80
SEPARATOR_LINE = "-" * 60
# Every retriever accepts (query, top_k=, collection_name=, query_filters=) and returns ranked chunks.
SEARCH_FUNCTION_BY_RETRIEVER_NAME: dict[str, Callable[..., list[RetrievedChunk]]] = {
    "dense": search_chunks_by_query,
    "bm25": search_chunks_by_bm25,
    "hybrid": search_chunks_by_hybrid_query,
}
DEFAULT_RETRIEVER_NAME = "hybrid"


def parse_evaluation_arguments() -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser()
    argument_parser.add_argument("--golden-path", type=Path, default=GOLDEN_QUESTIONS_PATH)
    argument_parser.add_argument("--collection", default=DEFAULT_COLLECTION_NAME)
    argument_parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    argument_parser.add_argument(
        "--retriever", choices=SEARCH_FUNCTION_BY_RETRIEVER_NAME, default=DEFAULT_RETRIEVER_NAME,
    )
    argument_parser.add_argument("--rerank", action="store_true", help="also rerank the candidates and compare")
    argument_parser.add_argument("--rerank-candidate-k", type=int, default=DEFAULT_RERANK_CANDIDATE_K)
    argument_parser.add_argument("--self-query", action="store_true", help="filter retrieval by self-query filters")

    return argument_parser.parse_args()


def raise_if_gold_chunks_are_not_indexed(questions: list[GoldenQuestion], collection_name: str) -> None:
    gold_chunk_ids = list(dict.fromkeys(chunk_id for question in questions for chunk_id in question.gold_chunk_ids))
    unindexed_chunk_ids = find_unindexed_chunk_ids(get_local_qdrant_client(), collection_name, gold_chunk_ids)

    if unindexed_chunk_ids:
        raise ValueError(f"Gold chunk ids not found in {collection_name}: {', '.join(unindexed_chunk_ids)}")


def measure_elapsed_ms(start_time: float) -> float:
    return round(1000 * (time.perf_counter() - start_time), 1)


def score_question_retrieval(
    question: GoldenQuestion,
    retrieved_chunks: list[RetrievedChunk],
    top_k: int,
    elapsed_ms: float,
) -> QuestionRetrievalResult:
    if top_k < 1:
        raise ValueError("top_k must be at least 1")

    # Keep reported ranks within top_k and calculate recall at its own cutoff.
    retrieved_chunk_ids = [retrieved_chunk.payload.chunk_id for retrieved_chunk in retrieved_chunks]
    ranks_for_recall = rank_gold_chunks_in_retrieved_ids(question.gold_chunk_ids, retrieved_chunk_ids[:RECALL_CUTOFF])

    ranks_by_gold_chunk_id = rank_gold_chunks_in_retrieved_ids(question.gold_chunk_ids, retrieved_chunk_ids[:top_k])
    first_rank = get_first_rank(ranks_by_gold_chunk_id)

    return QuestionRetrievalResult(
        question_id=question.id,
        first_rank=first_rank,
        reciprocal_rank=1 / first_rank if first_rank is not None else 0.0,
        recall_at_5=calculate_recall_at_k(ranks_for_recall, RECALL_CUTOFF),
        ranks_by_gold_chunk_id=ranks_by_gold_chunk_id,
        retrieved_chunks=retrieved_chunks[:top_k],
        elapsed_ms=elapsed_ms,
    )


def print_question_header(question: GoldenQuestion) -> None:
    print(SEPARATOR_LINE)
    print(f"[{question.id}] ({question.type}) {question.question}")


def print_question_retrieval_result(result: QuestionRetrievalResult, top_k: int, run_name: str) -> None:
    # Where the gold chunks landed in this run.
    first_rank_label = result.first_rank if result.first_rank is not None else f"상위 {top_k}개에 없음"
    print(f"<{run_name}>")
    print(f"정답 위치: {first_rank_label} / 경과(ms): {result.elapsed_ms}")
    print(f"RR: {result.reciprocal_rank:.4f} / Recall@5: {result.recall_at_5:.4f}")
    for gold_chunk_id, rank in result.ranks_by_gold_chunk_id.items():
        print(f"  정답 {gold_chunk_id}: {rank if rank is not None else '없음'}")

    # Preview of the top hits.
    print(f"상위 {PREVIEW_HIT_COUNT}개:")
    for rank, retrieved_chunk in enumerate(result.retrieved_chunks[:PREVIEW_HIT_COUNT], start=1):
        gold_marker = "*" if retrieved_chunk.payload.chunk_id in result.ranks_by_gold_chunk_id else " "
        preview_text = retrieved_chunk.payload.text[:PREVIEW_TEXT_CHARS].replace("\n", " ")
        print(f" {gold_marker}{rank} {retrieved_chunk.score:.3f} {retrieved_chunk.payload.chunk_id} | {preview_text}")


def print_retrieval_summary(results: list[QuestionRetrievalResult], run_name: str) -> None:
    found_count = sum(1 for result in results if result.first_rank is not None)
    first_ranks = ", ".join(f"{result.question_id}={result.first_rank}" for result in results)

    mrr = mean(result.reciprocal_rank for result in results) if results else 0.0
    mean_recall_at_5 = mean(result.recall_at_5 for result in results) if results else 0.0

    print(f"[SUMMARY] run: {run_name}")
    print(f"[SUMMARY] {found_count}/{len(results)} 문항에서 정답 검색 | first_rank: {first_ranks}")
    print(f"[SUMMARY] MRR: {mrr:.4f} | Recall@5: {mean_recall_at_5:.4f}")


def main() -> None:
    # Load the questions and make sure every gold chunk is searchable.
    command_line_arguments = parse_evaluation_arguments()
    questions = load_golden_questions_from_jsonl(command_line_arguments.golden_path)
    raise_if_gold_chunks_are_not_indexed(questions, command_line_arguments.collection)

    # Fetch enough hits for Recall@5, and enough candidates for the reranker when it runs.
    top_k = command_line_arguments.top_k
    output_k = max(top_k, RECALL_CUTOFF)
    candidate_k = max(output_k, command_line_arguments.rerank_candidate_k) if command_line_arguments.rerank else output_k
    retrieve_pipeline = partial(
        SEARCH_FUNCTION_BY_RETRIEVER_NAME[command_line_arguments.retriever],
        top_k=candidate_k,
        collection_name=command_line_arguments.collection,
    )
    retriever_name = command_line_arguments.retriever + ("+selfquery" if command_line_arguments.self_query else "")
    reranked_run_name = f"{retriever_name}+rerank"

    # Retrieve each question once (after self-query when on); with --rerank, rerank the same candidates too.
    results_by_run_name: dict[str, list[QuestionRetrievalResult]] = {retriever_name: []}
    if command_line_arguments.rerank:
        results_by_run_name[reranked_run_name] = []
    for question in questions:
        print_question_header(question)
        query_filters = None
        if command_line_arguments.self_query:
            query_filters = extract_query_filters_from_question(
                question.question, vocabulary=load_filter_value_vocabulary(command_line_arguments.collection),
            )
            print(f"필터: {query_filters.model_dump(exclude_none=True)}")

        retrieval_start_time = time.perf_counter()
        candidate_chunks = retrieve_pipeline(question.question, query_filters=query_filters)
        retrieval_ms = measure_elapsed_ms(retrieval_start_time)

        result = score_question_retrieval(question, candidate_chunks, top_k, retrieval_ms)
        print_question_retrieval_result(result, top_k, retriever_name)
        results_by_run_name[retriever_name].append(result)

        if command_line_arguments.rerank:
            rerank_start_time = time.perf_counter()
            reranked_chunks = rerank_chunks_by_bge_reranker(question.question, candidate_chunks, output_k)
            reranked_ms = retrieval_ms + measure_elapsed_ms(rerank_start_time)

            reranked_result = score_question_retrieval(question, reranked_chunks, top_k, reranked_ms)
            print_question_retrieval_result(reranked_result, top_k, reranked_run_name)
            results_by_run_name[reranked_run_name].append(reranked_result)

    # Summarise each run, then release the local Qdrant lock before interpreter shutdown.
    print(SEPARATOR_LINE)
    for run_name, results in results_by_run_name.items():
        print_retrieval_summary(results, run_name)
    get_local_qdrant_client().close()


if __name__ == "__main__":
    main()
