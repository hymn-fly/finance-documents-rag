import { Fragment } from "react";

import type { RetrievedChunk } from "../api/types";
import { getHighlightClassName } from "./highlightColors";

interface EvidencePanelProps {
  citedChunksByPosition: Record<string, RetrievedChunk>;
  selectedPosition: number | null;
  basisQuotes: string[];
  onSelectCitation: (position: number) => void;
  onClose: () => void;
}

function formatDocumentTitle(chunk: RetrievedChunk): string {
  const { issuer, product, doc_type } = chunk.payload;

  return [issuer, product, doc_type].filter(Boolean).join(" ") || chunk.payload.doc_id;
}

function formatEffectiveDate(chunk: RetrievedChunk): string {
  const effectiveFrom = chunk.payload.effective_from?.slice(0, 10);

  return effectiveFrom ? `시행 ${effectiveFrom}` : "시행일 표시 없음";
}

/** Where the quote is in the text, ignoring whitespace: PDF line breaks leave spaces inside words ("의료 비"). */
function findQuoteRange(text: string, quote: string): [start: number, end: number] | null {
  const textPositions = [...text.matchAll(/\S/g)].map((match) => match.index);
  const compactQuote = quote.replace(/\s/g, "");
  const compactStart = text.replace(/\s/g, "").indexOf(compactQuote);
  if (!compactQuote || compactStart === -1) return null;

  return [textPositions[compactStart], textPositions[compactStart + compactQuote.length - 1] + 1];
}

/** Character ranges of the quotes found in the text, in order and with overlaps merged. */
function findQuoteRanges(text: string, quotes: string[]): Array<[start: number, end: number]> {
  const ranges = quotes
    .map((quote) => findQuoteRange(text, quote))
    .filter((range) => range !== null)
    .sort(([left], [right]) => left - right);

  return ranges.reduce<Array<[number, number]>>((merged, [start, end]) => {
    const previous = merged.at(-1);
    if (previous && start <= previous[1]) previous[1] = Math.max(previous[1], end);
    else merged.push([start, end]);
    return merged;
  }, []);
}

/** Clause text with the calculations' quoted sentences marked, when the quotes are taken from this clause. */
function ClauseText({ text, basisQuotes }: { text: string; basisQuotes: string[] }) {
  const ranges = findQuoteRanges(text, basisQuotes);

  return (
    <p className="clause-text">
      {ranges.map(([start, end], index) => (
        <Fragment key={start}>
          {text.slice(ranges[index - 1]?.[1] ?? 0, start)}
          <mark>{text.slice(start, end)}</mark>
        </Fragment>
      ))}
      {text.slice(ranges.at(-1)?.[1] ?? 0)}
    </p>
  );
}

/** The terms side of the comparison: the clause a citation number points to, in the same highlighter color. */
export function EvidencePanel({ citedChunksByPosition, selectedPosition, basisQuotes, onSelectCitation, onClose }: EvidencePanelProps) {
  const selectedChunk = selectedPosition === null ? undefined : citedChunksByPosition[String(selectedPosition)];
  const citedPositions = Object.keys(citedChunksByPosition).map(Number);

  return (
    <aside className={`evidence-panel${selectedChunk ? " is-open" : ""}`} aria-label="근거 원문">
      {!selectedChunk && (
        <div className="evidence-empty">
          <p className="evidence-empty-title">근거 원문</p>
          <p>답변의 번호 <span className="citation-sample highlight-1">1</span> 을 누르면 해당 약관 조항이 여기에 펼쳐집니다.</p>
        </div>
      )}

      {selectedChunk && selectedPosition !== null && (
        <>
          <div className="evidence-toolbar">
            <div className="evidence-tabs" role="tablist" aria-label="인용 번호">
              {citedPositions.map((position) => (
                <button
                  key={position}
                  type="button"
                  role="tab"
                  aria-selected={position === selectedPosition}
                  className={`citation ${getHighlightClassName(position)}${position === selectedPosition ? " is-selected" : ""}`}
                  onClick={() => onSelectCitation(position)}
                >
                  {position}
                </button>
              ))}
            </div>
            <button type="button" className="evidence-close" aria-label="원문 닫기" onClick={onClose}>닫기</button>
          </div>

          <article className={`clause ${getHighlightClassName(selectedPosition)}`}>
            <p className="clause-document">{formatDocumentTitle(selectedChunk)}</p>
            <h2 className="clause-heading">
              <span className="clause-marker">{selectedChunk.payload.article}</span>
              {selectedChunk.payload.article_title && ` ${selectedChunk.payload.article_title}`}
            </h2>
            <p className="clause-meta">
              {formatEffectiveDate(selectedChunk)} · {selectedChunk.payload.page_start}쪽
              {selectedChunk.payload.synthetic_degraded && " · 교육용 재현본"}
            </p>
            <ClauseText text={selectedChunk.payload.text} basisQuotes={basisQuotes} />
            <p className="clause-source"><code>{selectedChunk.payload.chunk_id}</code></p>
          </article>
        </>
      )}
    </aside>
  );
}
