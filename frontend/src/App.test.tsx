import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { EXAMPLE_QUESTIONS } from "./chat/exampleQuestionList";
import { buildCustomerAnswer, buildServerSentEventBody, buildStreamingResponse, CLAUSE_TEXT } from "./testing/answerFixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("App", () => {
  // 예시 질문을 누르면 답변이 나오고, 인용 [1] 을 누르면 같은 형광펜 색의 조항 원문이 근거 패널에 열리는지 확인한다.
  it("opens the cited clause", async () => {
    const body = buildServerSentEventBody([
      ["progress", { step: "preprocess", duration_ms: 1 }],
      ["token", { text: "3영업일 전까지" }],
      ["answer", buildCustomerAnswer()],
    ]);
    const fetchMock = vi.fn(async (_url: string, _init: RequestInit) => buildStreamingResponse([body]));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByText(EXAMPLE_QUESTIONS[0].question));
    await user.click(await screen.findByRole("button", { name: "근거 1 원문 보기" }));

    const evidencePanel = screen.getByRole("complementary", { name: "근거 원문" });
    expect(within(evidencePanel).getByText(CLAUSE_TEXT)).toBeTruthy();
    expect(evidencePanel.querySelector(".clause")?.classList.contains("highlight-1")).toBe(true);
    const [, requestInit] = fetchMock.mock.calls[0];
    expect(JSON.parse(String(requestInit.body))).toEqual({ question: EXAMPLE_QUESTIONS[0].question, as_of: null });
  });
});
