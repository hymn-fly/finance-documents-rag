import { readServerSentEvents } from "./serverSentEvents";
import type { AnswerStreamEvent, CustomerQuestionRequest } from "./types";

export const SERVER_UNREACHABLE_MESSAGE = "서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.";
export const STREAM_INTERRUPTED_MESSAGE = "답변이 중간에 끊겼습니다. 다시 시도해 주세요.";
export const INVALID_QUESTION_MESSAGE = "질문이나 기준일 형식을 확인해 주세요.";

async function* decodeResponseBody(body: ReadableStream<Uint8Array>): AsyncGenerator<string> {
  // stream: true keeps a Korean character split across two chunks intact.
  const reader = body.getReader();
  const textDecoder = new TextDecoder();
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      yield textDecoder.decode(value, { stream: true });
    }
  } finally {
    reader.releaseLock();
  }
}

function convertFrameToAnswerEvent(eventName: string, data: string, requestId: string | null): AnswerStreamEvent | null {
  const payload = JSON.parse(data);
  if (eventName === "progress") return { type: "progress", progress: payload };
  if (eventName === "token") return { type: "token", text: payload.text };
  if (eventName === "answer") return { type: "answer", answer: payload };
  if (eventName === "error") return { type: "error", message: payload.message, requestId: payload.request_id ?? requestId };

  return null;
}

/**
 * POST the question to /api/stream and yield its events. Network failures, HTTP errors and a stream
 * that stops before the answer all end in one "error" event, so the caller has a single failure path.
 */
export async function* streamCustomerAnswer(
  questionRequest: CustomerQuestionRequest,
  signal?: AbortSignal,
): AsyncGenerator<AnswerStreamEvent> {
  // Connect; a server that is down rejects the fetch or the dev proxy answers 5xx.
  let response: Response;
  try {
    response = await fetch("/api/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(questionRequest),
      signal,
    });
  } catch {
    yield { type: "error", message: SERVER_UNREACHABLE_MESSAGE, requestId: null };
    return;
  }

  const requestId = response.headers.get("X-Request-ID");
  if (requestId) yield { type: "request_id", requestId };
  if (!response.ok || !response.body) {
    const message = response.status === 422 ? INVALID_QUESTION_MESSAGE : SERVER_UNREACHABLE_MESSAGE;
    yield { type: "error", message, requestId };
    return;
  }

  // Relay frames until the answer or an error closes the request.
  try {
    for await (const frame of readServerSentEvents(decodeResponseBody(response.body))) {
      const answerEvent = convertFrameToAnswerEvent(frame.event, frame.data, requestId);
      if (!answerEvent) continue;
      yield answerEvent;
      if (answerEvent.type === "answer" || answerEvent.type === "error") return;
    }
  } catch {
    if (signal?.aborted) return;
  }

  yield { type: "error", message: STREAM_INTERRUPTED_MESSAGE, requestId };
}
