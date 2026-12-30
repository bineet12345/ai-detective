"use client";
import { useEffect, useReducer, useRef, useState } from "react";
import { get, investigate, stepsOf } from "@/lib/api";
import { percent, rupees, shortDate } from "@/lib/format";
import type { Case, Day, Evidence, Hypothesis, Report, Step, Verdict } from "@/lib/types";
import { AskBox } from "./AskBox";
import { EvidencePanel } from "./EvidencePanel";
import { ReportView } from "./ReportView";
import { RevenueChart } from "./RevenueChart";
import { Exhibits, Suspects } from "./Suspects";

type Board = { hypotheses: Hypothesis[]; evidence: Evidence[]; verdicts: Verdict[]; mainCause: string | null; report: Report | null; doing: string };
const EMPTY: Board = { hypotheses: [], evidence: [], verdicts: [], mainCause: null, report: null, doing: "" };

/** Live runs and replays both go through here, so they always look the same. */
function board(state: Board, step: Step | "start" | "clear"): Board {
  if (step === "clear") return EMPTY;
  if (step === "start") return { ...EMPTY, doing: "Measuring the change" };
  const hypotheses = [...state.hypotheses, ...(step.hypotheses ?? [])];
  const evidence = [...state.evidence, ...(step.evidence ?? [])];
  const waiting = hypotheses.filter((h) => !evidence.some((e) => e.id.startsWith(`${h.id}.`))).length;
  // A skeptic's second review replaces its first opinion of the same cause
  const reviewed = step.review?.verdicts ?? [];
  const verdicts = [...state.verdicts.filter((v) => !reviewed.some((r) => r.id === v.id)), ...reviewed];
  const doing = {
    first_look: "The planner is thinking of possible causes",
    planner: `Investigators are testing ${waiting} causes`,
    investigator: waiting ? `Investigators are testing ${waiting} more` : "The skeptic is checking the evidence",
    skeptic: waiting ? "The skeptic asked for more proof" : "The reporter is writing the conclusion",
    reporter: "",
  }[step.agent];
  return { hypotheses, evidence, verdicts, doing, report: step.report ?? state.report, mainCause: step.review ? step.review.main_cause : state.mainCause };
}

/** Old reports do not name the main cause, so take the supported one the report cites. */
function culprit(b: Board) {
  if (b.mainCause || !b.report?.solved) return b.mainCause;
  const cited = b.report.claims.flatMap((c) => c.evidence);
  return b.verdicts.find((v) => v.verdict === "supported" && cited.some((id) => id.startsWith(`${v.id}.`)))?.id ?? null;
}

const pause = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve) => { const t = setTimeout(resolve, ms); signal.addEventListener("abort", () => { clearTimeout(t); resolve(); }); });

export function CaseView({ info, onSaved }: { info: Case; onSaved: () => void }) {
  const [days, setDays] = useState<Day[]>([]);
  const [state, send] = useReducer(board, EMPTY);
  const [mode, setMode] = useState<"idle" | "live" | "replay">("idle");
  const [problem, setProblem] = useState("");
  const [idea, setIdea] = useState("");
  const [open, setOpen] = useState<Evidence | null>(null);
  const run = useRef<AbortController | null>(null);

  useEffect(() => {
    get<Day[]>(`/cases/${info.case_id}/revenue`).then(setDays).catch((e) => setProblem(e.message));
    return () => run.current?.abort();
  }, [info.case_id]);

  const begin = async (next: "live" | "replay", work: (signal: AbortSignal) => Promise<void>) => {
    run.current?.abort();
    const control = (run.current = new AbortController());
    setProblem(""); setMode(next); send("start");
    try { await work(control.signal); } catch (e) { if (!control.signal.aborted) setProblem((e as Error).message); }
    if (!control.signal.aborted) setMode("idle");
  };
  const live = () => begin("live", async (signal) => {
    await investigate(info.case_id, idea.trim(), send, signal);
    onSaved();
  });
  const replay = () => begin("replay", async (signal) => {
    const quick = matchMedia("(prefers-reduced-motion: reduce)").matches;
    for (const step of stepsOf(await get<Report>(`/cases/${info.case_id}/report`))) {
      if (!quick) await pause(step.agent === "investigator" ? 700 : 1300, signal);
      if (signal.aborted) return;
      send(step);
    }
  });

  const { before, after, change_pct } = info.net_revenue;
  const firstLook = state.evidence.filter((e) => e.id.startsWith("F"));
  const busy = mode !== "idle";
  return (
    <main>
      <h1>{info.question}</h1>
      <p className="lead">
        Net revenue went from {rupees(before)} to {rupees(after)}, a change of <strong>{percent(change_pct)}</strong>,
        comparing the 28 days before {shortDate(info.after_start)} with the 28 days after.
      </p>
      {days.length > 0 && <RevenueChart info={info} days={days} />}

      <section className="start">
        <div className="buttons">
          {info.has_report && <button className="main" onClick={replay} disabled={busy}>Replay the investigation</button>}
          <button className={info.has_report ? "" : "main"} onClick={live} disabled={busy}>{info.has_report ? "Investigate again" : "Investigate"}</button>
          <label>
            <span>Suggest a cause to test (optional)</span>
            <input value={idea} onChange={(e) => setIdea(e.target.value)} disabled={busy} maxLength={300} placeholder="Did a competitor lower its prices?" />
          </label>
        </div>
        <p className="quiet">{info.has_report ? "A replay is free. " : ""}A new investigation takes a few minutes and uses your model limit.</p>
      </section>
      {problem && <p className="problem" role="alert">{problem}</p>}

      {(busy || state.evidence.length > 0) && (
        <section className="board">
          <header>
            <h2>Possible causes</h2>
            <p role="status">{busy && state.doing && <><span className="pulse" />{state.doing}</>}</p>
          </header>
          {firstLook.length > 0 && <div className="first"><span>First look at the numbers</span><Exhibits items={firstLook} onOpen={setOpen} /></div>}
          <Suspects hypotheses={state.hypotheses} evidence={state.evidence} verdicts={state.verdicts} mainCause={culprit(state)} live={busy} onOpen={setOpen} />
        </section>
      )}
      {state.report && <ReportView key={state.report.cause} report={state.report} caseId={info.case_id} onOpen={setOpen} />}
      <AskBox caseId={info.case_id} />
      <EvidencePanel evidence={open} onClose={() => setOpen(null)} />
    </main>
  );
}
