import { useEffect, useRef, useState } from "react";

import { ChatTurnView } from "./chat/ChatTurnView";
import { ExampleQuestions } from "./chat/ExampleQuestions";
import { QuestionForm } from "./chat/QuestionForm";
import { useChatTurns } from "./chat/useChatTurns";
import { EvidencePanel } from "./evidence/EvidencePanel";

interface CitationSelection {
  turnId: string;
  position: number;
}

export function App() {
  const { turns, isAnswering, askQuestion, retryTurn } = useChatTurns();
  const [asOf, setAsOf] = useState("");
  const [citationSelection, setCitationSelection] = useState<CitationSelection | null>(null);
  const conversationEndRef = useRef<HTMLDivElement>(null);

  // Follow the newest answer as it streams in.
  const lastTurn = turns.at(-1);
  useEffect(() => {
    conversationEndRef.current?.scrollIntoView?.({ block: "end" });
  }, [turns.length, lastTurn?.streamedText.length, lastTurn?.status]);

  const selectedTurn = turns.find((turn) => turn.id === citationSelection?.turnId);
  const selectedAnswer = selectedTurn?.answer;

  return (
    <div className="app">
      <header className="app-header">
        <h1>약관 상담</h1>
        <p>금융 약관·상품설명서 근거 답변</p>
      </header>

      <main className="workspace">
        <section className="conversation" aria-label="대화">
          <div className="conversation-scroll">
            {turns.length === 0 && (
              <ExampleQuestions
                onAsk={(example) => {
                  setAsOf(example.asOf ?? "");
                  askQuestion(example.question, example.asOf);
                }}
              />
            )}
            {turns.map((turn) => (
              <ChatTurnView
                key={turn.id}
                turn={turn}
                selectedPosition={citationSelection?.turnId === turn.id ? citationSelection.position : null}
                onSelectCitation={(turnId, position) => setCitationSelection({ turnId, position })}
                onRetry={retryTurn}
              />
            ))}
            <div ref={conversationEndRef} />
          </div>
          <QuestionForm
            isAnswering={isAnswering}
            asOf={asOf}
            onAsOfChange={setAsOf}
            onAsk={(question) => askQuestion(question, asOf || null)}
          />
        </section>

        <EvidencePanel
          citedChunksByPosition={selectedAnswer?.cited_chunks_by_position ?? {}}
          selectedPosition={citationSelection?.position ?? null}
          basisQuotes={selectedAnswer?.calculations.map((calculation) => calculation.basis_quote) ?? []}
          onSelectCitation={(position) => citationSelection && setCitationSelection({ ...citationSelection, position })}
          onClose={() => setCitationSelection(null)}
        />
      </main>
    </div>
  );
}
