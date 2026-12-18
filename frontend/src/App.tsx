import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, ask, type AuthMode, type Conversation, type Me, type Message, type Persona, type Stage } from "./api";
import { BrandReveal } from "./components/BrandReveal";
import { Composer } from "./components/Composer";
import { AttachableComposer } from "./components/Attachments";
import { ControlCenter } from "./components/ControlCenter";
import { Governance } from "./components/Governance";
import { MessageView, Progress } from "./components/MessageView";
import { SourceViewer } from "./components/SourceViewer";

/** Suggestions every signed-in employee may ask (employee-wide policies, their own directory
 * entry). Nothing here names restricted data; the server still authorizes every answer. */
const EXAMPLES: { label: string; q: string }[] = [
  { label: "Check a travel policy", q: "What is the domestic per diem for an L3 employee?" },
  { label: "Find an approver", q: "Who approves a purchase worth INR 3,00,000?" },
  { label: "Security procedure", q: "Within what time must a suspected security incident be reported?" },
  { label: "Your department", q: "Who is the head of my department?" },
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
  if (checking) return <div className="flex h-full items-center justify-center"><p className="anim-pulse text-sm text-fg-subtle" aria-live="polite">Loading…</p></div>;
  if (me) return <Workspace me={me} onSignOut={() => api.logout(me.auth_mode).finally(() => setMe(null))} />;
  return mode === "dev_persona" ? <PersonaGate onSignedIn={setMe} /> : <LoginForm onSignedIn={setMe} />;
}

function AuthFrame({ children }: { children: React.ReactNode }) {
  return (
    <div className="relative flex min-h-full items-center justify-center overflow-hidden px-4 py-12">
      <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 h-[420px] bg-[radial-gradient(ellipse_at_top,rgba(92,200,232,0.07),transparent_65%)]" />
      <div className="anim-fade-up relative w-full max-w-sm">{children}</div>
    </div>
  );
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
    <AuthFrame>
      <div className="mb-10 text-center">
        <p className="wordmark text-[28px]">SHANK CORP</p>
        <p className="mt-3 text-sm text-fg-muted">Knowledge Assistant</p>
      </div>
      <form onSubmit={submit} className="panel grid gap-4 p-6 shadow-[0_24px_80px_-24px_rgba(0,0,0,0.9)]">
        <div>
          <h1 className="text-base font-semibold text-fg">Sign in</h1>
          <p className="mt-1 text-xs text-fg-subtle">Use your employee ID. All data is synthetic.</p>
        </div>
        <label className="grid gap-1.5 text-xs font-medium text-fg-muted">Employee ID
          <input value={emp} onChange={(e) => setEmp(e.target.value)} autoComplete="username" required maxLength={16}
            className="field" aria-invalid={!!error} />
        </label>
        <label className="grid gap-1.5 text-xs font-medium text-fg-muted">Password
          <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" required maxLength={256}
            className="field" aria-invalid={!!error} />
        </label>
        {error && <p role="alert" className="anim-fade-in rounded-lg border border-bad/30 bg-bad/[0.07] px-3 py-2 text-sm text-bad">{error}</p>}
        <button type="submit" disabled={busy} className="btn btn-primary mt-1 h-10">{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </AuthFrame>
  );
}

function DevBanner() {
  return (
    <div role="note" className="border-b border-warn/20 bg-warn/[0.06] px-4 py-1.5 text-center text-xs text-warn">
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
    <div className="min-h-full">
      <DevBanner />
      <main className="anim-fade-up mx-auto max-w-2xl px-6 py-14">
        <p className="wordmark text-2xl">SHANK CORP</p>
        <h1 className="mt-6 text-lg font-semibold text-fg">Knowledge Assistant</h1>
        <p className="mt-1 text-sm text-fg-muted">Choose a synthetic employee persona. Answers are limited to the documents that person may read.</p>
        {error && <p role="alert" className="mt-4 rounded-lg border border-bad/30 bg-bad/[0.07] p-3 text-sm text-bad">{error}</p>}
        {!personas && !error && <p className="anim-pulse mt-4 text-fg-subtle" aria-live="polite">Loading personas…</p>}
        {personas?.length === 0 && <p className="mt-4 text-fg-muted">No personas are configured.</p>}
        <ul className="mt-6 grid gap-2 sm:grid-cols-2">
          {personas?.map((p) => (
            <li key={p.employee_id}>
              <button type="button"
                onClick={() => api.login(p.employee_id).then(onSignedIn, (e: unknown) => setError(e instanceof Error ? e.message : "Sign-in failed"))}
                className="w-full rounded-xl border border-line bg-surface p-3.5 text-left transition-colors hover:border-line-strong hover:bg-raised">
                <span className="block font-medium text-fg">{p.full_name}</span>
                <span className="text-sm text-fg-subtle">{p.employee_id} · {p.department.toUpperCase()} · {p.grade}</span>
              </button>
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}

const Icon = ({ d, className = "h-[18px] w-[18px]" }: { d: string; className?: string }) => (
  <svg aria-hidden="true" viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
);
const I = {
  plus: "M12 5v14M5 12h14",
  docs: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
  gauge: "M4 19a8 8 0 1 1 16 0M12 19l4-6",
  panel: "M4 5h16v14H4zM9 5v14",
  out: "M15 12H4m4-4-4 4 4 4M13 5h6v14h-6",
  trash: "M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12",
  menu: "M4 7h16M4 12h16M4 17h16",
};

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
  const [navOpen, setNavOpen] = useState(false);          // mobile drawer
  const [collapsed, setCollapsed] = useState(false);       // desktop rail
  const [docsOpen, setDocsOpen] = useState(false);
  const [opsOpen, setOpsOpen] = useState(false);
  const [revealKey, setRevealKey] = useState(0);           // bumps only on New conversation
  // Display hint only: the server re-checks these roles on every /api/ops request.
  const isOps = me.roles.some((r) => r.startsWith("system_admin:") || r.startsWith("security_auditor:"));
  const abortRef = useRef<AbortController | null>(null);
  const abandonRef = useRef(false); // New conversation during an answer: drop its "stopped" note
  const endRef = useRef<HTMLDivElement>(null);

  const refresh = useCallback(() => api.conversations().then(setConvs).catch(() => setConvs([])), []);
  // Phase 10: the attach button appears only when the server has attachments enabled.
  const [attachOn, setAttachOn] = useState(false);
  useEffect(() => { api.health().then((h) => setAttachOn(!!h.attachments)).catch(() => setAttachOn(false)); }, []);
  const ensureConversation = async () => {
    const cid = (await api.newConversation()).conversation_id;
    setActive(cid); refresh();
    return cid;
  };
  const composer = (size: "large" | "compact") => attachOn
    ? <AttachableComposer conversationId={active} ensureConversation={ensureConversation} value={question}
        onChange={setQuestion} onSubmit={() => submit(question)} onStop={() => abortRef.current?.abort()}
        busy={busy} size={size} autoFocus />
    : <Composer value={question} onChange={setQuestion} onSubmit={() => submit(question)}
        onStop={() => abortRef.current?.abort()} busy={busy} size={size} autoFocus />;
  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: "end", behavior: "smooth" }); }, [messages, stage]);

  const open = async (id: string) => {
    if (busy) return;
    setActive(id); setError(null); setNavOpen(false);
    try { setMessages((await api.conversation(id)).messages); }
    catch { setError("This conversation is not available."); setMessages([]); }
  };
  const startNew = () => {
    if (busy) { abandonRef.current = true; abortRef.current?.abort(); }
    setActive(null); setMessages([]); setError(null); setNavOpen(false); setQuestion("");
    setRevealKey((k) => k + 1);
  };

  const submit = async (text: string) => {
    const q = text.trim();
    if (!q || busy) return;
    setBusy(true); setError(null); setStage("understanding"); setSources([]); setQuestion("");
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const cid = active ?? (await api.newConversation()).conversation_id;
      if (!active && !ctrl.signal.aborted) setActive(cid);
      await ask(cid, q, (e) => {
        if (e.event === "accepted") setMessages((m) => [...m, e.data.user_message]);
        else if (e.event === "progress") { setStage(e.data.stage); if (e.data.sources) setSources(e.data.sources); }
        else if (e.event === "answer") setMessages((m) => [...m, e.data.message]);
        else if (e.event === "error") setError(e.data.message);
      }, ctrl.signal);
    } catch (e) {
      if (ctrl.signal.aborted && abandonRef.current) {
        abandonRef.current = false;
      } else if (ctrl.signal.aborted) {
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

  const welcome = messages.length === 0 && !busy;
  const firstName = me.full_name.split(" ")[0];
  const navItem = "flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-sm text-fg-muted transition-colors hover:bg-overlay hover:text-fg";
  const rail = collapsed ? "md:w-[68px]" : "md:w-[272px]";

  return (
    <div className="flex h-full flex-col">
      {me.auth_mode === "dev_persona" && <DevBanner />}
      <div className="relative flex min-h-0 flex-1">
        {navOpen && <div className="anim-fade-in fixed inset-0 z-30 bg-black/50 md:hidden" onClick={() => setNavOpen(false)} aria-hidden="true" />}
        <nav id="conversations" aria-label="Conversations"
          className={`${navOpen ? "translate-x-0" : "-translate-x-full"} fixed inset-y-0 left-0 z-40 flex w-[272px] flex-col border-r border-line bg-surface transition-[transform,width] duration-300 ease-[cubic-bezier(.2,.7,.2,1)] md:static md:translate-x-0 ${rail}`}>
          <div className={`flex h-14 items-center ${collapsed ? "md:justify-center" : "justify-between"} px-3`}>
            <span className={`wordmark pl-1.5 text-[13px] ${collapsed ? "md:hidden" : ""}`}>SHANK CORP</span>
            <button type="button" onClick={() => setCollapsed(!collapsed)} className="btn btn-ghost hidden h-8 w-8 p-0 md:inline-flex"
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!collapsed}>
              <Icon d={I.panel} />
            </button>
          </div>
          <div className="px-3 pb-2">
            <button type="button" onClick={startNew} title="New conversation"
              className={`btn w-full justify-start gap-3 border-line-strong bg-raised ${collapsed ? "md:justify-center md:px-0" : ""}`}>
              <Icon d={I.plus} /><span className={collapsed ? "md:sr-only" : ""}>New conversation</span>
            </button>
          </div>
          <div className={`min-h-0 flex-1 overflow-y-auto px-3 py-2 ${collapsed ? "md:invisible" : ""}`}>
            <p className="eyebrow px-2.5 pb-2">History</p>
            <ul className="space-y-0.5">
              {convs.length === 0 && <li className="px-2.5 text-sm text-fg-subtle">No conversations yet.</li>}
              {convs.map((c) => (
                <li key={c.conversation_id} className="group relative flex items-center">
                  <button type="button" onClick={() => open(c.conversation_id)} aria-current={c.conversation_id === active ? "page" : undefined}
                    title={c.title}
                    className={`flex-1 truncate rounded-lg py-2 pr-8 pl-2.5 text-left text-[13px] transition-colors ${c.conversation_id === active ? "bg-overlay text-fg" : "text-fg-muted hover:bg-overlay/60 hover:text-fg"}`}>
                    {c.title}
                  </button>
                  <button type="button" onClick={() => remove(c.conversation_id)} aria-label={`Delete conversation: ${c.title}`}
                    className="absolute right-1 rounded-md p-1 text-fg-subtle opacity-0 transition-opacity group-hover:opacity-100 hover:text-bad focus-visible:opacity-100">
                    <Icon d={I.trash} className="h-4 w-4" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <div className="space-y-0.5 border-t border-line p-3">
            <button type="button" onClick={() => { setDocsOpen(true); setNavOpen(false); }} className={`${navItem} ${collapsed ? "md:justify-center" : ""}`} title="Documents">
              <Icon d={I.docs} /><span className={collapsed ? "md:sr-only" : ""}>Documents</span>
            </button>
            {isOps && (
              <button type="button" onClick={() => { setOpsOpen(true); setNavOpen(false); }} className={`${navItem} ${collapsed ? "md:justify-center" : ""}`} title="Control Center">
                <Icon d={I.gauge} /><span className={collapsed ? "md:sr-only" : ""}>Control Center</span>
              </button>
            )}
            <div className={`mt-2 flex items-center gap-3 rounded-lg px-2.5 py-2 ${collapsed ? "md:justify-center md:px-0" : ""}`}>
              <span aria-hidden="true" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-line-strong bg-raised text-xs font-semibold text-titanium">
                {me.full_name.split(" ").map((p) => p[0]).slice(0, 2).join("")}
              </span>
              <span className={`min-w-0 flex-1 ${collapsed ? "md:hidden" : ""}`}>
                <span className="block truncate text-[13px] font-medium text-fg">{me.full_name}</span>
                <span className="block truncate text-[11px] text-fg-subtle">{me.department.toUpperCase()} · {me.grade} · {me.employee_id}</span>
              </span>
              <button type="button" onClick={onSignOut} className={`btn btn-ghost h-8 w-8 shrink-0 p-0 ${collapsed ? "md:hidden" : ""}`}
                aria-label={me.auth_mode === "dev_persona" ? "Switch persona" : "Sign out"} title={me.auth_mode === "dev_persona" ? "Switch persona" : "Sign out"}>
                <Icon d={I.out} />
              </button>
            </div>
          </div>
        </nav>

        <main className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-14 items-center gap-2 px-3 md:hidden">
            <button type="button" className="btn btn-ghost h-9 w-9 p-0" aria-expanded={navOpen} aria-controls="conversations"
              aria-label="Open navigation" onClick={() => setNavOpen(!navOpen)}>
              <Icon d={I.menu} />
            </button>
            <span className="wordmark text-[13px]">SHANK CORP</span>
          </header>

          {welcome ? (
            <div className="flex flex-1 flex-col items-center justify-center overflow-y-auto px-4 pb-[8vh]">
              <div className="w-full max-w-[720px]">
                <div className="flex justify-center">
                  <BrandReveal playKey={revealKey} className="text-[clamp(1.75rem,5.4vw,3.6rem)]" />
                </div>
                <h1 className="anim-fade-up mt-8 text-center text-[clamp(1.05rem,2vw,1.35rem)] font-normal text-fg-muted [animation-delay:.25s]">
                  How can I help you today, {firstName}?
                </h1>
                <div className="anim-fade-up mt-8 [animation-delay:.4s]">
                  {composer("large")}
                </div>
                {error && <p role="alert" className="mt-4 rounded-xl border border-bad/30 bg-bad/[0.06] p-3 text-sm text-bad">{error}</p>}
                <ul className="anim-fade-up mt-5 flex flex-wrap justify-center gap-2 [animation-delay:.55s]" aria-label="Example questions">
                  {EXAMPLES.map((ex) => (
                    <li key={ex.q}>
                      <button type="button" onClick={() => submit(ex.q)} title={ex.q} aria-label={ex.q}
                        className="rounded-full border border-line bg-surface px-3.5 py-1.5 text-[13px] text-fg-muted transition-colors hover:border-line-strong hover:bg-raised hover:text-fg">
                        {ex.label}
                      </button>
                    </li>
                  ))}
                </ul>
                <p className="mt-10 text-center text-[11px] text-fg-subtle">Every answer is checked against documents you are allowed to read. If the evidence is not there, the assistant says so.</p>
              </div>
            </div>
          ) : (
            <>
              <div className="flex-1 overflow-y-auto" aria-live="polite">
                <div className="mx-auto w-full max-w-[780px] space-y-8 px-4 pt-6 pb-8 sm:px-6 md:pt-10">
                  {messages.map((m) => <MessageView key={m.message_id} message={m} onCite={(mid, n, kind) => setViewer({ mid, n, kind })} />)}
                  {busy && <Progress stage={stage} sources={sources} />}
                  {error && <p role="alert" className="anim-fade-in rounded-xl border border-bad/30 bg-bad/[0.06] p-3 text-sm text-bad">{error}</p>}
                  <div ref={endRef} />
                </div>
              </div>
              <div className="anim-fade-up mx-auto w-full max-w-[780px] px-4 pb-4 sm:px-6">
                {composer("compact")}
                <p className="mt-2 text-center text-[11px] text-fg-subtle">Answers appear only after every claim is verified against its source.</p>
              </div>
            </>
          )}
        </main>
      </div>
      {opsOpen && <ControlCenter onClose={() => setOpsOpen(false)} />}
      {docsOpen && <Governance department={me.department} onClose={() => setDocsOpen(false)} />}
      {viewer && <SourceViewer messageId={viewer.mid} number={viewer.n} kind={viewer.kind} onClose={() => setViewer(null)} />}
    </div>
  );
}
