"""Answer one customer question from the indexed finance documents.

Usage: uv run python backend/run_answer_question.py "<질문>" [--as-of YYYY-MM-DD]
"""
import argparse
from datetime import date

from agent.agent_graph import answer_customer_question
from agent.evidence_context import format_evidence_header
from agent.schemas import CustomerAnswer
from retrieval.dense_search import get_local_qdrant_client


def parse_answer_arguments() -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser()
    argument_parser.add_argument("question")
    argument_parser.add_argument(
        "--as-of", type=date.fromisoformat, default=None, help="reference date YYYY-MM-DD; overrides the question's",
    )

    return argument_parser.parse_args()


def print_customer_answer(customer_answer: CustomerAnswer) -> None:
    # What the customer sees.
    print(f"[질문] {customer_answer.question}")
    print(f"[답변]\n{customer_answer.answer}")
    for position, chunk in customer_answer.cited_chunks_by_position.items():
        print(f"[근거 {position}] {format_evidence_header(chunk.payload)} | {chunk.payload.chunk_id}")
    for notice in customer_answer.notices:
        print(f"[안내] {notice}")
    if customer_answer.escalation_message:
        print(f"[상담 연결] {customer_answer.escalation_message}")

    # How the agent got there.
    print(f"[필터] {customer_answer.query_filters.model_dump(exclude_none=True)}")
    if customer_answer.calculation is not None:
        print(f"[계산] {customer_answer.calculation.model_dump_json(exclude_defaults=True)}")
    print(f"[판정] {customer_answer.grade}")
    print(f"[경로] {' → '.join(customer_answer.trace)}")
    print(f"[경과] {customer_answer.elapsed_ms / 1000:.1f}초")


def main() -> None:
    command_line_arguments = parse_answer_arguments()

    print_customer_answer(answer_customer_question(command_line_arguments.question, command_line_arguments.as_of))

    # Release the local Qdrant lock before interpreter shutdown.
    get_local_qdrant_client().close()


if __name__ == "__main__":
    main()
