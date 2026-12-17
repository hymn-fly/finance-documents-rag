"""HTTP API for the finance document question-answering agent."""

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from fastapi import FastAPI
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints

from agent.agent_graph import answer_customer_question, stream_customer_answer
from agent.schemas import CustomerAnswer
from retrieval.dense_search import get_local_qdrant_client

logger = logging.getLogger(__name__)


class CustomerQuestionRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    as_of: date | None = None


class AnswerStreamError(BaseModel):
    message: str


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


@app.post("/api")
def get_customer_answer(request: CustomerQuestionRequest) -> CustomerAnswer:
    return answer_customer_question(request.question, request.as_of)


@app.post("/api/stream", response_class=EventSourceResponse)
def stream_customer_answer_events(request: CustomerQuestionRequest) -> Iterator[ServerSentEvent]:
    try:
        for event in stream_customer_answer(request.question, request.as_of):
            event_name = "answer" if isinstance(event, CustomerAnswer) else "progress"
            yield ServerSentEvent(event=event_name, data=event)
    except Exception:
        logger.exception("Customer answer stream failed")
        yield ServerSentEvent(event="error", data=AnswerStreamError(message="답변 생성에 실패했습니다."))
