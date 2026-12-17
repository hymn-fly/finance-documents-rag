export interface ExampleQuestion {
  kind: string;
  question: string;
  asOf: string | null;
}

// One question per answer path: a clause, a reference date, a calculation, and one the documents cannot answer.
export const EXAMPLE_QUESTIONS: ExampleQuestion[] = [
  {
    kind: "조항",
    question: "하나은행 여신거래기본약관(가계용) 제7조 제2항에서, 은행은 기한의 이익 상실일 며칠 전까지 채무자에게 통지해야 하나요?",
    asOf: null,
  },
  {
    kind: "기준일",
    question: "하나은행 여신거래기본약관에서 기한의 이익 상실 사전 통지는 며칠 전까지인가요?",
    asOf: "2013-07-01",
  },
  {
    kind: "계산",
    question: "하나은행 3년 만기 주담대를 2년 후 1억원 상환하면 중도상환해약금은?(요율 1.4%)",
    asOf: null,
  },
  {
    kind: "근거 없음",
    question: "ABL 인터넷암보험Ⅲ를 5년 뒤 해지하면 해약환급금을 정확히 얼마 받나요?",
    asOf: null,
  },
];
