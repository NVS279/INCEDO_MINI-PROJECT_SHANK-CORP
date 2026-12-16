import type { Citation } from "../api";

/** Render answer text with "[n]" markers as citation buttons. Plain text only: no Markdown, no
 * HTML and no links are interpreted, so model-produced links/images can never render. */
export function AnswerText({ text, citations, onCite, dataCitations = [], onDataCite }: {
  text: string; citations: Citation[]; onCite: (n: number) => void;
  dataCitations?: number[]; onDataCite?: (n: number) => void;
}) {
  const byNumber = new Map(citations.map((c) => [c.number, c]));
  const parts = text.split(/(\[D?\d+\])/g);
  return (
    <p className="whitespace-pre-wrap leading-relaxed">
      {parts.map((part, i) => {
        const d = /^\[D(\d+)\]$/.exec(part);
        if (d && onDataCite && dataCitations.includes(Number(d[1]))) {
          return (
            <button key={i} type="button" onClick={() => onDataCite(Number(d[1]))}
              className="mx-0.5 inline-flex min-w-6 items-center justify-center rounded-md border border-violet-300 bg-violet-50 px-1.5 text-xs font-semibold text-violet-800 align-text-top hover:bg-violet-100"
              aria-label={`Open data source D${d[1]}`} title="Structured data result">
              D{d[1]}
            </button>
          );
        }
        const m = /^\[(\d+)\]$/.exec(part);
        const cite = m ? byNumber.get(Number(m[1])) : undefined;
        if (!cite) return <span key={i}>{part}</span>;
        return (
          <button
            key={i}
            type="button"
            onClick={() => onCite(cite.number)}
            className="mx-0.5 inline-flex min-w-6 items-center justify-center rounded-md border border-blue-300 bg-blue-50 px-1.5 text-xs font-semibold text-blue-800 align-text-top hover:bg-blue-100"
            aria-label={`Open source ${cite.number}: ${cite.title}`}
            title={cite.title}
          >
            {cite.number}
          </button>
        );
      })}
    </p>
  );
}
