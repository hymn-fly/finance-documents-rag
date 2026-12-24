import type { CalculationOutcome } from "../api/types";

function formatCalculatedValue(value: number, unit: string): string {
  return `${value.toLocaleString("ko-KR")}${unit}`;
}

/** The case name is the card's title, so the calculator's name moves up here. */
function formatKicker(status: string, calculation: CalculationOutcome): string {
  return calculation.case_label && calculation.tool_label ? `${status} · ${calculation.tool_label}` : status;
}

/** The deterministic calculator's result: value, steps and the clause its inputs came from; or why it did not run. */
export function CalculationCard({ calculation }: { calculation: CalculationOutcome }) {
  const { result } = calculation;
  const title = calculation.case_label || calculation.tool_label || "계산";

  if (result.value === null) {
    return (
      <section className="calculation-card is-declined" aria-label={`${title} 계산`}>
        <header className="calculation-header">
          <span className="calculation-kicker">{formatKicker("계산하지 않음", calculation)}</span>
          <h3>{title}</h3>
        </header>
        <p className="calculation-reason">{result.abstain_reason}</p>
      </section>
    );
  }

  return (
    <section className="calculation-card" aria-label={`${title} 계산`}>
      <header className="calculation-header">
        <span className="calculation-kicker">{formatKicker("계산 과정", calculation)}</span>
        <h3>{title}</h3>
      </header>
      <p className="calculation-value">{formatCalculatedValue(result.value, result.unit)}</p>
      {result.steps.length > 0 && (
        <ol className="calculation-steps">
          {result.steps.map((step, index) => (
            <li key={index}>{step}</li>
          ))}
        </ol>
      )}
      {(calculation.basis_article || calculation.basis_quote) && (
        <blockquote className="calculation-basis">
          {calculation.basis_article && <cite>{calculation.basis_article}</cite>}
          {calculation.basis_quote && <p>{calculation.basis_quote}</p>}
        </blockquote>
      )}
      {result.uses_law_constants && <p className="calculation-footnote">세율·한도 등 법령 상수를 사용했습니다.</p>}
    </section>
  );
}
