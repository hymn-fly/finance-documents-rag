import type { CustomerAnswer } from "../api/types";

export const CLAUSE_TEXT = "은행은 기한의 이익 상실일 3영업일전까지 채무자에게 통지하여야 합니다.";

export function buildCustomerAnswer(overrides: Partial<CustomerAnswer> = {}): CustomerAnswer {
  return {
    question: "기한의 이익 상실 통지는 며칠 전까지인가요?",
    answer: "3영업일 전까지 통지해야 합니다[1].",
    abstained: false,
    grade: "sufficient",
    query_filters: { doc_type: null, issuer: "하나은행", product: null, generation: null, effective_on: null },
    cited_chunks_by_position: {
      "1": {
        score: 0.91,
        payload: {
          chunk_id: "hana_credit_terms_2013#제7조#1", doc_id: "hana_credit_terms_2013", text: CLAUSE_TEXT,
          article: "제7조", article_title: "(기한전의 채무변제의무)", page_start: 3, page_end: 3,
          doc_type: "약관", issuer: "하나은행", product: "여신거래기본약관", generation: "",
          effective_from: "2013-07-01T00:00:00Z", effective_to: null, review_expiry: null, synthetic_degraded: false,
        },
      },
    },
    calculation: null,
    escalation_message: "",
    notices: ["이 답변은 AI가 검색된 문서를 근거로 생성했습니다."],
    trace: ["preprocess", "selfquery", "retrieve", "grade", "calc", "answer"],
    elapsed_ms: 1234.5,
    ...overrides,
  };
}

/** A text/event-stream body as the FastAPI endpoint writes it. */
export function buildServerSentEventBody(events: Array<[string, unknown]>): string {
  return events.map(([eventName, data]) => `event: ${eventName}\ndata: ${JSON.stringify(data)}\n\n`).join("");
}

/** A fetch Response whose body arrives in the given pieces, like a slow network. */
export function buildStreamingResponse(bodyPieces: string[], init: ResponseInit = {}): Response {
  const textEncoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const piece of bodyPieces) controller.enqueue(textEncoder.encode(piece));
      controller.close();
    },
  });

  return new Response(body, { status: 200, headers: { "X-Request-ID": "req-123" }, ...init });
}
