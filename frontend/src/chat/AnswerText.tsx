import { getHighlightClassName } from "../evidence/highlightColors";
import { splitAnswerIntoSegments } from "./citations";

interface AnswerTextProps {
  text: string;
  citedPositions: Set<number>;
  selectedPosition: number | null;
  isStreaming: boolean;
  onSelectCitation: (position: number) => void;
}

/** Answer text with [n] as highlighter buttons; a number without a cited clause stays plain text. */
export function AnswerText({ text, citedPositions, selectedPosition, isStreaming, onSelectCitation }: AnswerTextProps) {
  return (
    <p className="answer-text">
      {splitAnswerIntoSegments(text).map((segment, index) => {
        if (segment.kind === "text") return <span key={index}>{segment.text}</span>;
        if (!citedPositions.has(segment.position)) return <span key={index} className="citation-plain">[{segment.position}]</span>;

        const isSelected = segment.position === selectedPosition;
        return (
          <button
            key={index}
            type="button"
            className={`citation ${getHighlightClassName(segment.position)}${isSelected ? " is-selected" : ""}`}
            aria-pressed={isSelected}
            aria-label={`근거 ${segment.position} 원문 보기`}
            onClick={() => onSelectCitation(segment.position)}
          >
            {segment.position}
          </button>
        );
      })}
      {isStreaming && <span className="typing-caret" aria-hidden="true" />}
    </p>
  );
}
