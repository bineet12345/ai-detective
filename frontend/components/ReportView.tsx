"use client";
import { useState } from "react";
import { get } from "@/lib/api";
import type { Claim, Evidence, Report } from "@/lib/types";
import { Exhibits } from "./Suspects";

export function ReportView({ report, caseId, onOpen }: { report: Report; caseId: string; onOpen: (e: Evidence) => void }) {
  const [real, setReal] = useState<{ cause: string; distractors: string[] } | null>(null);
  const [problem, setProblem] = useState("");
  const reveal = () => get<typeof real>(`/cases/${caseId}/answer`).then(setReal).catch((e) => setProblem(e.message));
  const list = (claims: Claim[]) => (
    <ul className="claims">
      {claims.map((c, i) => (
        <li key={i}>
          <span>{c.text}{c.unverified_numbers.length > 0 && <em className="problem"> Could not verify: {c.unverified_numbers.join(", ")}.</em>}</span>
          <Exhibits items={report.evidence.filter((e) => c.evidence.includes(e.id))} onOpen={onOpen} />
        </li>
      ))}
    </ul>
  );
  return (
    <section className="report" aria-live="polite">
      <h2>{report.cause}</h2>
      <p className="quiet">{report.solved ? `${report.confidence[0].toUpperCase()}${report.confidence.slice(1)} confidence` : "The team could not prove a cause"}. Used {report.llm_calls} model calls.</p>
      {report.unverified_in_cause?.length > 0 && <p className="problem">Could not verify in the sentence above: {report.unverified_in_cause.join(", ")}.</p>}
      {report.unproven_events?.length > 0 && <p className="problem">The team named {report.unproven_events.join(" and ")}, but no query checked that it happened.</p>}
      <div className="columns">
        {report.claims.length > 0 && <div><h3>Why the team believes it</h3>{list(report.claims)}</div>}
        {report.ruled_out.length > 0 && <div><h3>What it ruled out</h3>{list(report.ruled_out)}</div>}
      </div>
      {report.next_step && <p><strong>Next step.</strong> {report.next_step}</p>}
      {real ? (
        <div className="real">
          <h3>The real cause</h3>
          <p>{real.cause}.</p>
          <p className="quiet">Planted to mislead: {real.distractors.join("; ")}.</p>
        </div>
      ) : <button onClick={reveal}>Check the real cause</button>}
      {problem && <p className="problem">{problem}</p>}
    </section>
  );
}
