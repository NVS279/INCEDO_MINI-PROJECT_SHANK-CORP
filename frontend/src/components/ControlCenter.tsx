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
    <div className="grid grid-cols-[minmax(9rem,14rem)_1fr_6rem] items-center gap-2 text-xs">
      <span className="truncate text-slate-700" title={label}>{label}</span>
      <span className="h-2.5 rounded bg-slate-100"><span className="block h-2.5 rounded bg-blue-600" style={{ width: `${pct}%` }} /></span>
      <span className="text-right tabular-nums text-slate-600">{note}</span>
    </div>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-3">
      <h3 className="mb-2 text-sm font-semibold text-slate-800">{title}</h3>
      {children}
    </section>
  );
}

function Counts({ data, labels }: { data: Record<string, number>; labels?: Record<string, string> }) {
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  const max = Math.max(0, ...entries.map((e) => e[1]));
  if (!entries.length) return <p className="text-xs text-slate-500">None recorded.</p>;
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
    <div role="dialog" aria-modal="true" aria-label="Control Center" className="fixed inset-0 z-50 flex items-stretch justify-center bg-slate-900/40 p-2 sm:p-6">
      <div className="flex w-full max-w-6xl flex-col overflow-hidden rounded-xl bg-slate-50 shadow-xl">
        <header className="flex items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2">
          <h2 className="font-semibold text-slate-900">Control Center <span className="text-sm font-normal text-slate-500">operational metrics (masked)</span></h2>
          <div className="flex items-center gap-2 text-sm">
            <label htmlFor="ops-window" className="text-slate-600">Window</label>
            <select id="ops-window" value={hours} onChange={(e) => setHours(Number(e.target.value))} className="rounded border border-slate-300 px-1 py-0.5">
              <option value={1}>1 h</option><option value={24}>24 h</option><option value={168}>7 days</option>
            </select>
            <button type="button" onClick={load} className="rounded-md border border-slate-300 px-2 py-1 hover:bg-slate-100">Refresh</button>
            <button type="button" onClick={onClose} className="rounded-md border border-slate-300 px-2 py-1 hover:bg-slate-100">Close</button>
          </div>
        </header>
        <div className="flex-1 overflow-y-auto p-4">
          {err && <p role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-800">{err}</p>}
          {!m && !err && <p className="text-sm text-slate-500">Loading…</p>}
          {m && (
            <div className="grid gap-3 lg:grid-cols-2">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:col-span-2">
                {[["Requests", String(m.total)], ["Answered", String(m.outcomes.answered ?? 0)],
                  ["p50 latency", m.latency_ms.n ? ms(m.latency_ms.p50) : "–"], ["p95 latency", m.latency_ms.n ? ms(m.latency_ms.p95) : "–"]].map(([k, v]) => (
                  <div key={k} className="rounded-lg border border-slate-200 bg-white p-3">
                    <div className="text-xs text-slate-500">{k}</div><div className="text-xl font-semibold tabular-nums text-slate-900">{v}</div>
                  </div>
                ))}
              </div>
              <Card title="Outcomes"><Counts data={m.outcomes} labels={OUTCOME_LABEL} /></Card>
              <Card title="Latency by execution (p50 / p95)">
                <table className="w-full text-xs"><thead><tr className="text-left text-slate-500"><th>Path</th><th>n</th><th>p50</th><th>p95</th></tr></thead>
                  <tbody>{Object.entries(m.latency_by_execution).map(([k, v]) => (
                    <tr key={k}><td>{k === "no_llm" ? "No model (SQL, directory, refusals)" : k}</td><td>{v.n}</td><td>{v.n ? ms(v.p50) : "–"}</td><td>{v.n ? ms(v.p95) : "–"}</td></tr>))}</tbody>
                </table>
                <p className="mt-2 text-xs text-slate-500">Mode: {m.mode}. Samples are this window only.</p>
              </Card>
              <Card title="Stage latency (p95 bar, p50 / p95)">
                {Object.keys(m.stages).length === 0 ? <p className="text-xs text-slate-500">None recorded.</p> : (
                  <div className="space-y-1">{Object.entries(m.stages).map(([k, v]) => <Bar key={k} label={k.replace(/_ms$/, "")} value={v.p95} max={stageMax} note={`${ms(v.p50)} / ${ms(v.p95)}`} />)}</div>)}
              </Card>
              <Card title="Providers and models"><Counts data={m.providers} /><div className="mt-2"><Counts data={m.execution} /></div></Card>
              <Card title="Hosted providers: circuit breaker and free-tier quota (today, UTC)">
                {m.providers_status.length === 0 ? <p className="text-xs text-slate-500">Hosted generation is off (offline mode) — no external calls.</p> : (
                  <table className="w-full text-xs"><thead><tr className="text-left text-slate-500"><th>Provider</th><th>Circuit</th><th>Requests/day</th><th>Tokens/day</th></tr></thead>
                    <tbody>{m.providers_status.map((p) => (
                      <tr key={p.provider}><td>{p.provider}</td>
                        <td className={p.circuit === "open" ? "font-medium text-red-700" : "text-green-700"}>{p.circuit}{p.circuit === "open" ? ` (${Math.round(p.reopens_in_s)} s)` : ""}</td>
                        <td className={p.usage.rpd >= 0.8 * p.limits.rpd ? "font-medium text-amber-700" : ""}>{p.usage.rpd} / {p.limits.rpd}</td>
                        <td>{p.limits.tpd ? `${p.usage.tpd} / ${p.limits.tpd}` : p.usage.tpd}</td></tr>))}</tbody>
                  </table>)}
              </Card>
              <Card title="Fallbacks and skipped providers"><Counts data={m.fallback_reasons} /></Card>
              <Card title="Guardrail and resource-admission events"><Counts data={m.flags} /></Card>
              <Card title="Tokens by provider (this window)">
                <table className="w-full text-xs"><thead><tr className="text-left text-slate-500"><th>Provider</th><th>Calls</th><th>Prompt</th><th>Completion</th></tr></thead>
                  <tbody>{Object.entries(m.tokens_by_provider).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v.requests}</td><td>{v.prompt}</td><td>{v.completion}</td></tr>)}</tbody>
                </table>
              </Card>
              <section className="rounded-lg border border-slate-200 bg-white p-3 lg:col-span-2">
                <h3 className="mb-2 text-sm font-semibold text-slate-800">Recent requests (anonymised trace: no user, question or document)</h3>
                <div className="overflow-x-auto"><table className="w-full text-xs">
                  <thead><tr className="text-left text-slate-500"><th>Time</th><th>Request</th><th>Intent</th><th>Outcome</th><th>Reason</th><th>Path</th><th>Total</th><th>Slowest stages</th></tr></thead>
                  <tbody>{m.recent.map((r) => (
                    <tr key={r.request + r.at} className="border-t border-slate-100">
                      <td className="whitespace-nowrap">{new Date(r.at * 1000).toLocaleTimeString()}</td><td className="font-mono">…{r.request}</td><td>{r.intent || "–"}</td>
                      <td>{OUTCOME_LABEL[r.outcome] ?? r.outcome}</td><td>{r.reason || "–"}</td><td>{r.provider || "no model"}</td><td className="tabular-nums">{r.total_ms ? ms(r.total_ms) : "–"}</td>
                      <td className="text-slate-600">{Object.entries(r.stages).filter(([k]) => k !== "total_ms").sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, v]) => `${k.replace(/_ms$/, "")} ${ms(v)}`).join(" · ")}</td>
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
