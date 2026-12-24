import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CalculationOutcome } from "./api/types";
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

  // 여러 건을 계산하면 건마다 카드가 나오고, 각 건의 인용문이 띄어쓰기가 달라도 원문에 따로 강조되는지 확인한다.
  it("shows one card per calculated case", async () => {
    const buildCalculation = (caseLabel: string, value: number, basisQuote: string): CalculationOutcome => ({
      case_label: caseLabel, tool: "silson_noncovered_payout", tool_label: "실손 비급여 보험금", params: {},
      basis_article: "[1]", basis_quote: basisQuote, missing: [],
      result: { value, unit: "원", steps: [], warnings: [], abstain_reason: null, uses_law_constants: false },
    });
    const calculations = [
      buildCalculation("중증 통원", 105000, "기한의 이익 상실일"),
      buildCalculation("중증 입원", 1400000, "통지하여야합니 다."),
    ];
    const body = buildServerSentEventBody([
      ["token", { text: "답변" }],
      ["answer", buildCustomerAnswer({ calculations })],
    ]);
    vi.stubGlobal("fetch", vi.fn(async () => buildStreamingResponse([body])));
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByText(EXAMPLE_QUESTIONS[0].question));
    await user.click(await screen.findByRole("button", { name: "근거 1 원문 보기" }));

    expect(screen.getByRole("region", { name: "중증 통원 계산" }).textContent).toContain("105,000원");
    expect(screen.getByRole("region", { name: "중증 입원 계산" }).textContent).toContain("1,400,000원");
    const evidencePanel = screen.getByRole("complementary", { name: "근거 원문" });
    expect([...evidencePanel.querySelectorAll("mark")].map((mark) => mark.textContent)).toEqual(
      ["기한의 이익 상실일", "통지하여야 합니다."],
    );
  });
});
