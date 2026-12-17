interface AnswerNoticesProps {
  notices: string[];
  escalationMessage: string;
}

/** Customer notices from the policy (masked personal information, relaxed filters, AI disclosure) and the hand-off. */
export function AnswerNotices({ notices, escalationMessage }: AnswerNoticesProps) {
  return (
    <>
      {escalationMessage && (
        <div className="escalation-card" role="note">
          <strong className="escalation-title">상담사 연결 안내</strong>
          <p>{escalationMessage}</p>
        </div>
      )}
      {notices.length > 0 && (
        <ul className="notice-list" aria-label="안내">
          {notices.map((notice) => (
            <li key={notice}>{notice}</li>
          ))}
        </ul>
      )}
    </>
  );
}
