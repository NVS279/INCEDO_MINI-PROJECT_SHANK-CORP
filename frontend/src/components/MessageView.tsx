import { useState } from "react";
import type { Message, Stage } from "../api";
import { AnswerText } from "./AnswerText";

const STATUS: Record<string, { label: string; tone: string }> = {
  answered: { label: "Verified answer", tone: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  partial: { label: "Partly verified", tone: "bg-amber-50 text-amber-800 border-amber-200" },
  refused: { label: "No answer", tone: "bg-slate-100 text-slate-700 border-slate-200" },
  unavailable: { label: "Unavailable", tone: "bg-red-50 text-red-800 border-red-200" },
  clarify: { label: "Needs detail", tone: "bg-sky-50 text-sky-800 border-sky-200" },
  info: { label: "Assistant", tone: "bg-sky-50 text-sky-800 border-sky-200" },
  withdrawn: { label: "Hidden", tone: "bg-slate-100 text-slate-600 border-slate-200" },
  cancelled: { label: "Stopped", tone: "bg-slate-100 text-slate-600 border-slate-200" },
};

export const STAGES: { id: Stage; label: string }[] = [
  { id: "understanding", label: "Understanding the question" },
  { id: "querying data", label: "Querying business data you can access" },
  { id: "retrieving", label: "Searching documents you can access" },
  { id: "generating", label: "Drafting an answer from the evidence" },
  { id: "verifying", label: "Checking every claim against its source" },
];

export function MessageView({ message, onCite }: {
  message: Message; onCite: (mid: string, n: number, kind?: "document" | "sql") => void;
}) {
  const [showWhy, setShowWhy] = useState(false);
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <p className="max-w-[85%] rounded-2xl rounded-br-sm bg-blue-700 px-4 py-2 whitespace-pre-wrap text-white">
          {message.text}
        </p>
      </div>
    );
  }
  const st = STATUS[message.status] ?? STATUS.info;
  return (
    <article className="max-w-[92%] space-y-2 rounded-2xl rounded-bl-sm border border-slate-200 bg-white p-4 shadow-sm"
      aria-label="Assistant answer">
      <span className={`inline-block rounded-full border px-2 py-0.5 text-xs font-medium ${st.tone}`}>{st.label}</span>
      <AnswerText text={message.text} citations={message.citations} onCite={(n) => onCite(message.message_id, n)}
        dataCitations={(message.sql_citations ?? []).map((c) => c.number)}
        onDataCite={(n) => onCite(message.message_id, n, "sql")} />
      {(message.sql_citations ?? []).length > 0 && (
        <ol className="space-y-1 border-t border-slate-100 pt-2 text-sm" aria-label="Data sources">
          {(message.sql_citations ?? []).map((c) => (
            <li key={`d${c.number}`}>
              <button type="button" onClick={() => onCite(message.message_id, c.number, "sql")}
                className="text-left text-violet-800 underline-offset-2 hover:underline">
                [D{c.number}] Structured data: {c.datasets.join(", ")}
                <span className="text-slate-500"> · snapshot {c.snapshot_id} · {c.row_count} row(s)
                  {c.filters.length > 0 && ` · ${c.filters.join("; ")}`}</span>
              </button>
            </li>
          ))}
        </ol>
      )}
      {message.citations.length > 0 && (
        <ol className="space-y-1 border-t border-slate-100 pt-2 text-sm" aria-label="Sources">
          {message.citations.map((c) => (
            <li key={c.number}>
              <button type="button" onClick={() => onCite(message.message_id, c.number)}
                className="text-left text-blue-800 underline-offset-2 hover:underline">
                [{c.number}] {c.title}
                <span className="text-slate-500">
                  {c.version && ` · ${c.version}`}{c.effective && ` · ${c.effective}`}{c.section && ` · ${c.section}`}
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
      {message.label && <p className="text-xs text-slate-500">{message.label}</p>}
      {message.why && (
        <div>
          <button type="button" aria-expanded={showWhy} onClick={() => setShowWhy(!showWhy)}
            className="text-xs font-medium text-slate-600 underline-offset-2 hover:underline">
            {showWhy ? "Hide" : "Why this answer?"}
          </button>
          {showWhy && (
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded-md bg-slate-50 p-2 text-xs text-slate-700">
              <dt>Route</dt><dd>{message.why.intent || "—"}</dd>
              <dt>As of</dt><dd>{message.why.as_of || "—"}</dd>
              {message.why.rewritten_question && (<><dt>Searched as</dt><dd>{message.why.rewritten_question}</dd></>)}
              <dt>Evidence passages</dt><dd>{message.why.retrieved_count}</dd>
              <dt>Claims verified / removed</dt><dd>{message.why.claims_verified} / {message.why.claims_removed}</dd>
              {message.why.reason && (<><dt>Outcome</dt><dd>{message.why.reason.replaceAll("_", " ")}</dd></>)}
              {message.why.model && (<><dt>Model</dt><dd>{message.why.model} ({message.why.execution === "hosted" ? "hosted, free tier" : "local"}) · {message.why.prompt}</dd></>)}
              {message.why.fallback && message.why.fallback.length > 0 && (<><dt>Fallback</dt><dd>skipped {message.why.fallback.join(", ")}</dd></>)}
              {message.why.verification && (<><dt>Verification</dt><dd>{message.why.verification.replaceAll("_", " ")}</dd></>)}
              <dt>Time</dt><dd>{(message.why.total_ms / 1000).toFixed(1)} s</dd>
            </dl>
          )}
        </div>
      )}
    </article>
  );
}

export function Progress({ stage, sources = [] }: { stage: Stage | null; sources?: string[] }) {
  const idx = stage ? STAGES.findIndex((s) => s.id === stage) : -1;
  return (
    <div className="max-w-[92%] rounded-2xl border border-dashed border-slate-300 bg-white p-4" role="status" aria-live="polite">
      {stage === "queued" ? (
        <p className="text-sm text-slate-600">Waiting for the assistant (another answer is being prepared)…</p>
      ) : (
        <ol className="space-y-1 text-sm">
          {STAGES.map((s, i) => (
            <li key={s.id} className={i < idx ? "text-emerald-700" : i === idx ? "font-medium text-slate-900" : "text-slate-400"}>
              {i < idx ? "✓" : i === idx ? "●" : "○"} {s.label}
            </li>
          ))}
        </ol>
      )}
      {sources.length > 0 && (
        <p className="mt-2 text-xs text-slate-600">
          Reading documents you can access: {sources.join(" · ")}
        </p>
      )}
      <p className="mt-2 text-xs text-slate-500">The answer appears only after every claim is checked.</p>
    </div>
  );
}
