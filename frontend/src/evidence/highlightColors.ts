// Highlighter colors pair a citation number with its clause: [1] and the clause it opens share one color.
const HIGHLIGHT_COLOR_COUNT = 5;

export function getHighlightClassName(citationPosition: number): string {
  return `highlight-${((citationPosition - 1) % HIGHLIGHT_COLOR_COUNT) + 1}`;
}
