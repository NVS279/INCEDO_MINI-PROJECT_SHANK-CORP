import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Source, type TableView } from "../api";
import { TableCitation } from "./TableCitation";

/** Accessible dialog showing a verified citation in its source: page image with highlight boxes
 * (PDF) or the extracted text with the quoted span marked. Every load is re-authorized by the API;
 * "not available" covers revoked, withdrawn and never-existing sources alike. */
export function SourceViewer({ messageId, number, kind = "document", onClose }: {
  messageId: string; number: number; kind?: "document" | "sql"; onClose: () => void;
}) {
  const [source, setSource] = useState<Source | null>(null);
  const [data, setData] = useState<TableView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let live = true;
    setSource(null);
    setData(null);
    setError(null);
    const fail = (e: unknown) => live && setError(
      e instanceof ApiError && e.status === 404 ? "This source is not available to you." : "Could not load the source.",
    );
    if (kind === "sql") api.sqlSource(messageId, number).then((t) => live && setData(t), fail);
    else api.source(messageId, number).then((s) => live && setSource(s), fail);
    return () => { live = false; };
  }, [messageId, number, kind]);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="anim-fade-in fixed inset-0 z-40 flex justify-end bg-black/50 backdrop-blur-[2px]" onClick={onClose}>
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="source-title"
        className="anim-drawer flex h-full w-full max-w-3xl flex-col border-l border-line bg-surface shadow-[-24px_0_60px_-20px_rgba(0,0,0,0.8)]"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-start justify-between gap-4 border-b border-line px-6 py-5">
          <div className="min-w-0">
            <p className="eyebrow">
              {kind === "sql" ? `Data source D${number}` : `Source ${number}`}
            </p>
            <h2 id="source-title" className="mt-1 truncate text-lg font-semibold text-fg">
              {source?.title ?? data?.title ?? (error ? "Source unavailable" : "Loading source…")}
            </h2>
          </div>
          <button ref={closeRef} type="button" onClick={onClose}
            className="btn">
            Close
          </button>
        </header>
        <div className="flex-1 overflow-y-auto px-6 py-5">
          {error && <p role="alert" className="rounded-xl border border-line bg-raised p-4 text-fg-muted">{error}</p>}
          {!source && !data && !error && <p aria-live="polite" className="anim-pulse text-fg-subtle">Loading…</p>}
          {source && <SourceBody source={source} />}
          {data && <TableCitation table={data} />}
        </div>
      </section>
    </div>
  );
}

function SourceBody({ source }: { source: Source }) {
  const meta: [string, string][] = [
    ["Document", source.doc_id],
    ["Owner", source.owner],
    ["Version", source.version || "—"],
    ["Effective", source.effective || "—"],
    ["Classification", source.classification],
    ["Location", source.location],
  ];
  return (
    <div className="space-y-5">
      <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-1.5 rounded-xl border border-line bg-raised/50 p-4 text-sm">
        {meta.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-fg-subtle">{k}</dt>
            <dd className="break-words text-fg">{v}</dd>
          </div>
        ))}
      </dl>
      <figure className="rounded-xl border border-accent/25 bg-accent/[0.05] p-4">
        <figcaption className="eyebrow mb-2 !text-accent">Verified quote</figcaption>
        <blockquote className="leading-relaxed text-fg">“{source.quote}”</blockquote>
      </figure>
      <p className={`flex items-start gap-2 text-sm ${source.precision === "exact" ? "text-ok" : "text-warn"}`}>
        <span className="font-semibold">
          {source.precision === "exact" ? "Exact highlight." : "Approximate highlight."}
        </span>{" "}
        {source.precision_note}
      </p>
      {source.viewer === "table" && source.table
        ? <TableCitation table={source.table} />
        : source.viewer === "pdf_page"
        ? source.pages.map((p) => <PdfPage key={p.page} page={p} title={source.title} />)
        : (
          <div className="rounded-xl border border-line bg-ink p-4 font-mono text-[13px] leading-relaxed whitespace-pre-wrap break-words text-fg-muted">
            {source.text_before && <span>…{source.text_before}</span>}
            <mark className="rounded bg-accent/25 px-0.5 text-fg ring-1 ring-accent/50">{source.quote}</mark>
            {source.text_after && <span>{source.text_after}…</span>}
          </div>
        )}
    </div>
  );
}

function PdfPage({ page, title }: { page: Source["pages"][number]; title: string }) {
  const ref = useRef<HTMLDivElement>(null);
  // Scroll only after the image has its real height; before that every box sits at the top.
  const showHighlight = () =>
    ref.current?.querySelector("[data-highlight]")?.scrollIntoView?.({ block: "center" });
  return (
    <div>
      <p className="eyebrow mb-2">Page {page.page}</p>
      <div ref={ref} className="relative w-full overflow-hidden rounded-lg border border-line bg-white">
        <img src={page.image_url} alt={`Page ${page.page} of ${title}`} className="block w-full" onLoad={showHighlight} />
        {page.boxes.map((b, i) => (
          <div
            key={i}
            data-highlight
            aria-hidden="true"
            className="absolute rounded-sm bg-cyan-300/30 ring-2 ring-cyan-500"
            style={{
              left: `${(b[0] / page.width) * 100}%`,
              top: `${(b[1] / page.height) * 100}%`,
              width: `${((b[2] - b[0]) / page.width) * 100}%`,
              height: `${((b[3] - b[1]) / page.height) * 100}%`,
            }}
          />
        ))}
      </div>
    </div>
  );
}
