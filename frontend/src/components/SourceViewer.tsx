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
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/40" onClick={onClose}>
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="source-title"
        className="flex h-full w-full max-w-3xl flex-col bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 p-4">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              {kind === "sql" ? `Data source D${number}` : `Source ${number}`}
            </p>
            <h2 id="source-title" className="truncate text-lg font-semibold text-slate-900">
              {source?.title ?? data?.title ?? (error ? "Source unavailable" : "Loading source…")}
            </h2>
          </div>
          <button ref={closeRef} type="button" onClick={onClose}
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100">
            Close
          </button>
        </header>
        <div className="flex-1 overflow-y-auto p-4">
          {error && <p role="alert" className="rounded-md bg-slate-100 p-3 text-slate-700">{error}</p>}
          {!source && !data && !error && <p aria-live="polite" className="text-slate-500">Loading…</p>}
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
    <div className="space-y-4">
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {meta.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="font-medium text-slate-500">{k}</dt>
            <dd className="text-slate-800">{v}</dd>
          </div>
        ))}
      </dl>
      <figure className="rounded-md border-l-4 border-amber-400 bg-amber-50 p-3">
        <figcaption className="mb-1 text-xs font-semibold uppercase text-amber-800">Verified quote</figcaption>
        <blockquote className="text-slate-900">“{source.quote}”</blockquote>
      </figure>
      <p className={`text-sm ${source.precision === "exact" ? "text-emerald-700" : "text-amber-800"}`}>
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
          <div className="rounded-md border border-slate-200 bg-slate-50 p-3 font-mono text-sm whitespace-pre-wrap text-slate-700">
            {source.text_before && <span>…{source.text_before}</span>}
            <mark className="rounded bg-yellow-200 px-0.5 text-slate-900">{source.quote}</mark>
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
      <p className="mb-1 text-xs text-slate-500">Page {page.page}</p>
      <div ref={ref} className="relative w-full border border-slate-200">
        <img src={page.image_url} alt={`Page ${page.page} of ${title}`} className="block w-full" onLoad={showHighlight} />
        {page.boxes.map((b, i) => (
          <div
            key={i}
            data-highlight
            aria-hidden="true"
            className="absolute rounded-sm bg-yellow-300/40 ring-2 ring-yellow-500"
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
