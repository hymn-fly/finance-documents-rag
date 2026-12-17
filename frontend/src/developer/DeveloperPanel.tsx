import type { CustomerAnswer } from "../api/types";
import type { ChatTurn } from "../chat/chatState";
import { getStepLabel } from "../chat/stepLabels";

function formatFilters(answer: CustomerAnswer): string {
  const filterEntries = Object.entries(answer.query_filters).filter(([, value]) => value !== null);

  return filterEntries.length ? filterEntries.map(([name, value]) => `${name}=${value}`).join(", ") : "없음";
}

/** Folded "처리 과정" panel for developers: request id (grep it in backend/logs), step times, filters, chunks. */
export function DeveloperPanel({ turn }: { turn: ChatTurn }) {
  const { answer } = turn;
  const longestStepMs = Math.max(1, ...turn.steps.map((step) => step.duration_ms));

  return (
    <details className="developer-panel">
      <summary>처리 과정</summary>
      <dl className="developer-facts">
        <dt>request_id</dt>
        <dd><code>{turn.requestId ?? "—"}</code></dd>
        {turn.asOf && (<><dt>기준일</dt><dd>{turn.asOf}</dd></>)}
        {answer && (
          <>
            <dt>전체 시간</dt>
            <dd>{(answer.elapsed_ms / 1000).toFixed(2)}초</dd>
            <dt>검색 필터</dt>
            <dd>{formatFilters(answer)}</dd>
            <dt>근거 판정</dt>
            <dd>{answer.grade}</dd>
          </>
        )}
      </dl>
      {turn.steps.length > 0 && (
        <ol className="developer-steps">
          {turn.steps.map((step, index) => (
            <li key={index}>
              <span className="developer-step-name">{getStepLabel(step.step)} <code>{step.step}</code></span>
              <span className="developer-step-bar" style={{ width: `${(100 * step.duration_ms) / longestStepMs}%` }} />
              <span className="developer-step-time">{step.duration_ms.toFixed(0)}ms</span>
            </li>
          ))}
        </ol>
      )}
      {answer && Object.keys(answer.cited_chunks_by_position).length > 0 && (
        <table className="developer-chunks">
          <thead><tr><th>#</th><th>chunk_id</th><th>점수</th></tr></thead>
          <tbody>
            {Object.entries(answer.cited_chunks_by_position).map(([position, chunk]) => (
              <tr key={position}>
                <td>{position}</td>
                <td><code>{chunk.payload.chunk_id}</code></td>
                <td>{chunk.score.toFixed(3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  );
}
