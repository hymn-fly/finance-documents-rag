import { afterEach, describe, expect, it, vi } from "vitest";

import { buildCustomerAnswer, buildServerSentEventBody, buildStreamingResponse } from "../testing/answerFixtures";
import { SERVER_UNREACHABLE_MESSAGE, STREAM_INTERRUPTED_MESSAGE, streamCustomerAnswer } from "./answerClient";
import type { AnswerStreamEvent } from "./types";

async function collectEvents(): Promise<AnswerStreamEvent[]> {
  const events: AnswerStreamEvent[] = [];
  for await (const event of streamCustomerAnswer({ question: "질문", as_of: null })) events.push(event);

  return events;
}

afterEach(() => vi.unstubAllGlobals());

describe("streamCustomerAnswer", () => {
  // 헤더의 request_id → progress → token → answer 순서로 이벤트를 넘기는지 확인한다.
  it("yields events in stream order", async () => {
    const body = buildServerSentEventBody([
      ["progress", { step: "retrieve", duration_ms: 12 }],
      ["token", { text: "3영업일" }],
      ["answer", buildCustomerAnswer()],
    ]);
    vi.stubGlobal("fetch", vi.fn(async () => buildStreamingResponse([body.slice(0, 30), body.slice(30)])));

    const events = await collectEvents();

    expect(events.map((event) => event.type)).toEqual(["request_id", "progress", "token", "answer"]);
    expect(events[0]).toEqual({ type: "request_id", requestId: "req-123" });
  });

  // 서버가 꺼져 fetch 가 실패하면 연결 실패 오류 하나로 끝나는지 확인한다.
  it("reports an unreachable server", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));

    expect(await collectEvents()).toEqual([{ type: "error", message: SERVER_UNREACHABLE_MESSAGE, requestId: null }]);
  });

  // 최종 answer 전에 스트림이 끊기면 끊김 오류를 request_id 와 함께 내는지 확인한다.
  it("reports a stream cut before the answer", async () => {
    const body = buildServerSentEventBody([["token", { text: "3영업일" }]]);
    vi.stubGlobal("fetch", vi.fn(async () => buildStreamingResponse([body])));

    const events = await collectEvents();

    expect(events.at(-1)).toEqual({ type: "error", message: STREAM_INTERRUPTED_MESSAGE, requestId: "req-123" });
  });
});
