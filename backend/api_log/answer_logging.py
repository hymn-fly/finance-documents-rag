"""Wrap the agent's answer stream so every event of one request is logged under its request_id."""

import time
from collections.abc import Iterator
from datetime import date

from agent.agent_graph import measure_elapsed_ms, stream_customer_answer
from agent.schemas import AnswerProgress, AnswerStreamEvent, CustomerAnswer
from api_log.event_builders import (
    build_answer_log_event,
    build_error_log_event,
    build_request_log_event,
    build_step_log_event,
)
from api_log.log_writer import append_api_log_event


def stream_customer_answer_with_request_log(
    request_id: str, endpoint: str, question: str, as_of: date | None,
) -> Iterator[AnswerStreamEvent]:
    """Yield the agent's events unchanged; log the request first, each step and the answer, or the error."""
    start_time = time.perf_counter()
    append_api_log_event(build_request_log_event(request_id, endpoint, question, as_of))

    # Tokens are not logged: the answer line already holds the full text.
    try:
        for answer_event in stream_customer_answer(question, as_of):
            if isinstance(answer_event, AnswerProgress):
                append_api_log_event(build_step_log_event(request_id, answer_event))
            elif isinstance(answer_event, CustomerAnswer):
                append_api_log_event(build_answer_log_event(request_id, answer_event))
            yield answer_event
    except Exception as error:
        append_api_log_event(build_error_log_event(request_id, error, measure_elapsed_ms(start_time)))
        raise
