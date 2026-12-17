"""Customer answer graph: question → search → evidence grading → calculation → answer or abstention."""

import time
from datetime import date
from functools import lru_cache

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from agent.calculation_node import calculate_with_extracted_parameters
from agent.evidence_context import get_cited_chunks_by_position
from agent.langsmith_tracing import configure_langsmith_tracing
from agent.nodes import (
    abstain_without_evidence,
    answer_with_evidence,
    extract_search_filters,
    grade_evidence,
    increment_retry_count,
    preprocess_question,
    retrieve_evidence_chunks,
    rewrite_search_query,
    route_after_grade,
)
from agent.personal_information import mask_personal_information
from agent.schemas import AgentState, CustomerAnswer


@lru_cache
def build_customer_answer_graph() -> CompiledStateGraph:
    graph_builder = StateGraph(AgentState)

    graph_builder.add_node("preprocess", preprocess_question)
    graph_builder.add_node("rewrite", rewrite_search_query)
    graph_builder.add_node("selfquery", extract_search_filters)
    graph_builder.add_node("retrieve", retrieve_evidence_chunks)
    graph_builder.add_node("grade", grade_evidence)
    graph_builder.add_node("bump_retry", increment_retry_count)
    graph_builder.add_node("calc", calculate_with_extracted_parameters)
    graph_builder.add_node("answer", answer_with_evidence)
    graph_builder.add_node("abstain", abstain_without_evidence)

    # Calculate only after grading: numbers from weak evidence would be explained just as convincingly.
    graph_builder.add_edge(START, "preprocess")
    graph_builder.add_edge("preprocess", "selfquery")
    graph_builder.add_edge("selfquery", "retrieve")
    graph_builder.add_edge("retrieve", "grade")
    graph_builder.add_conditional_edges(
        "grade", route_after_grade, {"answer": "calc", "retry": "bump_retry", "abstain": "abstain"},
    )
    # Only a retry rewrites: on the first search a rewrite added latency without better ranks (ADR-005).
    graph_builder.add_edge("bump_retry", "rewrite")
    graph_builder.add_edge("rewrite", "retrieve")
    graph_builder.add_edge("calc", "answer")
    graph_builder.add_edge("answer", END)
    graph_builder.add_edge("abstain", END)

    return graph_builder.compile()


def build_customer_answer(final_state: AgentState, elapsed_ms: float) -> CustomerAnswer:
    return CustomerAnswer(
        question=final_state["question"],
        answer=final_state["answer"],
        abstained=final_state["abstained"],
        grade=final_state["grade"],
        query_filters=final_state["query_filters"],
        cited_chunks_by_position=get_cited_chunks_by_position(final_state["answer"], final_state["retrieved_chunks"]),
        calculation=final_state.get("calculation"),
        escalation_message=final_state["escalation_message"],
        notices=final_state["notices"],
        trace=final_state["trace"],
        elapsed_ms=elapsed_ms,
    )


def answer_customer_question(question: str, as_of: date | None = None) -> CustomerAnswer:
    """Answer one question; as_of fixes the reference date whatever the question says."""
    start_time = time.perf_counter()
    configure_langsmith_tracing()

    # Mask before the graph: LangSmith records the graph input, so a node would be too late.
    masked_question = mask_personal_information(question)
    initial_state: AgentState = {
        "question": masked_question.text,
        "detected_personal_information": masked_question.detected_kinds,
        "as_of": as_of.isoformat() if as_of else None,
    }
    final_state = build_customer_answer_graph().invoke(initial_state, {"run_name": "customer_answer"})

    return build_customer_answer(final_state, elapsed_ms=round(1000 * (time.perf_counter() - start_time), 1))
