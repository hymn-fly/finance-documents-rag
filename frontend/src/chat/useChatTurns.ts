import { useCallback, useReducer } from "react";

import { streamCustomerAnswer } from "../api/answerClient";
import { reduceChatTurns, type ChatTurn } from "./chatState";

let nextTurnNumber = 1;

function createTurnId(): string {
  return `turn-${nextTurnNumber++}`;
}

/** Chat turns kept in memory only: a reload starts an empty conversation. */
export function useChatTurns() {
  const [turns, dispatch] = useReducer(reduceChatTurns, []);

  const streamAnswerIntoTurn = useCallback(async (turnId: string, question: string, asOf: string | null) => {
    for await (const event of streamCustomerAnswer({ question, as_of: asOf })) {
      dispatch({ type: "stream_event", turnId, event });
    }
  }, []);

  const askQuestion = useCallback((question: string, asOf: string | null) => {
    const turnId = createTurnId();
    dispatch({ type: "turn_started", turnId, question, asOf });
    void streamAnswerIntoTurn(turnId, question, asOf);
  }, [streamAnswerIntoTurn]);

  const retryTurn = useCallback((turn: ChatTurn) => {
    dispatch({ type: "turn_restarted", turnId: turn.id });
    void streamAnswerIntoTurn(turn.id, turn.question, turn.asOf);
  }, [streamAnswerIntoTurn]);

  const isAnswering = turns.some((turn) => turn.status === "streaming");

  return { turns, isAnswering, askQuestion, retryTurn };
}
