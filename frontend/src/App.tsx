import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, ask, type AuthMode, type Conversation, type Me, type Message, type Persona, type Stage } from "./api";
import { ControlCenter } from "./components/ControlCenter";
import { Governance } from "./components/Governance";
import { MessageView, Progress } from "./components/MessageView";
import { SourceViewer } from "./components/SourceViewer";

const EXAMPLES = [
  "What is the domestic per diem for an L3 employee?",
  "Who approves a purchase worth INR 3,00,000?",
  "Within what time must a suspected security incident be reported?",
];

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [mode, setMode] = useState<AuthMode>("session");
  const [checking, setChecking] = useState(true);
  useEffect(() => {
    // Default to real sign-in; the persona picker only appears if the server says dev mode.
    api.authMode().then((m) => setMode(m.mode), () => setMode("session"))
      .finally(() => api.me().then(setMe, () => setMe(null)).finally(() => setChecking(false)));
  }, []);
  if (checking) return <p className="p-6 text-slate-500" aria-live="polite">Loading…</p>;
  if (me) return <Workspace me={me} onSignOut={() => api.logout(me.auth_mode).finally(() => setMe(null))} />;
  return mode === "dev_persona" ? <PersonaGate onSignedIn={setMe} /> : <LoginForm onSignedIn={setMe} />;
}

function LoginForm({ onSignedIn }: { onSignedIn: (m: Me) => void }) {
  const [emp, setEmp] = useState("");
  const [pw, setPw] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    api.passwordLogin(emp.trim(), pw)
      .then(onSignedIn, (err: unknown) => setError(err instanceof Error ? err.message : "Sign-in failed."))
      .finally(() => { setBusy(false); setPw(""); });
  };
  return (
    <main className="mx-auto mt-16 max-w-sm p-6">
      <h1 className="text-2xl font-semibold text-slate-900">SHANK CORP Knowledge Assistant</h1>
      <p className="mt-1 text-sm text-slate-600">Sign in with your employee ID. All data is synthetic.</p>
      <form onSubmit={submit} className="mt-4 grid gap-3 text-sm">
        <label>Employee ID
          <input value={emp} onChange={(e) => setEmp(e.target.value)} autoComplete="username" required maxLength={16}
            className="mt-1 w-full rounded border border-slate-300 p-2" />
        </label>
        <label>Password
          <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" required maxLength={256}
            className="mt-1 w-full rounded border border-slate-300 p-2" />
        </label>
        {error && <p role="alert" className="rounded-md bg-red-50 p-2 text-red-800">{error}</p>}
        <button type="submit" disabled={busy} className="rounded-md bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50">Sign in</button>
      </form>
    </main>
  );
}

function DevBanner() {
  return (
    <div role="note" className="bg-amber-100 px-4 py-1.5 text-center text-xs text-amber-900">
      Development persona — local testing only, not production sign-in (real login arrives in Phase 6). All data is synthetic.
    </div>
  );
}

function PersonaGate({ onSignedIn }: { onSignedIn: (m: Me) => void }) {
  const [personas, setPersonas] = useState<Persona[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.personas().then(setPersonas, () => setError("The assistant service is not reachable. Is the API running?"));
  }, []);
  return (
    <div className="min-h-screen">
      <DevBanner />
      <main className="mx-auto max-w-2xl p-6">
        <h1 className="text-2xl font-semibold text-slate-900">SHANK CORP Knowledge Assistant</h1>
        <p className="mt-1 text-slate-600">Choose a synthetic employee persona. Answers are limited to the documents that person may read.</p>
        {error && <p role="alert" className="mt-4 rounded-md bg-red-50 p-3 text-red-800">{error}</p>}
        {!personas && !error && <p className="mt-4 text-slate-500" aria-live="polite">Loading personas…</p>}
        {personas?.length === 0 && <p className="mt-4 text-slate-600">No personas are configured.</p>}
        <ul className="mt-4 grid gap-2 sm:grid-cols-2">
          {personas?.map((p) => (
            <li key={p.employee_id}>
              <button type="button"
                onClick={() => api.login(p.employee_id).then(onSignedIn, (e: unknown) => setError(e instanceof Error ? e.message : "Sign-in failed"))}
                className="w-full rounded-lg border border-slate-200 bg-white p-3 text-left shadow-sm hover:border-blue-400">
                <span className="block font-medium text-slate-900">{p.full_name}</span>
                <span className="text-sm text-slate-600">{p.employee_id} · {p.department.toUpperCase()} · {p.grade}</span>
              </button>
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}

function Workspace({ me, onSignOut }: { me: Me; onSignOut: () => void }) {
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [stage, setStage] = useState<Stage | null>(null);
  const [sources, setSources] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [viewer, setViewer] = useState<{ mid: string; n: number; kind?: "document" | "sql" } | null>(null);
  const [navOpen, setNavOpen] = useState(false);
  const [docsOpen, setDocsOpen] = useState(false);
  const [opsOpen, setOpsOpen] = useState(false);
  // Display hint only: the server re-checks these roles on every /api/ops request.
  const isOps = me.roles.some((r) => r.startsWith("system_admin:") || r.startsWith("security_auditor:"));
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const refresh = useCallback(() => api.conversations().then(setConvs).catch(() => setConvs([])), []);
  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: "end" }); }, [messages, stage]);

  const open = async (id: string) => {
    setActive(id); setError(null); setNavOpen(false);
    try { setMessages((await api.conversation(id)).messages); }
    catch { setError("This conversation is not available."); setMessages([]); }
  };
  const startNew = () => { setActive(null); setMessages([]); setError(null); setNavOpen(false); };

  const submit = async (text: string) => {
    const q = text.trim();
    if (!q || busy) return;
    setBusy(true); setError(null); setStage("understanding"); setSources([]); setQuestion("");
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const cid = active ?? (await api.newConversation()).conversation_id;
      if (!active) setActive(cid);
      await ask(cid, q, (e) => {
        if (e.event === "accepted") setMessages((m) => [...m, e.data.user_message]);
        else if (e.event === "progress") { setStage(e.data.stage); if (e.data.sources) setSources(e.data.sources); }
        else if (e.event === "answer") setMessages((m) => [...m, e.data.message]);
        else if (e.event === "error") setError(e.data.message);
      }, ctrl.signal);
    } catch (e) {
      if (ctrl.signal.aborted) {
        setMessages((m) => [...m, { message_id: `local-${Date.now()}`, role: "assistant", text: "You stopped this answer. Nothing was shown from it.", status: "cancelled", created_at: "", citations: [], why: null, label: "" }]);
      } else if (e instanceof ApiError && e.status === 401) {
        onSignOut();
      } else {
        setError(e instanceof Error ? e.message : "The assistant is temporarily unavailable.");
      }
    } finally {
      setBusy(false); setStage(null); abortRef.current = null; refresh();
    }
  };

  const remove = async (id: string) => {
    await api.deleteConversation(id).catch(() => undefined);
    if (id === active) startNew();
    refresh();
  };

  return (
    <div className="flex h-screen flex-col">
      {me.auth_mode === "dev_persona" && <DevBanner />}
      <header className="flex items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2">
        <div className="flex items-center gap-2">
          <button type="button" className="rounded-md border border-slate-300 px-2 py-1 text-sm md:hidden"
            aria-expanded={navOpen} aria-controls="conversations" onClick={() => setNavOpen(!navOpen)}>
            Chats
          </button>
          <h1 className="font-semibold text-slate-900">SHANK CORP <span className="font-normal text-slate-500">Knowledge Assistant</span></h1>
        </div>
        <div className="flex items-center gap-3 text-sm">
          <span className="hidden text-slate-600 sm:inline">{me.full_name} · {me.department.toUpperCase()} {me.grade}</span>
          {isOps && <button type="button" onClick={() => setOpsOpen(true)} className="rounded-md border border-slate-300 px-2 py-1 hover:bg-slate-100">Control Center</button>}
          <button type="button" onClick={() => setDocsOpen(true)} className="rounded-md border border-slate-300 px-2 py-1 hover:bg-slate-100">Documents</button>
          <button type="button" onClick={onSignOut} className="rounded-md border border-slate-300 px-2 py-1 hover:bg-slate-100">
            {me.auth_mode === "dev_persona" ? "Switch persona" : "Sign out"}
          </button>
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        <nav id="conversations" aria-label="Conversations"
          className={`${navOpen ? "flex" : "hidden"} absolute inset-y-0 left-0 z-30 mt-[76px] w-72 flex-col border-r border-slate-200 bg-white md:static md:mt-0 md:flex`}>
          <div className="p-3">
            <button type="button" onClick={startNew} className="w-full rounded-md bg-blue-700 px-3 py-2 text-sm font-medium text-white hover:bg-blue-800">New conversation</button>
          </div>
          <ul className="flex-1 overflow-y-auto px-2 pb-3">
            {convs.length === 0 && <li className="px-2 text-sm text-slate-500">No conversations yet.</li>}
            {convs.map((c) => (
              <li key={c.conversation_id} className="group flex items-center gap-1">
                <button type="button" onClick={() => open(c.conversation_id)} aria-current={c.conversation_id === active ? "page" : undefined}
                  className={`flex-1 truncate rounded-md px-2 py-1.5 text-left text-sm ${c.conversation_id === active ? "bg-blue-50 text-blue-900" : "text-slate-700 hover:bg-slate-100"}`}>
                  {c.title}
                </button>
                <button type="button" onClick={() => remove(c.conversation_id)} aria-label={`Delete conversation: ${c.title}`}
                  className="rounded px-1.5 text-slate-400 hover:bg-red-50 hover:text-red-700">×</button>
              </li>
            ))}
          </ul>
        </nav>
        <main className="flex min-w-0 flex-1 flex-col">
          <div className="flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
            {messages.length === 0 && !busy && (
              <div className="mx-auto mt-8 max-w-xl text-center">
                <h2 className="text-lg font-semibold text-slate-800">Ask about SHANK CORP policies and records</h2>
                <p className="mt-1 text-sm text-slate-600">Every answer cites the documents you are allowed to read. If the evidence is not there, the assistant says so.</p>
                <ul className="mt-4 space-y-2">
                  {EXAMPLES.map((ex) => (
                    <li key={ex}><button type="button" onClick={() => submit(ex)} className="w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-left text-sm text-slate-700 hover:border-blue-400">{ex}</button></li>
                  ))}
                </ul>
              </div>
            )}
            {messages.map((m) => <MessageView key={m.message_id} message={m} onCite={(mid, n, kind) => setViewer({ mid, n, kind })} />)}
            {busy && <Progress stage={stage} sources={sources} />}
            {error && <p role="alert" className="max-w-[92%] rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}
            <div ref={endRef} />
          </div>
          <form className="border-t border-slate-200 bg-white p-3" onSubmit={(e) => { e.preventDefault(); submit(question); }}>
            <label htmlFor="question" className="sr-only">Your question</label>
            <div className="flex gap-2">
              <textarea id="question" rows={2} maxLength={1000} value={question} disabled={busy}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(question); } }}
                placeholder="Ask a question (Enter to send, Shift+Enter for a new line)"
                className="flex-1 resize-none rounded-md border border-slate-300 p-2 text-sm disabled:bg-slate-100" />
              {busy ? (
                <button type="button" onClick={() => abortRef.current?.abort()} className="rounded-md border border-slate-300 px-4 text-sm hover:bg-slate-100">Stop</button>
              ) : (
                <button type="submit" disabled={!question.trim()} className="rounded-md bg-blue-700 px-4 text-sm font-medium text-white disabled:opacity-50">Ask</button>
              )}
            </div>
          </form>
        </main>
      </div>
      {opsOpen && <ControlCenter onClose={() => setOpsOpen(false)} />}
      {docsOpen && <Governance department={me.department} onClose={() => setDocsOpen(false)} />}
      {viewer && <SourceViewer messageId={viewer.mid} number={viewer.n} kind={viewer.kind} onClose={() => setViewer(null)} />}
    </div>
  );
}
