import { CalculationCard } from "../calculation/CalculationCard";
import { DeveloperPanel } from "../developer/DeveloperPanel";
import { AnswerNotices } from "./AnswerNotices";
import { AnswerProgressView } from "./AnswerProgressView";
import { AnswerText } from "./AnswerText";
import type { ChatTurn } from "./chatState";

interface ChatTurnViewProps {
  turn: ChatTurn;
  selectedPosition: number | null;
  onSelectCitation: (turnId: string, position: number) => void;
  onRetry: (turn: ChatTurn) => void;
}

function TurnErrorView({ turn, onRetry }: { turn: ChatTurn; onRetry: (turn: ChatTurn) => void }) {
  return (
    <div className="answer-error" role="alert">
      <p>{turn.errorMessage}</p>
      {turn.requestId && <p className="answer-error-id">문의 번호 <code>{turn.requestId}</code></p>}
      <button type="button" className="retry-button" onClick={() => onRetry(turn)}>다시 시도</button>
    </div>
  );
}

export function ChatTurnView({ turn, selectedPosition, onSelectCitation, onRetry }: ChatTurnViewProps) {
  const { answer } = turn;
  const citedPositions = new Set(Object.keys(answer?.cited_chunks_by_position ?? {}).map(Number));
  const isWaitingForText = turn.status === "streaming" && !turn.streamedText;

  return (
    <article className="chat-turn">
      <div className="question-bubble">
        {turn.asOf && <span className="question-as-of">기준일 {turn.asOf}</span>}
        <p>{turn.question}</p>
      </div>

      <div className={`answer-block${answer?.abstained ? " is-abstained" : ""}`}>
        {answer?.abstained && <span className="answer-badge">근거 없음</span>}
        {isWaitingForText && <AnswerProgressView steps={turn.steps} />}
        {turn.streamedText && (
          <AnswerText
            text={turn.streamedText}
            citedPositions={citedPositions}
            selectedPosition={selectedPosition}
            isStreaming={turn.status === "streaming"}
            onSelectCitation={(position) => onSelectCitation(turn.id, position)}
          />
        )}
        {turn.status === "error" && <TurnErrorView turn={turn} onRetry={onRetry} />}
        {answer?.calculations.map((calculation, index) => <CalculationCard key={index} calculation={calculation} />)}
        {answer && <AnswerNotices notices={answer.notices} escalationMessage={answer.escalation_message} />}
        {turn.status !== "streaming" && <DeveloperPanel turn={turn} />}
      </div>
    </article>
  );
}
