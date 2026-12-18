import type { AnswerProgress, AnswerStreamEvent, CustomerAnswer } from "../api/types";

export type TurnStatus = "streaming" | "done" | "error";

/** One question and its answer. Turns are independent: nothing from an earlier turn is sent with a later one. */
export interface ChatTurn {
  id: string;
  question: string;
  asOf: string | null;
  status: TurnStatus;
  requestId: string | null;
  steps: AnswerProgress[];
  streamedText: string;
  answer: CustomerAnswer | null;
  errorMessage: string | null;
}

export type ChatAction =
  | { type: "turn_started"; turnId: string; question: string; asOf: string | null }
  | { type: "turn_restarted"; turnId: string }
  | { type: "stream_event"; turnId: string; event: AnswerStreamEvent };

function createStreamingTurn(turnId: string, question: string, asOf: string | null): ChatTurn {
  return {
    id: turnId, question, asOf, status: "streaming", requestId: null,
    steps: [], streamedText: "", answer: null, errorMessage: null,
  };
}

function applyStreamEventToTurn(turn: ChatTurn, event: AnswerStreamEvent): ChatTurn {
  switch (event.type) {
    case "request_id":
      return { ...turn, requestId: event.requestId };
    case "progress":
      return { ...turn, steps: [...turn.steps, event.progress] };
    case "token":
      return { ...turn, streamedText: turn.streamedText + event.text };
    case "answer":
      // The final answer replaces the streamed text: it is the canonical version.
      return { ...turn, status: "done", answer: event.answer, streamedText: event.answer.answer };
    case "error":
      return { ...turn, status: "error", errorMessage: event.message, requestId: event.requestId ?? turn.requestId };
  }
}

export function reduceChatTurns(turns: ChatTurn[], action: ChatAction): ChatTurn[] {
  switch (action.type) {
    case "turn_started":
      return [...turns, createStreamingTurn(action.turnId, action.question, action.asOf)];
    case "turn_restarted":
      return turns.map((turn) => (turn.id === action.turnId ? createStreamingTurn(turn.id, turn.question, turn.asOf) : turn));
    case "stream_event":
      return turns.map((turn) => (turn.id === action.turnId ? applyStreamEventToTurn(turn, action.event) : turn));
  }
}
