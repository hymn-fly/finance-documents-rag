import type { AnswerProgress } from "../api/types";
import { getStepLabel, getWaitingMessage } from "./stepLabels";

/** What the agent is doing now, with the steps already done as a quiet trail. */
export function AnswerProgressView({ steps }: { steps: AnswerProgress[] }) {
  const lastStep = steps.at(-1)?.step;

  return (
    <div className="answer-progress" role="status" aria-live="polite">
      <span className="progress-spinner" aria-hidden="true" />
      <span className="progress-message">{getWaitingMessage(lastStep)}</span>
      {steps.length > 0 && (
        <ol className="progress-trail">
          {steps.map((step, index) => (
            <li key={index}>{getStepLabel(step.step)}</li>
          ))}
        </ol>
      )}
    </div>
  );
}
