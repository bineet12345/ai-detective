export type Case = {
  case_id: string;
  question: string;
  scope: { state?: string };
  before_start: string;
  before_end: string;
  after_start: string;
  after_end: string;
  net_revenue: { before: number; after: number; change_pct: number };
  has_report: boolean;
};

export type Day = { day: string; net_revenue: number | string; orders: number };

export type Hypothesis = { id: string; claim: string; test: string; from_user?: boolean };
export type Verdict = { id: string; verdict: "supported" | "rejected" | "unclear"; reason: string };

export type Evidence = {
  id: string;
  purpose: string;
  sql: string;
  columns: string[];
  rows: Record<string, string | number | null>[];
  truncated: boolean;
  error: string | null;
};

export type Claim = { text: string; evidence: string[]; unverified_numbers: string[] };

export type Report = {
  solved: boolean;
  cause: string;
  confidence: "high" | "medium" | "low";
  claims: Claim[];
  ruled_out: Claim[];
  next_step: string;
  unverified_in_cause: string[];
  unproven_events: string[];
  main_cause: string | null;
  hypotheses: Hypothesis[];
  verdicts: Verdict[];
  evidence: Evidence[];
  llm_calls: number;
  tokens: number;
};

/** One finished step of an agent, live or replayed. */
export type Step = {
  agent: "first_look" | "planner" | "investigator" | "skeptic" | "reporter";
  hypotheses?: Hypothesis[];
  evidence?: Evidence[];
  review?: { verdicts: Verdict[]; main_cause: string | null };
  report?: Report;
};

export type Answer = {
  status: "answered" | "cannot_answer" | "failed";
  answer: string;
  sql: string | null;
  columns: string[];
  rows: Evidence["rows"];
  truncated: boolean;
  unverified_numbers: string[];
};
