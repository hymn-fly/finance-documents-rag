"""HTTP API for the finance document question-answering agent.

Usage: uv run uvicorn run_answer_api:app --app-dir backend --workers 1

Every response carries an X-Request-ID header; the same id marks the request's lines in backend/logs/YYYY-MM-DD.jsonl.
"""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints

from agent.schemas import AnswerProgress, AnswerStreamEvent, AnswerToken, CustomerAnswer
from api_log.answer_logging import stream_customer_answer_with_request_log
from retrieval.dense_search import get_local_qdrant_client

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
ANSWER_FAILED_MESSAGE = "답변 생성에 실패했습니다."


class CustomerQuestionRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    as_of: date | None = None


class AnswerStreamError(BaseModel):
    message: str
    request_id: str


@asynccontextmanager
async def manage_local_index_lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Open and close SQLite on the lifespan thread. Retrieval reads the loaded index.
    qdrant_client = get_local_qdrant_client()

    try:
        yield
    finally:
        qdrant_client.close()
        get_local_qdrant_client.cache_clear()


app = FastAPI(title="Finance Documents RAG", lifespan=manage_local_index_lifespan)


@app.middleware("http")
async def attach_request_id(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Give each call an id for the log, and return it in a header so a customer report can be traced."""
    request.state.request_id = uuid4().hex
    response = await call_next(request)
    response.headers[REQUEST_ID_HEADER] = request.state.request_id

    return response


@app.post("/api")
def get_customer_answer(question_request: CustomerQuestionRequest, request: Request) -> CustomerAnswer:
    answer_events = stream_customer_answer_with_request_log(
        request.state.request_id, "/api", question_request.question, question_request.as_of,
    )

    # The stream ends with the final answer; the log wrapper has already written the error, if any.
    try:
        return [event for event in answer_events if isinstance(event, CustomerAnswer)][-1]
    except Exception:
        logger.exception("Customer answer failed")
        raise HTTPException(status_code=500, detail=ANSWER_FAILED_MESSAGE)


def convert_answer_event_to_sse(answer_event: AnswerStreamEvent) -> ServerSentEvent:
    event_name_by_type = {AnswerProgress: "progress", AnswerToken: "token", CustomerAnswer: "answer"}

    return ServerSentEvent(event=event_name_by_type[type(answer_event)], data=answer_event)


@app.post("/api/stream", response_class=EventSourceResponse)
def stream_customer_answer_events(
    question_request: CustomerQuestionRequest, request: Request,
) -> Iterator[ServerSentEvent]:
    """progress per step, token per piece of answer text, then answer; error instead of answer on failure."""
    request_id = request.state.request_id
    answer_events = stream_customer_answer_with_request_log(
        request_id, "/api/stream", question_request.question, question_request.as_of,
    )

    try:
        for answer_event in answer_events:
            yield convert_answer_event_to_sse(answer_event)
    except Exception:
        logger.exception("Customer answer stream failed")
        stream_error = AnswerStreamError(message=ANSWER_FAILED_MESSAGE, request_id=request_id)
        yield ServerSentEvent(event="error", data=stream_error)
