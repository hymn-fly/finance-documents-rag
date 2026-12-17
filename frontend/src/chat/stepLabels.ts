// Customer-facing names of the answer graph's steps (backend/agent/agent_graph.py).
const STEP_LABELS: Record<string, string> = {
  preprocess: "질문 확인",
  selfquery: "검색 조건 파악",
  retrieve: "약관 검색",
  grade: "근거 확인",
  retry: "다시 찾기",
  rewrite: "검색어 보완",
  calc: "계산",
  answer: "답변 작성",
  abstain: "답변 정리",
};

// What the customer waits for after each finished step.
const NEXT_STEP_MESSAGES: Record<string, string> = {
  preprocess: "어떤 문서를 찾을지 정하고 있어요",
  selfquery: "약관과 설명서를 찾고 있어요",
  retrieve: "찾은 조항이 질문에 맞는지 확인하고 있어요",
  grade: "필요한 계산이 있는지 보고 있어요",
  retry: "검색어를 보완하고 있어요",
  rewrite: "약관과 설명서를 다시 찾고 있어요",
  calc: "답변을 쓰고 있어요",
};

export function getStepLabel(step: string): string {
  return STEP_LABELS[step] ?? step;
}

export function getWaitingMessage(lastFinishedStep: string | undefined): string {
  if (!lastFinishedStep) return "질문을 확인하고 있어요";

  return NEXT_STEP_MESSAGES[lastFinishedStep] ?? "답변을 정리하고 있어요";
}
