"use client";
import { useState } from "react";
import { post } from "@/lib/api";
import type { Answer } from "@/lib/types";
import { ResultTable } from "./EvidencePanel";

/** Follow-up questions, answered by the single SQL agent. */
export function AskBox({ caseId }: { caseId: string }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [asked, setAsked] = useState<{ question: string; answer: Answer }[]>([]);
  const ask = async (e: React.FormEvent) => {
    e.preventDefault();
    const question = text.trim();
    if (question.length < 3) return;
    setBusy(true); setProblem("");
    try {
      const answer = await post<Answer>(`/cases/${caseId}/ask`, { question });
      setAsked((a) => [{ question, answer }, ...a]); setText("");
    } catch (error) { setProblem((error as Error).message); }
    setBusy(false);
  };
  return (
    <section className="ask">
      <h2>Ask about the numbers</h2>
      <form onSubmit={ask}>
        <label htmlFor="question">Your question</label>
        <input id="question" value={text} onChange={(e) => setText(e.target.value)} maxLength={500} placeholder="How many orders were cancelled in May 2026?" />
        <button disabled={busy || text.trim().length < 3}>{busy ? "Asking" : "Ask"}</button>
      </form>
      {problem && <p className="problem" role="alert">{problem}</p>}
      {asked.map(({ question, answer }, i) => (
        <article key={asked.length - i}>
          <h3>{question}</h3>
          <p>{answer.answer}</p>
          {answer.unverified_numbers.length > 0 && <p className="problem">Could not verify: {answer.unverified_numbers.join(", ")}.</p>}
          {answer.sql && <details><summary>Show the result and query</summary><ResultTable {...answer} /><pre>{answer.sql}</pre></details>}
        </article>
      ))}
    </section>
  );
}
