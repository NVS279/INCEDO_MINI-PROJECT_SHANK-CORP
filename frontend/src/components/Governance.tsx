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
    <div role="dialog" aria-modal="true" aria-label="Documents" className="fixed inset-0 z-40 flex justify-end bg-slate-900/30">
      <div className="h-full w-full max-w-2xl overflow-y-auto bg-white p-5 shadow-xl">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">Documents</h2>
          <button type="button" onClick={onClose} className="rounded-md border border-slate-300 px-2 py-1 text-sm">Close</button>
        </div>
        {msg && <p role="status" className="mt-3 rounded-md bg-slate-100 p-2 text-sm text-slate-800">{msg}</p>}

        <section className="mt-4">
          <h3 className="font-medium text-slate-800">Submit a document for {department.toUpperCase()}</h3>
          <p className="text-xs text-slate-500">Drafts are not searchable until an authorised reviewer (never you) approves them.</p>
          <form onSubmit={submit} className="mt-2 grid gap-2 text-sm">
            <label>Title <input name="title" required minLength={3} maxLength={200} className="mt-1 w-full rounded border border-slate-300 p-1.5" /></label>
            <label>Type <select name="doc_type" className="mt-1 w-full rounded border border-slate-300 p-1.5">{DOC_TYPES.map((t) => <option key={t}>{t}</option>)}</select></label>
            <label>Access <select name="access" className="mt-1 w-full rounded border border-slate-300 p-1.5">{ACCESS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
            <label>File <input name="file" type="file" required accept=".pdf,.docx,.xlsx,.csv,.pptx,.html,.md,.txt" className="mt-1 block" /></label>
            <label>Replaces document (optional) <input name="supersedes" maxLength={24} className="mt-1 w-full rounded border border-slate-300 p-1.5" /></label>
            <label>Effective from (for a new version) <input name="effective_from" type="date" className="mt-1 w-full rounded border border-slate-300 p-1.5" /></label>
            <button type="submit" className="justify-self-start rounded-md bg-blue-700 px-3 py-1.5 font-medium text-white">Submit for review</button>
          </form>
        </section>

        <section className="mt-6">
          <h3 className="font-medium text-slate-800">Waiting for your review</h3>
          {queue.length === 0 && <p className="text-sm text-slate-500">Nothing to review.</p>}
          <ul className="mt-2 space-y-3">
            {queue.map((i) => (
              <li key={i.doc_id} className="rounded-md border border-slate-200 p-3 text-sm">
                <p className="font-medium">{i.title} <span className="text-slate-500">({i.doc_id}, owner {i.owner.toUpperCase()})</span></p>
                {i.kind === "cross_department" ? (
                  <>
                    <p className="text-slate-600">A {i.uploader_department.toUpperCase()} upload may contain {i.scopes[0]?.toUpperCase()} content. Its text is not shown to you.</p>
                    <div className="mt-2 flex gap-2">
                      <button type="button" className="rounded border px-2 py-1" onClick={() => act(api.cross(i.doc_id, "release"), "Released to the owner's review.")}>Not ours — release</button>
                      <button type="button" className="rounded border border-red-300 px-2 py-1 text-red-800" onClick={() => act(api.cross(i.doc_id, "block"), "Blocked.")}>Ours — block</button>
                    </div>
                  </>
                ) : (
                  <>
                    <p className="text-slate-600">{i.classification} · {i.access_scope}{i.co_owners?.length ? ` · joint with ${i.co_owners.join(", ")}` : ""}{i.reason ? ` · ${i.reason}` : ""}</p>
                    {i.preview && <pre className="mt-2 max-h-40 overflow-y-auto whitespace-pre-wrap rounded bg-slate-50 p-2 text-xs">{i.preview}</pre>}
                    <div className="mt-2 flex gap-2">
                      {i.scopes.map((s) => (
                        <button key={s} type="button" className="rounded bg-green-700 px-2 py-1 text-white" onClick={() => act(api.approve(i.doc_id, s), "Approved.")}>Approve for {s.toUpperCase()}</button>
                      ))}
                      {i.kind !== "awaiting_cross_review" && (
                        <button type="button" className="rounded border border-red-300 px-2 py-1 text-red-800" onClick={() => act(api.reject(i.doc_id, "rejected by reviewer"), "Rejected.")}>Reject</button>
                      )}
                    </div>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>

        {managed.length > 0 && (
          <section className="mt-6">
            <h3 className="font-medium text-slate-800">Published documents you manage</h3>
            <p className="text-xs text-slate-500">Retiring or removing access takes effect immediately and rebuilds the search index. Widening access needs a new reviewed version. Text already shown to people cannot be recalled.</p>
            <input aria-label="Filter managed documents" placeholder="Filter by title or ID" value={filter} onChange={(e) => setFilter(e.target.value)} className="mt-2 w-full rounded border border-slate-300 p-1.5 text-sm" />
            <ul className="mt-2 space-y-2">
              {managed.filter((d) => `${d.doc_id} ${d.title}`.toLowerCase().includes(filter.toLowerCase())).slice(0, 25).map((d) => (
                <li key={d.doc_id} className="rounded-md border border-slate-200 p-2 text-sm">
                  <p className="font-medium">{d.title} <span className="text-slate-500">({d.doc_id} · {d.classification})</span></p>
                  <div className="mt-1 flex flex-wrap items-center gap-1 text-xs">
                    <span className="text-slate-600">Readers:</span>
                    {d.read_principals.map((p) => (
                      <button key={p} type="button" disabled={d.read_principals.length < 2}
                        title={d.read_principals.length < 2 ? "A document must keep at least one reader; retire it instead." : `Remove access for ${p}`}
                        className="rounded border border-amber-300 px-1.5 py-0.5 text-amber-900 disabled:opacity-50"
                        onClick={() => { if (window.confirm(`Remove access for ${p} on ${d.doc_id}? This takes effect immediately.`)) act(api.revoke(d.doc_id, p), `Access for ${p} removed from ${d.doc_id}.`); }}>
                        {p} ✕
                      </button>
                    ))}
                    <button type="button" className="ml-auto rounded border border-red-300 px-2 py-0.5 text-red-800"
                      onClick={() => { if (window.confirm(`Retire ${d.doc_id} (${d.title})? It stops being searchable and cited immediately.`)) act(api.retire(d.doc_id), `${d.doc_id} retired.`); }}>
                      Retire
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="mt-6">
          <h3 className="font-medium text-slate-800">My submissions</h3>
          {mine.length === 0 && <p className="text-sm text-slate-500">None yet.</p>}
          <ul className="mt-2 space-y-1 text-sm">
            {mine.map((m) => <li key={m.doc_id}>{m.doc_id} · {m.title} — <strong>{m.lifecycle}</strong>{m.reason ? ` (${m.reason})` : ""}</li>)}
          </ul>
        </section>
      </div>
    </div>
  );
}
