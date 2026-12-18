import { useCallback, useEffect, useState } from "react";
import { api, type OpsMetrics } from "../api";

// Phase 9 Control Center. Every number comes from GET /api/ops/metrics, which the server computes
// from recorded, masked request metrics (no questions, answers, actors or document ids). The
// server enforces the system_admin / security_auditor roles; this panel only renders the result.
const OUTCOME_LABEL: Record<string, string> = {
  answered: "Answered (verified)", refused_no_evidence: "Refused: no authorised evidence",
  refused_permission: "Refused: explicit permission rule", guard_blocked: "Blocked by guardrail",
  verification_failed: "Refused: verification failed", provider_failed: "Model/provider failure",
  quota_exhausted: "Hosted quota exhausted", resource_unavailable: "Resource unavailable (RAM/busy)",
  cancelled: "Cancelled by user", error: "Unhandled error",
};
const ms = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`);

function Bar({ label, value, max, note }: { label: string; value: number; max: number; note: string }) {
  const pct = max > 0 ? Math.max(2, Math.round((value / max) * 100)) : 0;
  return (
    <div className="grid grid-cols-[minmax(8rem,13rem)_1fr_6rem] items-center gap-3 py-0.5 text-xs">
      <span className="truncate text-fg-muted" title={label}>{label}</span>
      <span className="h-1.5 overflow-hidden rounded-full bg-overlay"><span className="block h-1.5 rounded-full bg-gradient-to-r from-titanium/70 to-accent/90 transition-[width] duration-500" style={{ width: `${pct}%` }} /></span>
      <span className="text-right tabular-nums text-fg-muted">{note}</span>
    </div>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-surface p-5">
      <h3 className="mb-3 text-[13px] font-medium text-fg-muted">{title}</h3>
      {children}
    </section>
  );
}

function Counts({ data, labels }: { data: Record<string, number>; labels?: Record<string, string> }) {
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  const max = Math.max(0, ...entries.map((e) => e[1]));
  if (!entries.length) return <p className="text-xs text-fg-subtle">None recorded.</p>;
  return <div className="space-y-1">{entries.map(([k, v]) => <Bar key={k} label={labels?.[k] ?? k} value={v} max={max} note={String(v)} />)}</div>;
}

export function ControlCenter({ onClose }: { onClose: () => void }) {
  const [hours, setHours] = useState(24);
  const [m, setM] = useState<OpsMetrics | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    api.opsMetrics(hours).then((x) => { setM(x); setErr(null); }, (e: unknown) => setErr(e instanceof Error ? e.message : "Request not permitted."));
  }, [hours]);
  useEffect(() => { load(); }, [load]);
  const stageMax = m ? Math.max(0, ...Object.values(m.stages).map((s) => s.p95)) : 0;

  return (
    <div role="dialog" aria-modal="true" aria-label="Control Center" className="anim-fade-in fixed inset-0 z-50 flex items-stretch justify-center bg-black/60 p-2 backdrop-blur-[2px] sm:p-6">
      <div className="anim-fade-up flex w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-line bg-ink shadow-[0_24px_80px_-24px_rgba(0,0,0,0.9)]">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-5 py-3">
          <div><p className="eyebrow">Operations</p><h2 className="mt-0.5 font-semibold text-fg">Control Center <span className="text-sm font-normal text-fg-subtle">operational metrics (masked)</span></h2></div>
          <div className="flex items-center gap-2 text-sm">
            <label htmlFor="ops-window" className="text-fg-muted">Window</label>
            <select id="ops-window" value={hours} onChange={(e) => setHours(Number(e.target.value))} className="field w-auto py-1">
              <option value={1}>1 h</option><option value={24}>24 h</option><option value={168}>7 days</option>
            </select>
            <button type="button" onClick={load} className="btn h-8">Refresh</button>
            <button type="button" onClick={onClose} className="btn h-8">Close</button>
          </div>
        </header>
        <div className="flex-1 overflow-y-auto p-5">
          {err && <p role="alert" className="rounded-xl border border-bad/30 bg-bad/[0.07] p-4 text-sm text-bad">{err}</p>}
          {!m && !err && <p className="anim-pulse text-sm text-fg-subtle">Loading…</p>}
          {m && (
            <div className="grid gap-3 lg:grid-cols-2">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:col-span-2">
                {[["Requests", String(m.total)], ["Answered", String(m.outcomes.answered ?? 0)],
                  ["p50 latency", m.latency_ms.n ? ms(m.latency_ms.p50) : "–"], ["p95 latency", m.latency_ms.n ? ms(m.latency_ms.p95) : "–"]].map(([k, v]) => (
                  <div key={k} className="rounded-2xl border border-line bg-surface p-4">
                    <div className="text-xs text-fg-subtle">{k}</div><div className="mt-1 text-2xl font-semibold tracking-tight tabular-nums text-fg">{v}</div>
                  </div>
                ))}
              </div>
              <Card title="Outcomes"><Counts data={m.outcomes} labels={OUTCOME_LABEL} /></Card>
              <Card title="Latency by execution (p50 / p95)">
                <table className="w-full text-xs [&_td]:py-1.5 [&_th]:pb-2 [&_th]:font-medium"><thead><tr className="text-left text-fg-subtle"><th>Path</th><th>n</th><th>p50</th><th>p95</th></tr></thead>
                  <tbody>{Object.entries(m.latency_by_execution).map(([k, v]) => (
                    <tr key={k} className="border-t border-line text-fg-muted"><td>{k === "no_llm" ? "No model (SQL, directory, refusals)" : k}</td><td>{v.n}</td><td>{v.n ? ms(v.p50) : "–"}</td><td>{v.n ? ms(v.p95) : "–"}</td></tr>))}</tbody>
                </table>
                <p className="mt-2 text-xs text-fg-subtle">Mode: {m.mode}. Samples are this window only.</p>
              </Card>
              <Card title="Stage latency (p95 bar, p50 / p95)">
                {Object.keys(m.stages).length === 0 ? <p className="text-xs text-fg-subtle">None recorded.</p> : (
                  <div className="space-y-1">{Object.entries(m.stages).map(([k, v]) => <Bar key={k} label={k.replace(/_ms$/, "")} value={v.p95} max={stageMax} note={`${ms(v.p50)} / ${ms(v.p95)}`} />)}</div>)}
              </Card>
              <Card title="Providers and models"><Counts data={m.providers} /><div className="mt-2"><Counts data={m.execution} /></div></Card>
              <Card title="Hosted providers: circuit breaker and free-tier quota (today, UTC)">
                {m.providers_status.length === 0 ? <p className="text-xs text-fg-subtle">Hosted generation is off (offline mode) — no external calls.</p> : (
                  <table className="w-full text-xs [&_td]:py-1.5 [&_th]:pb-2 [&_th]:font-medium"><thead><tr className="text-left text-fg-subtle"><th>Provider</th><th>Circuit</th><th>Requests/day</th><th>Tokens/day</th></tr></thead>
                    <tbody>{m.providers_status.map((p) => (
                      <tr key={p.provider} className="border-t border-line text-fg-muted"><td>{p.provider}</td>
                        <td className={p.circuit === "open" ? "font-medium text-bad" : "text-ok"}>{p.circuit}{p.circuit === "open" ? ` (${Math.round(p.reopens_in_s)} s)` : ""}</td>
                        <td className={p.usage.rpd >= 0.8 * p.limits.rpd ? "font-medium text-warn" : ""}>{p.usage.rpd} / {p.limits.rpd}</td>
                        <td>{p.limits.tpd ? `${p.usage.tpd} / ${p.limits.tpd}` : p.usage.tpd}</td></tr>))}</tbody>
                  </table>)}
              </Card>
              <Card title="Fallbacks and skipped providers"><Counts data={m.fallback_reasons} /></Card>
              <Card title="Guardrail and resource-admission events"><Counts data={m.flags} /></Card>
              <Card title="Tokens by provider (this window)">
                <table className="w-full text-xs [&_td]:py-1.5 [&_th]:pb-2 [&_th]:font-medium"><thead><tr className="text-left text-fg-subtle"><th>Provider</th><th>Calls</th><th>Prompt</th><th>Completion</th></tr></thead>
                  <tbody>{Object.entries(m.tokens_by_provider).map(([k, v]) => <tr key={k} className="border-t border-line text-fg-muted"><td>{k}</td><td>{v.requests}</td><td>{v.prompt}</td><td>{v.completion}</td></tr>)}</tbody>
                </table>
              </Card>
              <section className="rounded-2xl border border-line bg-surface p-5 lg:col-span-2">
                <h3 className="mb-3 text-[13px] font-medium text-fg-muted">Recent requests (anonymised trace: no user, question or document)</h3>
                <div className="overflow-x-auto"><table className="w-full text-xs [&_td]:py-2 [&_td]:pr-3 [&_th]:pb-2 [&_th]:pr-3 [&_th]:font-medium">
                  <thead><tr className="text-left text-fg-subtle"><th>Time</th><th>Request</th><th>Intent</th><th>Outcome</th><th>Reason</th><th>Path</th><th>Total</th><th>Slowest stages</th></tr></thead>
                  <tbody>{m.recent.map((r) => (
                    <tr key={r.request + r.at} className="border-t border-line">
                      <td className="whitespace-nowrap">{new Date(r.at * 1000).toLocaleTimeString()}</td><td className="font-mono">…{r.request}</td><td>{r.intent || "–"}</td>
                      <td>{OUTCOME_LABEL[r.outcome] ?? r.outcome}</td><td>{r.reason || "–"}</td><td>{r.provider || "no model"}</td><td className="tabular-nums">{r.total_ms ? ms(r.total_ms) : "–"}</td>
                      <td className="text-fg-muted">{Object.entries(r.stages).filter(([k]) => k !== "total_ms").sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, v]) => `${k.replace(/_ms$/, "")} ${ms(v)}`).join(" · ")}</td>
                    </tr>))}</tbody>
                </table></div>
              </section>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
