import { describe, expect, it } from "vitest";

import { buildCustomerAnswer } from "../testing/answerFixtures";
import { reduceChatTurns, type ChatTurn } from "./chatState";
import { splitAnswerIntoSegments } from "./citations";

describe("reduceChatTurns", () => {
  // 글자 조각을 이어 붙이다가 최종 answer 가 오면 정본 답변으로 바꾸고 완료 상태가 되는지 확인한다.
  it("replaces streamed text with the answer", () => {
    let turns: ChatTurn[] = reduceChatTurns([], { type: "turn_started", turnId: "t1", question: "질문", asOf: null });
    turns = reduceChatTurns(turns, { type: "stream_event", turnId: "t1", event: { type: "token", text: "3영업" } });
    turns = reduceChatTurns(turns, { type: "stream_event", turnId: "t1", event: { type: "token", text: "일" } });
    expect(turns[0].streamedText).toBe("3영업일");

    const answer = buildCustomerAnswer();
    turns = reduceChatTurns(turns, { type: "stream_event", turnId: "t1", event: { type: "answer", answer } });

    expect(turns[0]).toMatchObject({ status: "done", streamedText: answer.answer, answer });
  });

  // 오류 난 질문을 다시 시도하면 같은 질문과 기준일로 진행 상태를 비우고 다시 시작하는지 확인한다.
  it("restarts a failed turn", () => {
    let turns = reduceChatTurns([], { type: "turn_started", turnId: "t1", question: "질문", asOf: "2013-07-01" });
    turns = reduceChatTurns(turns, {
      type: "stream_event", turnId: "t1", event: { type: "error", message: "실패", requestId: "req-1" },
    });

    turns = reduceChatTurns(turns, { type: "turn_restarted", turnId: "t1" });

    expect(turns[0]).toMatchObject({ status: "streaming", question: "질문", asOf: "2013-07-01", errorMessage: null });
  });
});

describe("splitAnswerIntoSegments", () => {
  // [n] 표시를 인용 조각으로 나누고 나머지 글은 그대로 두는지 확인한다.
  it("splits citations", () => {
    expect(splitAnswerIntoSegments("3일[1][2] 전")).toEqual([
      { kind: "text", text: "3일" },
      { kind: "citation", position: 1 },
      { kind: "citation", position: 2 },
      { kind: "text", text: " 전" },
    ]);
  });
});
