import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Message, Source, TableView } from "./api";
import { AnswerText } from "./components/AnswerText";
import { MessageView } from "./components/MessageView";
import { SourceViewer } from "./components/SourceViewer";
import { TableCitation } from "./components/TableCitation";

afterEach(() => vi.restoreAllMocks());

function mockFetch(status: number, body: unknown) {
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

const sheet: TableView = {
  kind: "spreadsheet", title: "Project Status", sheet: "Projects", header: ["Project ID", "Status"],
  rows: [
    { number: 2, cells: [{ value: "PRJ-001", highlight: false }, { value: "Green", highlight: false }], highlight: false },
    { number: 3, cells: [{ value: "PRJ-002", highlight: true }, { value: "Red", highlight: true }], highlight: true },
  ],
  provenance: [["Sheet", "Projects"], ["Cited", "row 3"], ["Cells", "A3, B3"], ["Source version", "sha256 abc"]],
  precision: "exact", precision_note: "Highlighted cells are the verified quote.", truncated: false, stale: false,
};
const sql: TableView = {
  kind: "sql", title: "Structured data result (expense_claims)", sheet: "", header: ["value"],
  rows: [{ number: 1, cells: [{ value: "112", highlight: true }], highlight: true }],
  provenance: [["Snapshot", "BIZ-1"], ["Query", "SELECT COUNT(*) AS value FROM expense_claims WHERE status = ?"],
    ["Access basis", "expense_claims: named data grant"]],
  precision: "exact", precision_note: "Re-computed under your current access.", truncated: false, stale: true,
};

describe("table citation", () => {
  it("highlights only cited cells and shows sheet/row provenance", () => {
    render(<TableCitation table={sheet} />);
    const marks = screen.getAllByText((_, el) => el?.getAttribute("data-cited") === "true");
    expect(marks.map((m) => m.textContent)).toEqual(["PRJ-002", "Red"]);
    expect(screen.getByText("row 3")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Project ID" })).toBeInTheDocument();
    expect(screen.getByText("Green").tagName).toBe("SPAN"); // context row not highlighted
  });

  it("renders SQL provenance and a stale-data notice", () => {
    render(<TableCitation table={sql} />);
    expect(screen.getByTestId("table-citation-sql")).toBeInTheDocument();
    expect(screen.getByText(/WHERE status = \?/)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("data changed");
  });

  it("D markers open data sources; unknown D markers stay text", async () => {
    const onData = vi.fn();
    render(<AnswerText text="Total is 112 [D1] and [D9]" citations={[]} onCite={() => {}} dataCitations={[1]} onDataCite={onData} />);
    await userEvent.click(screen.getByRole("button", { name: "Open data source D1" }));
    expect(onData).toHaveBeenCalledWith(1);
    expect(screen.queryByRole("button", { name: /D9/ })).toBeNull();
  });

  it("message lists structured-data sources", async () => {
    const onCite = vi.fn();
    const m: Message = {
      message_id: "m2", role: "assistant", text: "There are 112 expense claims. [D1]", status: "answered",
      created_at: "", citations: [], label: "", why: null,
      sql_citations: [{ number: 1, source_type: "sql", snapshot_id: "BIZ-1", datasets: ["expense_claims"], filters: ["status = Rejected"], row_count: 1 }],
    };
    render(<MessageView message={m} onCite={onCite} />);
    const list = screen.getByRole("list", { name: "Data sources" });
    await userEvent.click(within(list).getByRole("button"));
    expect(onCite).toHaveBeenCalledWith("m2", 1, "sql");
  });

  it("viewer loads SQL citations from the re-executing endpoint and handles denial", async () => {
    const f = mockFetch(200, sql);
    render(<SourceViewer messageId="m2" number={1} kind="sql" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByText("Data source D1")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByTestId("table-citation-sql")).toBeInTheDocument());
    expect(String(f.mock.calls[0][0])).toBe("/api/messages/m2/sql-citations/1");
  });

  it("viewer shows not-available for a denied SQL citation", async () => {
    mockFetch(404, { detail: "Not found" });
    render(<SourceViewer messageId="m2" number={1} kind="sql" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("not available to you"));
  });

  it("spreadsheet sources render through the shared table component", async () => {
    const src: Source = {
      number: 1, doc_id: "DOC-050", title: "Project Status", owner: "operations", version: "", effective: "",
      classification: "internal", source_format: "xlsx", quote: "Project ID: PRJ-002 | Status: Red", viewer: "table",
      precision: "exact", precision_note: "", location: "Sheet Projects, row 3", section: "", pages: [],
      text_before: "", text_after: "", table: sheet,
    };
    mockFetch(200, src);
    render(<SourceViewer messageId="m1" number={1} onClose={() => {}} />);
    await waitFor(() => expect(screen.getByTestId("table-citation-spreadsheet")).toBeInTheDocument());
  });
});
