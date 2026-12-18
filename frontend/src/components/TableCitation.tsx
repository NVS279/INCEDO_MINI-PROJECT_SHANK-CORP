import type { TableView } from "../api";

/** One table component for BOTH spreadsheet citations (cited cells + headers highlighted,
 * sheet/row/version provenance) and SQL citations (result rows + snapshot/query/scope
 * provenance). Presentation only: each kind is authorized by its own API endpoint. */
export function TableCitation({ table }: { table: TableView }) {
  const width = Math.max(table.header.length, ...table.rows.map((r) => r.cells.length));
  return (
    <div className="space-y-3" data-testid={`table-citation-${table.kind}`}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-1.5 rounded-xl border border-line bg-raised/50 p-4 text-sm" aria-label="Provenance">
        {table.provenance.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-fg-subtle">{k}</dt>
            <dd className={`break-words text-fg ${k === "Query" ? "font-mono text-xs" : ""}`}>{v}</dd>
          </div>
        ))}
      </dl>
      {table.stale && (
        <p role="status" className="rounded-xl border border-warn/30 bg-warn/[0.06] p-3 text-sm text-warn">
          The data changed since this answer was given; the table shows the current result.
        </p>
      )}
      <p className={`text-sm ${table.precision === "exact" ? "text-ok" : "text-warn"}`}>
        <span className="font-semibold">{table.precision === "exact" ? "Exact highlight." : "Approximate highlight."}</span>{" "}
        {table.precision_note}
      </p>
      <div className="overflow-x-auto rounded-xl border border-line">
        <table className="min-w-full border-collapse text-sm">
          <caption className="sr-only">{table.kind === "sql" ? "Query result" : `Sheet ${table.sheet || "data"}`}</caption>
          <thead className="bg-raised">
            <tr>
              <th scope="col" className="px-3 py-2 text-left text-xs font-medium text-fg-subtle">{table.kind === "sql" ? "#" : "Row"}</th>
              {Array.from({ length: width }, (_, j) => (
                <th key={j} scope="col" className="px-3 py-2 text-left font-medium whitespace-nowrap text-fg-muted">{table.header[j] ?? ""}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((r, i) => (
              <tr key={i} className={r.highlight ? "bg-accent/[0.07]" : ""} aria-current={r.highlight ? "true" : undefined}>
                <th scope="row" className="px-3 py-2 text-left font-mono text-xs font-normal text-fg-subtle">{r.number ?? i + 1}</th>
                {Array.from({ length: width }, (_, j) => {
                  const c = r.cells[j];
                  return (
                    <td key={j} className="border-t border-line px-3 py-2 align-top">
                      {c?.highlight
                        ? <mark className="rounded bg-accent/25 px-1 text-fg ring-1 ring-accent/50" data-cited="true">{c.value}</mark>
                        : <span className="text-fg-muted">{c?.value ?? ""}</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.truncated && <p className="text-xs text-fg-subtle">Only the first rows are shown.</p>}
    </div>
  );
}
