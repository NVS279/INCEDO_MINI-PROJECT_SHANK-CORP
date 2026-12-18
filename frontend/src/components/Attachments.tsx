import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Attachment } from "../api";
import { Composer } from "./Composer";

/** Phase 10 (ADR 0030): personal attachments for one conversation. Rendered only when the server
 * reports `attachments: true` on /api/health; otherwise the app uses the plain Composer. Files are
 * processed once on upload (parse/OCR/embedding happen on the server); the chips show only
 * metadata. Image thumbnails are local object URLs - the image is never fetched back. */
export const ACCEPT = ".pdf,.docx,.xlsx,.csv,.md,.txt,.png,.jpg,.jpeg";
const RETRYABLE = new Set(["processing_timeout", "resources_unavailable", "network"]);

interface Item {
  key: string; name: string; status: "uploading" | "ready" | "rejected";
  message: string; reason: string; id?: string; file?: File; thumb?: string; detail?: string;
}

const fromServer = (a: Attachment): Item => ({
  key: a.attachment_id, id: a.attachment_id, name: a.filename, status: a.status, reason: a.reason,
  message: a.message,
  detail: a.status === "ready" ? `${a.file_type.toUpperCase()}${a.ocr ? " · OCR text" : ""}${a.pages ? ` · ${a.pages} p` : ""}` : "",
});

export function AttachableComposer({ conversationId, ensureConversation, value, onChange, onSubmit, onStop, busy, size, autoFocus }: {
  conversationId: string | null; ensureConversation: () => Promise<string>;
  value: string; onChange: (v: string) => void; onSubmit: () => void; onStop: () => void; busy: boolean;
  size?: "large" | "compact"; autoFocus?: boolean;
}) {
  const [items, setItems] = useState<Item[]>([]);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const own = useRef<string | null>(null); // conversation created by our own upload: keep local chips
  const pending = useRef<Promise<string> | null>(null); // one new conversation for a multi-file drop
  const uploading = items.some((i) => i.status === "uploading");

  useEffect(() => {
    if (!conversationId) { setItems([]); own.current = null; pending.current = null; return; }
    if (own.current === conversationId) return;
    let live = true;
    api.attachments(conversationId).then((a) => { if (live) setItems(a.map(fromServer)); }).catch(() => undefined);
    return () => { live = false; };
  }, [conversationId]);
  useEffect(() => () => items.forEach((i) => i.thumb && URL.revokeObjectURL(i.thumb)), []); // eslint-disable-line react-hooks/exhaustive-deps

  const send = async (key: string, file: File) => {
    setItems((xs) => xs.map((x) => x.key === key ? { ...x, status: "uploading", message: "" } : x));
    try {
      let cid = conversationId;
      if (!cid) {
        pending.current ??= ensureConversation();
        cid = await pending.current;
        own.current = cid;
      }
      const a = await api.uploadAttachment(cid, file);
      setItems((xs) => xs.map((x) => x.key === key ? { ...fromServer(a), key, file, thumb: x.thumb } : x));
    } catch (e) {
      const message = e instanceof ApiError ? e.message : "Upload failed. Check the connection and retry.";
      setItems((xs) => xs.map((x) => x.key === key ? { ...x, status: "rejected", reason: "network", message } : x));
    }
  };
  const add = (files: FileList | File[]) => {
    for (const file of Array.from(files)) {
      const key = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      const thumb = /^image\/(png|jpeg)$/.test(file.type) ? URL.createObjectURL(file) : undefined;
      setItems((xs) => [...xs, { key, name: file.name, status: "uploading", message: "", reason: "", file, thumb }]);
      void send(key, file);
    }
  };
  const remove = async (it: Item) => {
    if (it.id && conversationId) {
      try { await api.deleteAttachment(conversationId, it.id); } catch { /* already gone */ }
    }
    if (it.thumb) URL.revokeObjectURL(it.thumb);
    setItems((xs) => xs.filter((x) => x.key !== it.key));
  };

  const button = (
    <>
      <input ref={input} type="file" multiple accept={ACCEPT} className="hidden" data-testid="attach-input"
        onChange={(e) => { if (e.target.files) add(e.target.files); e.target.value = ""; }} />
      <button type="button" onClick={() => input.current?.click()} disabled={busy}
        aria-label="Attach files" title="Attach files (PDF, Word, Excel, CSV, text, PNG/JPEG)"
        className="grid h-9 w-9 place-items-center rounded-full text-fg-muted transition-colors hover:bg-white/[0.06] hover:text-fg disabled:opacity-40">
        <svg aria-hidden="true" viewBox="0 0 20 20" className="h-[18px] w-[18px]"><path d="M14.5 9.5 9 15a3.5 3.5 0 0 1-5-5l6.2-6.2a2.3 2.3 0 0 1 3.3 3.3L7.4 13.2a1.2 1.2 0 0 1-1.7-1.7L11 6.2" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
      </button>
    </>
  );

  return (
    <div className="relative"
      onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDragging(true); } }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false); }}
      onDrop={(e) => { e.preventDefault(); setDragging(false); if (!busy && e.dataTransfer.files.length) add(e.dataTransfer.files); }}>
      {items.length > 0 && (
        <ul className="mb-2 flex flex-wrap gap-2" aria-label="Attachments">
          {items.map((it) => (
            <li key={it.key} title={it.message || it.name}
              className={`anim-fade-in flex max-w-[280px] items-center gap-2 rounded-xl border bg-surface py-1.5 pl-1.5 pr-2 text-[12px] ${it.status === "rejected" ? "border-bad/40" : "border-line"}`}>
              {it.thumb
                ? <img src={it.thumb} alt="" className="h-8 w-8 rounded-lg object-cover" />
                : <span aria-hidden="true" className="grid h-8 w-8 place-items-center rounded-lg bg-raised text-[10px] font-medium uppercase text-fg-muted">{it.name.split(".").pop()?.slice(0, 4)}</span>}
              <span className="min-w-0">
                <span className="block truncate text-fg">{it.name}</span>
                <span className={`block truncate ${it.status === "rejected" ? "text-bad" : "text-fg-subtle"}`}>
                  {it.status === "uploading" ? <span className="inline-flex items-center gap-1"><span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />Reading…</span>
                    : it.status === "ready" ? (it.detail || "Ready") : it.message || "Could not be processed"}
                </span>
              </span>
              {it.status === "rejected" && it.file && RETRYABLE.has(it.reason) && (
                <button type="button" onClick={() => it.file && void send(it.key, it.file)} className="text-accent hover:underline" aria-label={`Retry ${it.name}`}>Retry</button>
              )}
              {it.status !== "uploading" && (
                <button type="button" onClick={() => void remove(it)} aria-label={`Remove ${it.name}`}
                  className="ml-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full text-fg-subtle hover:bg-white/[0.08] hover:text-fg">×</button>
              )}
            </li>
          ))}
        </ul>
      )}
      <Composer value={value} onChange={onChange} onSubmit={() => { if (!uploading) onSubmit(); }} onStop={onStop} busy={busy}
        size={size} autoFocus={autoFocus} extraActions={button} />
      {dragging && (
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 grid place-items-center rounded-[20px] border-2 border-dashed border-accent/60 bg-surface/85 text-sm text-accent backdrop-blur-sm">
          Drop files to attach to this conversation
        </div>
      )}
    </div>
  );
}
