import { useState, type FormEvent, type KeyboardEvent } from "react";

interface QuestionFormProps {
  isAnswering: boolean;
  asOf: string;
  onAsOfChange: (asOf: string) => void;
  onAsk: (question: string) => void;
}

/** Question box with the reference date. Enter sends, Shift+Enter breaks the line; Korean IME composition is respected. */
export function QuestionForm({ isAnswering, asOf, onAsOfChange, onAsk }: QuestionFormProps) {
  const [question, setQuestion] = useState("");
  const trimmedQuestion = question.trim();

  function submitQuestion(event?: FormEvent) {
    event?.preventDefault();
    if (!trimmedQuestion || isAnswering) return;
    onAsk(trimmedQuestion);
    setQuestion("");
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) submitQuestion(event);
  }

  return (
    <form className="question-form" onSubmit={submitQuestion}>
      <label className="as-of-field">
        <span>기준일</span>
        <input type="date" value={asOf} onChange={(event) => onAsOfChange(event.target.value)} />
        {asOf
          ? <button type="button" className="as-of-clear" onClick={() => onAsOfChange("")}>현행으로</button>
          : <span className="as-of-hint">비우면 현행 약관</span>}
      </label>
      <div className="question-input-row">
        <textarea
          value={question}
          rows={2}
          placeholder="약관·상품설명서에 대해 물어보세요"
          aria-label="질문"
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={submitOnEnter}
        />
        <button type="submit" className="ask-button" disabled={!trimmedQuestion || isAnswering}>
          {isAnswering ? "답변 중" : "질문"}
        </button>
      </div>
    </form>
  );
}
