"""Run dense, BM25, or hybrid retrieval for golden questions and report ranks, MRR, and Recall@5.

With --rerank, the same candidates are also reranked and the runs are reported side by side: by bge-reranker-v2-m3 on
this machine (--rerank-provider local, the default), by bge-reranker-base on Cloudflare (cloudflare), or by each.
With --self-query, filters extracted from each question by the self-query model narrow the retrieval.
With --query-mode, search with the question, its LLM rewrite, or both fused; several modes are compared in one
process, so they share the same filters and the same rewrite of each question.
With --extract-parameters, the agent's calculation step reads calculation parameters from each run's top chunks.
Unlike the agent, the evaluation neither keeps only the edition in force on a reference date nor retries a search,
so these parameters can differ from the ones behind the agent's answer.
With --generate-answers, the agent's grading and answer steps also answer each question from those chunks.
This includes the calculation step, so --extract-parameters is not needed with it.

Every evaluation saves one JSON record per run and question (see RetrievalEvaluationRecord), by default to
data/eval/retrieval_<golden file stem>_<YYYYMMDD_HHMMSS>.json.

Usage: uv run python backend/run_evaluate_retrieval.py [--golden-path PATH] [--collection NAME] [--top-k N]
    [--retriever {dense,bm25,hybrid}] [--rerank] [--rerank-provider {local,cloudflare} ...]
    [--rerank-candidate-k N] [--self-query]
    [--query-mode {original,rewritten,both} ...] [--extract-parameters] [--generate-answers]
    [--output PATH]
"""
import argparse
import logging
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import NamedTuple, get_args

from agent.calculation_node import calculate_with_extracted_parameters
from agent.nodes import abstain_without_evidence, answer_with_evidence, grade_evidence
from agent.policy import load_agent_policy
from agent.query_rewriting import rewrite_question_for_search
from agent.schemas import AgentState
from agent.self_query import extract_query_filters_from_question, load_filter_value_vocabulary
from evaluation.retrieval_evaluation import (
    GOLDEN_QUESTIONS_PATH,
    calculate_recall_at_k,
    get_first_rank,
    load_golden_questions_from_jsonl,
    rank_gold_chunks_in_retrieved_ids,
)
from evaluation.retrieval_json import (
    build_default_retrieval_json_path,
    build_retrieval_evaluation_record,
    save_retrieval_json,
)
from evaluation.schemas import GoldenQuestion, QuestionRetrievalResult, RetrievalEvaluationRecord
from index.qdrant_store import DEFAULT_COLLECTION_NAME, find_unindexed_chunk_ids
from index.schemas import RetrievedChunk
from retrieval.agent_retrieval import search_chunks_by_multiple_queries
from retrieval.bm25_search import search_chunks_by_bm25
from retrieval.dense_search import DEFAULT_TOP_K, get_local_qdrant_client, search_chunks_by_query
from retrieval.hybrid_search import search_chunks_by_hybrid_query
from retrieval.rerank import DEFAULT_RERANK_CANDIDATE_K, rerank_chunks_by_provider
from retrieval.schemas import RerankProvider

logger = logging.getLogger(__name__)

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
ORIGINAL_QUERY_MODE = "original"
QUERY_MODES = (ORIGINAL_QUERY_MODE, "rewritten", "both")
RUN_NAME_SUFFIX_BY_RERANK_PROVIDER: dict[RerankProvider, str] = {
    "local": "+rerank", "cloudflare": "+rerank-cloudflare",
}


class RetrievalRun(NamedTuple):
    """Chunks one run retrieved for one question, before they are cut to --top-k."""

    run_name: str
    retrieved_chunks: list[RetrievedChunk]
    elapsed_ms: float


def parse_evaluation_arguments() -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser()
    argument_parser.add_argument("--golden-path", type=Path, default=GOLDEN_QUESTIONS_PATH)
    argument_parser.add_argument("--collection", default=DEFAULT_COLLECTION_NAME)
    argument_parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    argument_parser.add_argument(
        "--retriever", choices=SEARCH_FUNCTION_BY_RETRIEVER_NAME, default=DEFAULT_RETRIEVER_NAME,
    )
    argument_parser.add_argument("--rerank", action="store_true", help="also rerank the candidates and compare")
    argument_parser.add_argument(
        "--rerank-provider", nargs="+", choices=get_args(RerankProvider), default=["local"],
        help="where --rerank runs; several providers rerank the same candidates",
    )
    argument_parser.add_argument("--rerank-candidate-k", type=int, default=DEFAULT_RERANK_CANDIDATE_K)
    argument_parser.add_argument("--self-query", action="store_true", help="filter retrieval by self-query filters")
    argument_parser.add_argument(
        "--query-mode", nargs="+", choices=QUERY_MODES, default=[ORIGINAL_QUERY_MODE],
        help="search with the question, its LLM rewrite, or both fused by RRF",
    )
    argument_parser.add_argument(
        "--extract-parameters", action="store_true", help="fill calculation parameters from each run's top chunks",
    )
    argument_parser.add_argument(
        "--generate-answers", action="store_true", help="also answer each question from each run's top chunks",
    )
    argument_parser.add_argument(
        "--output", type=Path, help="JSON path (default: data/eval/retrieval_<golden file stem>_<timestamp>.json)",
    )

    return argument_parser.parse_args()


def build_queries_by_mode(question: str, query_modes: list[str]) -> dict[str, list[str]]:
    """Queries to search per mode; the question is rewritten once and only when a mode needs it."""
    if query_modes == [ORIGINAL_QUERY_MODE]:
        return {ORIGINAL_QUERY_MODE: [question]}

    rewritten_query = rewrite_question_for_search(question)
    queries_by_mode = {
        ORIGINAL_QUERY_MODE: [question], "rewritten": [rewritten_query], "both": [rewritten_query, question],
    }

    return {query_mode: queries_by_mode[query_mode] for query_mode in query_modes}


def build_run_name(retriever_name: str, *, uses_self_query: bool, query_mode: str) -> str:
    run_name = retriever_name + ("+selfquery" if uses_self_query else "")

    return run_name if query_mode == ORIGINAL_QUERY_MODE else f"{run_name}+{query_mode}"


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


def generate_answer_from_evidence(
    question: str, evidence_chunks: list[RetrievedChunk], calculation_update: AgentState,
) -> AgentState:
    """Grade the evidence and answer from it with the agent's own nodes; an answer failure keeps only the grade."""
    evidence_state: AgentState = {"question": question, "retrieved_chunks": evidence_chunks, **calculation_update}
    grade_update = grade_evidence(evidence_state)
    if grade_update["grade"] == "none":
        return {**grade_update, **abstain_without_evidence(evidence_state)}

    # One failed call must not lose the results of a long evaluation.
    try:
        return {**grade_update, **answer_with_evidence({**evidence_state, **grade_update})}
    except Exception:
        logger.exception("answer generation failed: %s", question)
        return grade_update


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

    # Fetch enough hits for Recall@5 and the agent's steps, and enough candidates for the reranker when it runs.
    top_k = command_line_arguments.top_k
    evidence_chunk_count = load_agent_policy().retrieval.top_k
    extracts_parameters = command_line_arguments.extract_parameters or command_line_arguments.generate_answers
    output_k = max(top_k, RECALL_CUTOFF)
    if extracts_parameters:
        output_k = max(output_k, evidence_chunk_count)
    candidate_k = max(output_k, command_line_arguments.rerank_candidate_k) if command_line_arguments.rerank else output_k
    run_name_by_query_mode = {
        query_mode: build_run_name(
            command_line_arguments.retriever, uses_self_query=command_line_arguments.self_query, query_mode=query_mode,
        )
        for query_mode in command_line_arguments.query_mode
    }

    # Retrieve per query mode (after self-query when on); with --rerank, rerank the same candidates too.
    results_by_run_name: dict[str, list[QuestionRetrievalResult]] = defaultdict(list)
    evaluation_records: list[RetrievalEvaluationRecord] = []
    for question in questions:
        print_question_header(question)
        query_filters = None
        if command_line_arguments.self_query:
            query_filters = extract_query_filters_from_question(
                question.question, vocabulary=load_filter_value_vocabulary(command_line_arguments.collection),
            )
            print(f"필터: {query_filters.model_dump(exclude_none=True)}")

        queries_by_mode = build_queries_by_mode(question.question, command_line_arguments.query_mode)
        for query_mode, queries in queries_by_mode.items():
            run_name = run_name_by_query_mode[query_mode]
            if query_mode != ORIGINAL_QUERY_MODE:
                print(f"질의({query_mode}): {' | '.join(queries)}")

            retrieval_start_time = time.perf_counter()
            candidate_chunks = search_chunks_by_multiple_queries(
                queries,
                top_k=candidate_k,
                collection_name=command_line_arguments.collection,
                query_filters=query_filters,
                search_function=SEARCH_FUNCTION_BY_RETRIEVER_NAME[command_line_arguments.retriever],
            )
            retrieval_ms = measure_elapsed_ms(retrieval_start_time)
            retrieval_runs = [RetrievalRun(run_name, candidate_chunks, retrieval_ms)]

            if command_line_arguments.rerank:
                for rerank_provider in dict.fromkeys(command_line_arguments.rerank_provider):
                    rerank_start_time = time.perf_counter()
                    reranked_chunks = rerank_chunks_by_provider(
                        question.question, candidate_chunks, output_k, rerank_provider,
                    )
                    reranked_ms = retrieval_ms + measure_elapsed_ms(rerank_start_time)
                    reranked_run_name = run_name + RUN_NAME_SUFFIX_BY_RERANK_PROVIDER[rerank_provider]
                    retrieval_runs.append(RetrievalRun(reranked_run_name, reranked_chunks, reranked_ms))

            # Score and print each run, and record what the agent's steps read from its own chunks.
            for retrieval_run in retrieval_runs:
                result = score_question_retrieval(
                    question, retrieval_run.retrieved_chunks, top_k, retrieval_run.elapsed_ms,
                )
                print_question_retrieval_result(result, top_k, retrieval_run.run_name)
                results_by_run_name[retrieval_run.run_name].append(result)

                evidence_chunks = retrieval_run.retrieved_chunks[:evidence_chunk_count]
                calculation_update = None
                if extracts_parameters:
                    calculation_update = calculate_with_extracted_parameters(
                        {"question": question.question, "retrieved_chunks": evidence_chunks}
                    )
                answer_update = None
                if command_line_arguments.generate_answers:
                    answer_update = generate_answer_from_evidence(
                        question.question, evidence_chunks, calculation_update,
                    )
                evaluation_records.append(build_retrieval_evaluation_record(
                    question, result, retrieval_run.run_name, query_filters, calculation_update, answer_update,
                ))

    # Summarise each run.
    print(SEPARATOR_LINE)
    for run_name, results in results_by_run_name.items():
        print_retrieval_summary(results, run_name)

    # Save the per-question records, then release the local Qdrant lock before interpreter shutdown.
    output_path = command_line_arguments.output or build_default_retrieval_json_path(
        command_line_arguments.golden_path, datetime.now(),
    )
    save_retrieval_json(evaluation_records, output_path)
    print(f"JSON 저장: {output_path}")
    get_local_qdrant_client().close()


if __name__ == "__main__":
    main()
