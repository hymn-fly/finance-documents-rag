"""Turn the agent's stream events into request log lines."""

from datetime import date

from agent.personal_information import mask_personal_information
from agent.schemas import AnswerProgress, CalculationOutcome, CustomerAnswer
from api_log.schemas import (
    AnswerLogEvent,
    ErrorLogEvent,
    LoggedCalculation,
    LoggedChunk,
    RequestLogEvent,
    StepLogEvent,
)


def build_request_log_event(request_id: str, endpoint: str, question: str, as_of: date | None) -> RequestLogEvent:
    # Mask with the same function the agent uses, so the log holds exactly what the graph saw.
    masked_question = mask_personal_information(question)

    return RequestLogEvent(
        request_id=request_id,
        endpoint=endpoint,
        question=masked_question.text,
        detected_personal_information=masked_question.detected_kinds,
        as_of=as_of.isoformat() if as_of else None,
    )


def summarize_calculation(calculation: CalculationOutcome) -> LoggedCalculation:
    return LoggedCalculation(
        case_label=calculation.case_label,
        tool=calculation.tool,
        tool_label=calculation.tool_label,
        params=calculation.params,
        missing=calculation.missing,
        value=calculation.result.value,
        unit=calculation.result.unit,
        abstain_reason=calculation.result.abstain_reason,
    )


def build_step_log_event(request_id: str, progress: AnswerProgress) -> StepLogEvent:
    # Each node fills only its own fields: filters from selfquery, chunks from retrieve, the verdict from grade.
    state_update = progress.state_update
    retrieved_chunks = state_update.get("retrieved_chunks")
    calculations = state_update.get("calculations")

    return StepLogEvent(
        request_id=request_id,
        step=progress.step,
        duration_ms=progress.duration_ms,
        search_query=state_update.get("search_query"),
        query_filters=state_update.get("query_filters"),
        chunks=None if retrieved_chunks is None else [
            LoggedChunk(chunk_id=chunk.payload.chunk_id, score=round(chunk.score, 4)) for chunk in retrieved_chunks
        ],
        grade=state_update.get("grade"),
        retry_count=state_update.get("retry_count"),
        calculations=None if calculations is None else [
            summarize_calculation(calculation) for calculation in calculations
        ],
        notices=state_update.get("notices", []),
    )


def build_answer_log_event(request_id: str, customer_answer: CustomerAnswer) -> AnswerLogEvent:
    return AnswerLogEvent(
        request_id=request_id,
        elapsed_ms=customer_answer.elapsed_ms,
        abstained=customer_answer.abstained,
        grade=customer_answer.grade,
        cited_chunk_ids_by_position={
            position: chunk.payload.chunk_id for position, chunk in customer_answer.cited_chunks_by_position.items()
        },
        escalated=bool(customer_answer.escalation_message),
        answer=customer_answer.answer,
    )


def build_error_log_event(request_id: str, error: Exception, elapsed_ms: float) -> ErrorLogEvent:
    return ErrorLogEvent(
        request_id=request_id, elapsed_ms=elapsed_ms, error_type=type(error).__name__, message=str(error),
    )
