import type { Evidence, Hypothesis, Verdict } from "@/lib/types";

const LABEL = { culprit: "Main cause", supported: "Partly true", rejected: "Ruled out", unclear: "Not proven", testing: "Testing", tested: "Waiting for the skeptic" };

/** The line-up: every cause the team considered, and what happened to it. */
export function Suspects({ hypotheses, evidence, verdicts, mainCause, live, onOpen }: {
  hypotheses: Hypothesis[]; evidence: Evidence[]; verdicts: Verdict[]; mainCause: string | null; live: boolean; onOpen: (e: Evidence) => void;
}) {
  return (
    <ol className="suspects">
      {hypotheses.map((h) => {
        const own = evidence.filter((e) => e.id.startsWith(`${h.id}.`));
        const verdict = verdicts.find((v) => v.id === h.id);
        const state = mainCause === h.id ? "culprit" : verdict?.verdict ?? (own.length ? "tested" : "testing");
        return (
          <li key={h.id} className={`suspect ${state}`}>
            <p className="stamp">{!verdict && !live ? "Not reviewed" : LABEL[state]}</p>
            <h3>{h.claim}</h3>
            {h.from_user && <p className="quiet">Your idea</p>}
            {verdict && <p>{verdict.reason}</p>}
            {own.length > 0 && <Exhibits items={own} onOpen={onOpen} />}
          </li>
        );
      })}
    </ol>
  );
}

export function Exhibits({ items, onOpen }: { items: Evidence[]; onOpen: (e: Evidence) => void }) {
  return (
    <p className="exhibits">
      {items.map((e) => (
        <button key={e.id} className={`tag ${e.error ? "failed" : ""}`} onClick={() => onOpen(e)} title={e.purpose}>
          {e.id}{e.error ? " failed" : ""}
        </button>
      ))}
    </p>
  );
}
