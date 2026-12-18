export type AnswerSegment = { kind: "text"; text: string } | { kind: "citation"; position: number };

const CITATION_PATTERN = /\[(\d+)\]/g;

/** Split answer text at [n] markers, the same pattern the backend uses to find cited chunks. */
export function splitAnswerIntoSegments(answerText: string): AnswerSegment[] {
  const segments: AnswerSegment[] = [];
  let textStart = 0;

  for (const match of answerText.matchAll(CITATION_PATTERN)) {
    if (match.index > textStart) segments.push({ kind: "text", text: answerText.slice(textStart, match.index) });
    segments.push({ kind: "citation", position: Number(match[1]) });
    textStart = match.index + match[0].length;
  }
  if (textStart < answerText.length) segments.push({ kind: "text", text: answerText.slice(textStart) });

  return segments;
}
