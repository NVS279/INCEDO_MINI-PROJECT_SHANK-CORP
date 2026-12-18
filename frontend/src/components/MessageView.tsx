import { useState } from "react";
import type { Message, Stage } from "../api";
import { AnswerText } from "./AnswerText";

type Tone = "ok" | "warn" | "neutral" | "bad" | "info";
const TONE: Record<Tone, string> = {
  ok: "text-ok border-ok/25 bg-ok/[0.06]", warn: "text-warn border-warn/25 bg-warn/[0.06]",
  neutral: "text-fg-muted border-line-strong bg-white/[0.02]", bad: "text-bad border-bad/25 bg-bad/[0.06]",
  info: "text-accent border-accent/25 bg-accent/[0.06]",
};
const STATUS: Record<string, { label: string; tone: Tone }> = {
  answered: { label: "Verified answer", tone: "ok" },
  partial: { label: "Partly verified", tone: "warn" },
  refused: { label: "No answer", tone: "neutral" },
  unavailable: { label: "Unavailable", tone: "bad" },
  clarify: { label: "Needs detail", tone: "info" },
  info: { label: "Assistant", tone: "info" },
  withdrawn: { label: "Hidden", tone: "neutral" },
  cancelled: { label: "Stopped", tone: "neutral" },
};
/** Finer outcome labels from the server's `why.reason` code. Labels only: they never reveal what
 * was restricted, just which kind of outcome this is. */
const REASON: Record<string, { label: string; tone: Tone; hint: string }> = {
  insufficient_evidence: { label: "Insufficient evidence", tone: "neutral", hint: "The documents you can access do not support an answer." },
  no_authorized_evidence: { label: "Insufficient evidence", tone: "neutral", hint: "The documents you can access do not support an answer." },
  no_usable_evidence: { label: "Insufficient evidence", tone: "neutral", hint: "The documents you can access do not support an answer." },
  model_not_answerable: { label: "Insufficient evidence", tone: "neutral", hint: "The documents you can access do not support an answer." },
  sensitive_topic_denied: { label: "Not permitted", tone: "neutral", hint: "This information is limited to specific roles." },
  dataset_not_authorized: { label: "Not permitted", tone: "neutral", hint: "This data is limited to specific roles." },
  other_department: { label: "Not permitted", tone: "neutral", hint: "This data belongs to another department." },
  sensitivity_mismatch: { label: "Not permitted", tone: "neutral", hint: "This information is limited to specific roles." },
  input_injection_blocked: { label: "Blocked by safeguards", tone: "warn", hint: "The question matched a safety rule." },
  output_guard_blocked: { label: "Blocked by safeguards", tone: "warn", hint: "The draft answer failed an output safety check." },
  entity_mismatch: { label: "Could not verify", tone: "warn", hint: "The draft did not match its sources, so it was withheld." },
  unit_mismatch: { label: "Could not verify", tone: "warn", hint: "The draft did not match its sources, so it was withheld." },
  number_not_in_source_line: { label: "Could not verify", tone: "warn", hint: "A number could not be confirmed in its source, so it was withheld." },
  off_target_answer: { label: "Could not verify", tone: "warn", hint: "The draft did not answer the question it was given." },
  invalid_model_output: { label: "Could not verify", tone: "warn", hint: "The model output could not be checked, so it was withheld." },
  release_reauthorization_failed: { label: "Could not verify", tone: "warn", hint: "A source was no longer available at release time." },
  hosted_quota_exhausted: { label: "Provider quota reached", tone: "bad", hint: "The free hosted allowance is used up; try again later or use the local model." },
  resource_unavailable: { label: "Low memory", tone: "bad", hint: "The local model could not be loaded safely right now; try again shortly." },
  retrieval_unavailable: { label: "Search unavailable", tone: "bad", hint: "Document search is temporarily unavailable." },
  timeout: { label: "Timed out", tone: "bad", hint: "The answer took too long and was stopped." },
};

export const STAGES: { id: Stage; label: string }[] = [
  { id: "understanding", label: "Understanding the question" },
  { id: "querying data", label: "Querying business data you can access" },
  { id: "retrieving", label: "Searching documents you can access" },
  { id: "generating", label: "Drafting an answer from the evidence" },
  { id: "verifying", label: "Checking every claim against its source" },
];

function Mark() {
  return (
    <span aria-hidden="true" className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-line-strong bg-gradient-to-b from-[#2a2b30] to-[#16171a] shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]">
      <span className="h-3 w-3 rounded-full border-[2.5px] border-titanium" />
    </span>
  );
}

export function MessageView({ message, onCite }: {
  message: Message; onCite: (mid: string, n: number, kind?: "document" | "sql") => void;
}) {
  const [showWhy, setShowWhy] = useState(false);
  const [copied, setCopied] = useState(false);
  if (message.role === "user") {
    return (
      <div className="anim-fade-up flex justify-end">
        <p className="max-w-[min(85%,36rem)] rounded-[18px] rounded-br-md border border-line bg-raised px-4 py-2.5 text-[15px] leading-relaxed whitespace-pre-wrap break-words text-fg">
          {message.text}
        </p>
      </div>
    );
  }
  const base = STATUS[message.status] ?? STATUS.info;
  const detail = message.status !== "answered" && message.why?.reason ? REASON[message.why.reason] : undefined;
  const st = detail ?? base;
  const sql = message.sql_citations ?? [];
  const copy = () => navigator.clipboard?.writeText(message.text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }, () => undefined);
  return (
    <article className="anim-fade-up flex gap-3" aria-label="Assistant answer">
      <Mark />
      <div className="min-w-0 flex-1 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`chip ${TONE[st.tone]}`}>
            <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />{st.label}
          </span>
          {detail && <span className="text-xs text-fg-subtle">{detail.hint}</span>}
        </div>
        <div className="text-[15px]">
          <AnswerText text={message.text} citations={message.citations} onCite={(n) => onCite(message.message_id, n)}
            dataCitations={sql.map((c) => c.number)} onDataCite={(n) => onCite(message.message_id, n, "sql")} />
        </div>
        {(message.citations.length > 0 || sql.length > 0) && (
          <div className="space-y-2 pt-1">
            <p className="eyebrow">Sources</p>
            {message.citations.length > 0 && <ol className="grid gap-2 sm:grid-cols-2" aria-label="Sources">
              {message.citations.map((c) => (
                <li key={c.number}>
                  <button type="button" onClick={() => onCite(message.message_id, c.number)}
                    className="group flex w-full items-start gap-3 rounded-xl border border-line bg-surface p-3 text-left transition-colors hover:border-line-strong hover:bg-raised">
                    <span className="mt-0.5 flex h-5 min-w-5 items-center justify-center rounded-md bg-accent/10 px-1 font-mono text-[11px] font-semibold text-accent-strong">{c.number}</span>
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium text-fg group-hover:text-white">{c.title}</span>
                      <span className="block truncate text-xs text-fg-subtle">
                        {[c.doc_id, c.version, c.effective, c.section].filter(Boolean).join(" · ")}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ol>}
            {sql.length > 0 && <ol className="grid gap-2 sm:grid-cols-2" aria-label="Data sources">
              {sql.map((c) => (
                <li key={`d${c.number}`}>
                  <button type="button" onClick={() => onCite(message.message_id, c.number, "sql")}
                    className="group flex w-full items-start gap-3 rounded-xl border border-line bg-surface p-3 text-left transition-colors hover:border-line-strong hover:bg-raised">
                    <span className="mt-0.5 flex h-5 min-w-5 items-center justify-center rounded-md bg-data/10 px-1 font-mono text-[11px] font-semibold text-data">D{c.number}</span>
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium text-fg">[D{c.number}] Structured data: {c.datasets.join(", ")}</span>
                      <span className="block truncate text-xs text-fg-subtle">
                        snapshot {c.snapshot_id} · {c.row_count} row(s){c.filters.length > 0 && ` · ${c.filters.join("; ")}`}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ol>}
          </div>
        )}
        {message.label && <p className="text-xs text-fg-subtle">{message.label}</p>}
        <div className="flex flex-wrap items-center gap-1 text-xs">
          {message.text && message.status !== "withdrawn" && (
            <button type="button" onClick={copy} className="btn btn-ghost h-7 px-2 text-xs" aria-label="Copy answer">
              {copied ? "Copied" : "Copy"}
            </button>
          )}
          {message.why && (
            <button type="button" aria-expanded={showWhy} onClick={() => setShowWhy(!showWhy)} className="btn btn-ghost h-7 px-2 text-xs">
              {showWhy ? "Hide" : "Why this answer?"}
            </button>
          )}
        </div>
        {message.why && showWhy && (
          <dl className="anim-fade-in grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-xl border border-line bg-surface p-3 text-xs text-fg-muted">
            <dt className="text-fg-subtle">Route</dt><dd>{message.why.intent || "—"}</dd>
            <dt className="text-fg-subtle">As of</dt><dd>{message.why.as_of || "—"}</dd>
            {message.why.rewritten_question && (<><dt className="text-fg-subtle">Searched as</dt><dd>{message.why.rewritten_question}</dd></>)}
            <dt className="text-fg-subtle">Evidence passages</dt><dd>{message.why.retrieved_count}</dd>
            <dt className="text-fg-subtle">Claims verified / removed</dt><dd>{message.why.claims_verified} / {message.why.claims_removed}</dd>
            {message.why.reason && (<><dt className="text-fg-subtle">Outcome</dt><dd>{message.why.reason.replaceAll("_", " ")}</dd></>)}
            {message.why.model && (<><dt className="text-fg-subtle">Model</dt><dd>{message.why.model} ({message.why.execution === "hosted" ? "hosted, free tier" : "local"}) · {message.why.prompt}</dd></>)}
            {message.why.fallback && message.why.fallback.length > 0 && (<><dt className="text-fg-subtle">Fallback</dt><dd>skipped {message.why.fallback.join(", ")}</dd></>)}
            {message.why.verification && (<><dt className="text-fg-subtle">Verification</dt><dd>{message.why.verification.replaceAll("_", " ")}</dd></>)}
            <dt className="text-fg-subtle">Time</dt><dd className="tabular-nums">{(message.why.total_ms / 1000).toFixed(1)} s</dd>
          </dl>
        )}
      </div>
    </article>
  );
}

/** Real backend stages from the SSE stream (no simulated progress, no fake tokens). */
export function Progress({ stage, sources = [] }: { stage: Stage | null; sources?: string[] }) {
  const idx = stage ? STAGES.findIndex((s) => s.id === stage) : -1;
  return (
    <div className="anim-fade-up flex gap-3" role="status" aria-live="polite">
      <Mark />
      <div className="min-w-0 flex-1 rounded-2xl border border-line bg-surface p-4">
        {stage === "queued" ? (
          <p className="flex items-center gap-2 text-sm text-fg-muted">
            <span aria-hidden="true" className="anim-pulse h-1.5 w-1.5 rounded-full bg-warn" />
            Waiting for the assistant (another answer is being prepared)…
          </p>
        ) : (
          <ol className="space-y-1.5 text-sm">
            {STAGES.map((s, i) => (
              <li key={s.id} className={`flex items-center gap-2.5 ${i < idx ? "text-fg-muted" : i === idx ? "text-fg" : "text-fg-subtle/70"}`}>
                <span aria-hidden="true" className="flex h-4 w-4 items-center justify-center">
                  {i < idx ? <svg viewBox="0 0 16 16" className="h-3.5 w-3.5 text-ok"><path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
                    : i === idx ? <span className="anim-pulse h-2 w-2 rounded-full bg-accent" />
                    : <span className="h-1.5 w-1.5 rounded-full bg-line-strong" />}
                </span>
                <span className="sr-only">{i < idx ? "done: " : i === idx ? "in progress: " : "pending: "}</span>{s.label}
              </li>
            ))}
          </ol>
        )}
        {sources.length > 0 && (
          <p className="mt-3 border-t border-line pt-3 text-xs text-fg-muted">
            Reading documents you can access: {sources.join(" · ")}
          </p>
        )}
        <p className="mt-2 text-[11px] text-fg-subtle">The answer appears only after every claim is checked.</p>
      </div>
    </div>
  );
}
