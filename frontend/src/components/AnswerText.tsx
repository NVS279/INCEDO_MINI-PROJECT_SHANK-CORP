import type { Citation } from "../api";

/** Render answer text with "[n]" / "[Dn]" markers as citation buttons.
 *
 * Security: plain text only. No Markdown/HTML parser and no links: a small line-based layout pass
 * turns "# heading", "- item", "1. item" and "| a | b |" lines into React elements whose content is
 * still text nodes, so model-produced HTML, links or images can never render. */
export function AnswerText({ text, citations, onCite, dataCitations = [], onDataCite }: {
  text: string; citations: Citation[]; onCite: (n: number) => void;
  dataCitations?: number[]; onDataCite?: (n: number) => void;
}) {
  const byNumber = new Map(citations.map((c) => [c.number, c]));
  const inline = (s: string, key: string) => s.split(/(\[D?\d+\])/g).map((part, i) => {
    const d = /^\[D(\d+)\]$/.exec(part);
    if (d && onDataCite && dataCitations.includes(Number(d[1]))) {
      return (
        <button key={`${key}-${i}`} type="button" onClick={() => onDataCite(Number(d[1]))}
          className="mx-0.5 inline-flex h-[18px] min-w-[22px] -translate-y-px items-center justify-center rounded-md border border-data/40 bg-data/10 px-1 align-middle font-mono text-[10.5px] font-semibold text-data transition-colors hover:bg-data/20"
          aria-label={`Open data source D${d[1]}`} title="Structured data result">
          D{d[1]}
        </button>
      );
    }
    const m = /^\[(\d+)\]$/.exec(part);
    const cite = m ? byNumber.get(Number(m[1])) : undefined;
    if (!cite) return <span key={`${key}-${i}`}>{part}</span>;
    return (
      <button key={`${key}-${i}`} type="button" onClick={() => onCite(cite.number)}
        className="mx-0.5 inline-flex h-[18px] min-w-[18px] -translate-y-px items-center justify-center rounded-md border border-accent/35 bg-accent/10 px-1 align-middle font-mono text-[10.5px] font-semibold text-accent-strong transition-colors hover:bg-accent/20"
        aria-label={`Open source ${cite.number}: ${cite.title}`} title={cite.title}>
        {cite.number}
      </button>
    );
  });

  const lines = text.split("\n");
  const blocks: React.ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const k = `b${i}`;
    if (/^\s*\|.*\|\s*$/.test(line)) { // pipe table
      const rows: string[][] = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
        const cells = lines[i].trim().slice(1, -1).split("|").map((c) => c.trim());
        if (!cells.every((c) => /^:?-{2,}:?$/.test(c))) rows.push(cells);
        i++;
      }
      const [head, ...body] = rows;
      blocks.push(
        <div key={k} className="my-3 overflow-x-auto rounded-xl border border-line">
          <table className="min-w-full text-sm">
            <thead className="bg-raised"><tr>{head.map((c, j) => <th key={j} scope="col" className="px-3 py-2 text-left font-medium text-fg-muted">{inline(c, `${k}h${j}`)}</th>)}</tr></thead>
            <tbody>{body.map((r, ri) => <tr key={ri} className="border-t border-line">{r.map((c, j) => <td key={j} className="px-3 py-2 align-top">{inline(c, `${k}r${ri}c${j}`)}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }
    if (/^\s*([-*•]|\d+[.)])\s+/.test(line)) { // list
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items: string[] = [];
      while (i < lines.length && /^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*([-*•]|\d+[.)])\s+/, "")); i++; }
      const List = ordered ? "ol" : "ul";
      blocks.push(
        <List key={k} className={`my-2 space-y-1.5 pl-5 ${ordered ? "list-decimal" : "list-disc"} marker:text-fg-subtle`}>
          {items.map((it, j) => <li key={j} className="pl-1">{inline(it, `${k}i${j}`)}</li>)}
        </List>,
      );
      continue;
    }
    const h = /^\s*#{1,4}\s+(.*)$/.exec(line);
    if (h) blocks.push(<p key={k} role="heading" aria-level={3} className="mt-4 mb-1 text-[15px] font-semibold text-fg first:mt-0">{inline(h[1], k)}</p>);
    else if (line.trim() === "") blocks.push(<div key={k} className="h-2" aria-hidden="true" />);
    else blocks.push(<p key={k} className="whitespace-pre-wrap">{inline(line, k)}</p>);
    i++;
  }
  return <div className="space-y-1 break-words leading-[1.7] text-fg/95">{blocks}</div>;
}
