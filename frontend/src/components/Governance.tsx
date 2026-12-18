import { useCallback, useEffect, useState } from "react";
import { api, type ManagedDoc, type MyUpload, type ReviewItem } from "../api";

// Phase 6 document governance. Every rule is enforced by the server; this panel only shows what
// the server returns for the signed-in employee (the browser holds no roles or permissions).
const DOC_TYPES = ["service_sop", "service_manual", "it_runbook", "it_security_policy", "hr_policy",
  "training_material", "payroll_policy", "travel_expense_policy", "sales_playbook", "compliance_policy",
  "facilities_safety", "procurement_policy", "executive_strategy"];
const ACCESS = [
  ["employee_wide", "All employees (internal)"], ["department_team", "Department management (confidential)"],
  ["department_heads", "Department head only (restricted)"], ["public", "Public"],
];

export function Governance({ department, onClose }: { department: string; onClose: () => void }) {
  const [queue, setQueue] = useState<ReviewItem[]>([]);
  const [mine, setMine] = useState<MyUpload[]>([]);
  const [managed, setManaged] = useState<ManagedDoc[]>([]);
  const [filter, setFilter] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const refresh = useCallback(() => {
    api.reviewQueue().then(setQueue).catch(() => setQueue([]));
    api.myUploads().then(setMine).catch(() => setMine([]));
    api.managed().then(setManaged).catch(() => setManaged([]));
  }, []);
  useEffect(() => { refresh(); }, [refresh]);
  const act = (p: Promise<unknown>, ok: string) =>
    p.then(() => setMsg(ok), (e: unknown) => setMsg(e instanceof Error ? e.message : "Request not permitted.")).finally(refresh);

  const submit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    form.set("owner", department);
    act(api.upload(form).then((r) => setMsg(`Submitted ${r.doc_id}: ${r.status}${r.note ? ` (${r.note})` : ""}`)), "Submitted.");
    e.currentTarget.reset();
  };

  return (
    <div role="dialog" aria-modal="true" aria-label="Documents" className="anim-fade-in fixed inset-0 z-40 flex justify-end bg-black/55 backdrop-blur-[2px]">
      <div className="anim-drawer h-full w-full max-w-2xl overflow-y-auto border-l border-line bg-surface px-6 py-5 shadow-[0_24px_80px_-24px_rgba(0,0,0,0.9)]">
        <div className="flex items-center justify-between border-b border-line pb-4">
          <div><p className="eyebrow">Governance</p><h2 className="mt-1 text-lg font-semibold text-fg">Documents</h2></div>
          <button type="button" onClick={onClose} className="btn">Close</button>
        </div>
        {msg && <p role="status" className="anim-fade-in mt-4 rounded-xl border border-accent/25 bg-accent/[0.05] p-3 text-sm text-fg">{msg}</p>}

        <section className="panel mt-5 p-5">
          <h3 className="text-sm font-semibold text-fg">Submit a document for {department.toUpperCase()}</h3>
          <p className="text-xs text-fg-subtle">Drafts are not searchable until an authorised reviewer (never you) approves them.</p>
          <form onSubmit={submit} className="mt-4 grid gap-3 text-xs font-medium text-fg-muted sm:grid-cols-2">
            <label className="grid gap-1.5 sm:col-span-2">Title <input name="title" required minLength={3} maxLength={200} className="field" /></label>
            <label className="grid gap-1.5">Type <select name="doc_type" className="field">{DOC_TYPES.map((t) => <option key={t}>{t}</option>)}</select></label>
            <label className="grid gap-1.5">Access <select name="access" className="field">{ACCESS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
            <label className="grid gap-1.5 sm:col-span-2">File <input name="file" type="file" required accept=".pdf,.docx,.xlsx,.csv,.pptx,.html,.md,.txt" className="field file:mr-3 file:rounded-md file:border-0 file:bg-overlay file:px-3 file:py-1 file:text-fg" /></label>
            <label className="grid gap-1.5">Replaces document (optional) <input name="supersedes" maxLength={24} className="field" /></label>
            <label className="grid gap-1.5">Effective from (for a new version) <input name="effective_from" type="date" className="field" /></label>
            <button type="submit" className="btn btn-primary justify-self-start sm:col-span-2">Submit for review</button>
          </form>
        </section>

        <section className="mt-7">
          <h3 className="text-sm font-semibold text-fg">Waiting for your review</h3>
          {queue.length === 0 && <p className="text-sm text-fg-subtle">Nothing to review.</p>}
          <ul className="mt-2 space-y-3">
            {queue.map((i) => (
              <li key={i.doc_id} className="rounded-xl border border-line bg-raised/40 p-4 text-sm">
                <p className="font-medium">{i.title} <span className="text-fg-subtle">({i.doc_id}, owner {i.owner.toUpperCase()})</span></p>
                {i.kind === "cross_department" ? (
                  <>
                    <p className="text-fg-muted">A {i.uploader_department.toUpperCase()} upload may contain {i.scopes[0]?.toUpperCase()} content. Its text is not shown to you.</p>
                    <div className="mt-2 flex gap-2">
                      <button type="button" className="btn h-8 text-xs" onClick={() => act(api.cross(i.doc_id, "release"), "Released to the owner's review.")}>Not ours — release</button>
                      <button type="button" className="btn btn-danger h-8 text-xs" onClick={() => act(api.cross(i.doc_id, "block"), "Blocked.")}>Ours — block</button>
                    </div>
                  </>
                ) : (
                  <>
                    <p className="text-fg-muted">{i.classification} · {i.access_scope}{i.co_owners?.length ? ` · joint with ${i.co_owners.join(", ")}` : ""}{i.reason ? ` · ${i.reason}` : ""}</p>
                    {i.preview && <pre className="mt-3 max-h-40 overflow-y-auto rounded-lg border border-line bg-ink p-3 font-mono text-xs whitespace-pre-wrap text-fg-muted">{i.preview}</pre>}
                    <div className="mt-2 flex gap-2">
                      {i.scopes.map((s) => (
                        <button key={s} type="button" className="btn h-8 border-ok/35 text-xs text-ok" onClick={() => act(api.approve(i.doc_id, s), "Approved.")}>Approve for {s.toUpperCase()}</button>
                      ))}
                      {i.kind !== "awaiting_cross_review" && (
                        <button type="button" className="btn btn-danger h-8 text-xs" onClick={() => act(api.reject(i.doc_id, "rejected by reviewer"), "Rejected.")}>Reject</button>
                      )}
                    </div>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>

        {managed.length > 0 && (
          <section className="mt-7">
            <h3 className="text-sm font-semibold text-fg">Published documents you manage</h3>
            <p className="text-xs text-fg-subtle">Retiring or removing access takes effect immediately and rebuilds the search index. Widening access needs a new reviewed version. Text already shown to people cannot be recalled.</p>
            <input aria-label="Filter managed documents" placeholder="Filter by title or ID" value={filter} onChange={(e) => setFilter(e.target.value)} className="field mt-3" />
            <ul className="mt-2 space-y-2">
              {managed.filter((d) => `${d.doc_id} ${d.title}`.toLowerCase().includes(filter.toLowerCase())).slice(0, 25).map((d) => (
                <li key={d.doc_id} className="rounded-xl border border-line bg-raised/40 p-3 text-sm">
                  <p className="font-medium">{d.title} <span className="text-fg-subtle">({d.doc_id} · {d.classification})</span></p>
                  <div className="mt-1 flex flex-wrap items-center gap-1 text-xs">
                    <span className="text-fg-muted">Readers:</span>
                    {d.read_principals.map((p) => (
                      <button key={p} type="button" disabled={d.read_principals.length < 2}
                        title={d.read_principals.length < 2 ? "A document must keep at least one reader; retire it instead." : `Remove access for ${p}`}
                        className="chip border-warn/40 text-warn transition-colors hover:bg-warn/10 disabled:opacity-50"
                        onClick={() => { if (window.confirm(`Remove access for ${p} on ${d.doc_id}? This takes effect immediately.`)) act(api.revoke(d.doc_id, p), `Access for ${p} removed from ${d.doc_id}.`); }}>
                        {p} ✕
                      </button>
                    ))}
                    <button type="button" className="btn btn-danger ml-auto h-7 px-2 text-xs"
                      onClick={() => { if (window.confirm(`Retire ${d.doc_id} (${d.title})? It stops being searchable and cited immediately.`)) act(api.retire(d.doc_id), `${d.doc_id} retired.`); }}>
                      Retire
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="mt-7">
          <h3 className="text-sm font-semibold text-fg">My submissions</h3>
          {mine.length === 0 && <p className="text-sm text-fg-subtle">None yet.</p>}
          <ul className="mt-3 divide-y divide-line overflow-hidden rounded-xl border border-line text-sm">
            {mine.map((m) => <li key={m.doc_id} className="flex items-center gap-3 px-3 py-2.5"><span className="font-mono text-xs text-fg-subtle">{m.doc_id}</span><span className="min-w-0 flex-1 truncate text-fg">{m.title}{m.reason ? <span className="text-fg-subtle"> ({m.reason})</span> : ""}</span><LifecycleChip value={m.lifecycle} /></li>)}
          </ul>
        </section>
      </div>
    </div>
  );
}

/** Publication status as a quiet chip; colour follows meaning (published / pending / stopped). */
function LifecycleChip({ value }: { value: string }) {
  const v = value.toLowerCase();
  const tone = /publish|approved/.test(v) ? "border-ok/30 text-ok" : /reject|block|quarant|retir/.test(v) ? "border-bad/30 text-bad" : "border-warn/30 text-warn";
  return <strong className={`chip shrink-0 font-medium ${tone}`}>{value}</strong>;
}
