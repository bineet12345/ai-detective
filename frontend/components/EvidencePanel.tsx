"use client";
import { useEffect, useRef } from "react";
import { cell, columnName, isNumeric } from "@/lib/format";
import type { Evidence } from "@/lib/types";

export function ResultTable({ columns, rows, truncated }: Pick<Evidence, "columns" | "rows" | "truncated">) {
  if (!rows.length) return <p className="quiet">The query found no rows.</p>;
  return (
    <div className="scroll">
      <table>
        <thead><tr>{columns.map((c) => <th key={c} className={isNumeric(rows[0][c]) ? "num" : ""}>{columnName(c)}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => <tr key={i}>{columns.map((c) => <td key={c} className={isNumeric(r[c]) ? "num" : ""}>{cell(r[c])}</td>)}</tr>)}
        </tbody>
      </table>
      {truncated && <p className="quiet">Only the first rows are shown.</p>}
    </div>
  );
}

/** A side panel with the result and the exact SQL behind one piece of evidence. */
export function EvidencePanel({ evidence, onClose }: { evidence: Evidence | null; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (evidence) dialog.current?.showModal();
    else dialog.current?.close();
  }, [evidence]);
  return (
    <dialog ref={dialog} className="panel" onClose={onClose} onClick={(e) => e.target === dialog.current && onClose()} aria-label="Evidence">
      {evidence && (
        <div>
          <header>
            <span className="tag">{evidence.id}</span>
            <h2>{evidence.purpose}</h2>
            <button onClick={onClose}>Close</button>
          </header>
          {evidence.error ? <p className="problem">This query failed: {evidence.error}</p> : <ResultTable {...evidence} />}
          {evidence.sql && <><h3>The query that was run</h3><pre>{evidence.sql}</pre></>}
        </div>
      )}
    </dialog>
  );
}
