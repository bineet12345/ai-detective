import type { Report, Step } from "./types";

async function read(response: Response) {
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  throw new Error(typeof body?.detail === "string" ? body.detail : "The server did not respond. Check that Docker is running.");
}

export async function get<T>(path: string): Promise<T> {
  return (await read(await fetch(`/api${path}`))).json();
}

export async function post<T>(path: string, body: unknown): Promise<T> {
  return (await read(await send(path, body))).json();
}

const send = (path: string, body: unknown, signal?: AbortSignal) =>
  fetch(`/api${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });

/** Runs the team and calls onStep each time an agent finishes. */
export async function investigate(caseId: string, suggestion: string, onStep: (s: Step) => void, signal: AbortSignal) {
  const response = await read(await send(`/cases/${caseId}/investigate`, { suggestion: suggestion || null }, signal));
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) throw new Error("The connection closed before the investigation finished. If it completes, it will appear as a saved investigation.");
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop()!;
    for (const block of blocks) {
      const name = block.match(/^event: (.*)$/m)?.[1];
      const data = block.match(/^data: (.*)$/m)?.[1];
      if (!name || !data) continue; // a "still working" message
      if (name === "step") onStep(JSON.parse(data));
      else if (name === "failed") throw new Error(JSON.parse(data).message);
      else return;
    }
  }
}

/** Turns a saved report back into the steps that produced it. */
export function stepsOf(report: Report): Step[] {
  const of = (prefix: string) => report.evidence.filter((e) => e.id.startsWith(prefix));
  return [
    { agent: "first_look", evidence: of("F") },
    { agent: "planner", hypotheses: report.hypotheses },
    ...report.hypotheses.map((h): Step => ({ agent: "investigator", evidence: of(`${h.id}.`) })),
    { agent: "skeptic", review: { verdicts: report.verdicts, main_cause: report.main_cause ?? null } },
    { agent: "reporter", report },
  ];
}
