import { EXAMPLE_QUESTIONS, type ExampleQuestion } from "./exampleQuestionList";

export function ExampleQuestions({ onAsk }: { onAsk: (example: ExampleQuestion) => void }) {
  return (
    <section className="example-questions" aria-label="예시 질문">
      <h2>약관과 상품설명서를 근거로 답해 드려요</h2>
      <p>답변의 번호를 누르면 근거 조항 원문을 나란히 볼 수 있습니다.</p>
      <ul>
        {EXAMPLE_QUESTIONS.map((example) => (
          <li key={example.question}>
            <button type="button" onClick={() => onAsk(example)}>
              <span className="example-kind">{example.kind}</span>
              <span className="example-text">{example.question}</span>
              {example.asOf && <span className="example-as-of">기준일 {example.asOf}</span>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
