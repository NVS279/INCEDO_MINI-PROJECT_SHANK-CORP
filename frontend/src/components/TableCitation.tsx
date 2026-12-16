import type { TableView } from "../api";

/** One table component for BOTH spreadsheet citations (cited cells + headers highlighted,
 * sheet/row/version provenance) and SQL citations (result rows + snapshot/query/scope
 * provenance). Presentation only: each kind is authorized by its own API endpoint. */
export function TableCitation({ table }: { table: TableView }) {
  const width = Math.max(table.header.length, ...table.rows.map((r) => r.cells.length));
  return (
    <div className="space-y-3" data-testid={`table-citation-${table.kind}`}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm" aria-label="Provenance">
        {table.provenance.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="font-medium text-slate-500">{k}</dt>
            <dd className={`break-words text-slate-800 ${k === "Query" ? "font-mono text-xs" : ""}`}>{v}</dd>
          </div>
        ))}
      </dl>
      {table.stale && (
        <p role="status" className="rounded-md bg-amber-50 p-2 text-sm text-amber-900">
          The data changed since this answer was given; the table shows the current result.
        </p>
      )}
      <p className={`text-sm ${table.precision === "exact" ? "text-emerald-700" : "text-amber-800"}`}>
        <span className="font-semibold">{table.precision === "exact" ? "Exact highlight." : "Approximate highlight."}</span>{" "}
        {table.precision_note}
      </p>
      <div className="overflow-x-auto rounded-md border border-slate-200">
        <table className="min-w-full border-collapse text-sm">
          <caption className="sr-only">{table.kind === "sql" ? "Query result" : `Sheet ${table.sheet || "data"}`}</caption>
          <thead className="bg-slate-100">
            <tr>
              <th scope="col" className="px-2 py-1 text-left text-xs text-slate-500">{table.kind === "sql" ? "#" : "Row"}</th>
              {Array.from({ length: width }, (_, j) => (
                <th key={j} scope="col" className="px-2 py-1 text-left font-semibold text-slate-700">{table.header[j] ?? ""}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((r, i) => (
              <tr key={i} className={r.highlight ? "bg-yellow-50" : ""} aria-current={r.highlight ? "true" : undefined}>
                <th scope="row" className="px-2 py-1 text-left text-xs font-normal text-slate-500">{r.number ?? i + 1}</th>
                {Array.from({ length: width }, (_, j) => {
                  const c = r.cells[j];
                  return (
                    <td key={j} className="border-t border-slate-100 px-2 py-1 align-top">
                      {c?.highlight
                        ? <mark className="rounded bg-yellow-200 px-0.5 text-slate-900" data-cited="true">{c.value}</mark>
                        : <span className="text-slate-700">{c?.value ?? ""}</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.truncated && <p className="text-xs text-slate-500">Only the first rows are shown.</p>}
    </div>
  );
}
