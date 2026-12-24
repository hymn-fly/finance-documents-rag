// Mirrors of the FastAPI response models (backend/agent/schemas.py, backend/index/schemas.py).

export type EvidenceVerdict = "sufficient" | "insufficient" | "none";

export interface QueryFilters {
  doc_type: string | null;
  issuer: string | null;
  product: string | null;
  generation: string | null;
  effective_on: string | null;
}

export interface ChunkPayload {
  chunk_id: string;
  doc_id: string;
  text: string;
  article: string;
  article_title: string;
  page_start: number;
  page_end: number;
  doc_type: string;
  issuer: string;
  product: string;
  generation: string;
  effective_from: string | null;
  effective_to: string | null;
  review_expiry: string | null;
  synthetic_degraded: boolean;
}

export interface RetrievedChunk {
  score: number;
  payload: ChunkPayload;
}

export interface CalculationResult {
  value: number | null;
  unit: string;
  steps: string[];
  warnings: string[];
  abstain_reason: string | null;
  uses_law_constants: boolean;
}

export interface CalculationOutcome {
  case_label: string;
  tool: string;
  tool_label: string;
  params: Record<string, unknown>;
  basis_article: string;
  basis_quote: string;
  missing: string[];
  result: CalculationResult;
}

export interface CustomerAnswer {
  question: string;
  answer: string;
  abstained: boolean;
  grade: EvidenceVerdict;
  query_filters: QueryFilters;
  // JSON object keys are strings: "1", "2", ...
  cited_chunks_by_position: Record<string, RetrievedChunk>;
  calculations: CalculationOutcome[];
  escalation_message: string;
  notices: string[];
  trace: string[];
  elapsed_ms: number;
}

export interface AnswerProgress {
  step: string;
  duration_ms: number;
}

export interface CustomerQuestionRequest {
  question: string;
  as_of: string | null;
}

export type AnswerStreamEvent =
  | { type: "request_id"; requestId: string }
  | { type: "progress"; progress: AnswerProgress }
  | { type: "token"; text: string }
  | { type: "answer"; answer: CustomerAnswer }
  | { type: "error"; message: string; requestId: string | null };
