"use client";
import { useCallback, useEffect, useState } from "react";
import { CaseView } from "@/components/CaseView";
import { get } from "@/lib/api";
import { caseName, percent } from "@/lib/format";
import type { Case } from "@/lib/types";

export default function Home() {
  const [cases, setCases] = useState<Case[] | null>(null);
  const [chosen, setChosen] = useState("case_04");
  const load = useCallback(() => get<Case[]>("/cases").then(setCases), []);

  useEffect(() => {
    // The first start creates the data, so keep trying until the API answers
    let timer: ReturnType<typeof setTimeout>;
    const attempt = () => { load().catch(() => { timer = setTimeout(attempt, 3000); }); };
    attempt();
    return () => clearTimeout(timer);
  }, [load]);

  const info = cases?.find((c) => c.case_id === chosen);
  if (!cases || !info) return (
    <div className="waiting">
      <h1>AI Detective</h1>
      <p role="status"><span className="pulse" />Waiting for the data. The first start takes a few minutes.</p>
    </div>
  );
  return (
    <div className="layout">
      <nav aria-label="Cases">
        <p className="brand">AI Detective</p>
        <p className="quiet">A team of AI agents works out why sales dropped, and shows the proof.</p>
        <label className="pick">
          <span>Case</span>
          <select value={chosen} onChange={(e) => setChosen(e.target.value)}>
            {cases.map((c) => <option key={c.case_id} value={c.case_id}>{caseName(c.case_id)}: {c.question}</option>)}
          </select>
        </label>
        <ul>
          {cases.map((c) => (
            <li key={c.case_id}>
              <button aria-current={c.case_id === chosen} onClick={() => setChosen(c.case_id)}>
                <span><b>{caseName(c.case_id)}</b><b>{percent(c.net_revenue.change_pct)}</b></span>
                {c.question}
                {c.has_report && <i>Investigated</i>}
              </button>
            </li>
          ))}
        </ul>
      </nav>
      <CaseView key={info.case_id} info={info} onSaved={load} />
    </div>
  );
}
