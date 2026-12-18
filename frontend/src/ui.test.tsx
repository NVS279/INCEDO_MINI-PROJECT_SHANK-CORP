import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { parseSse, type Message, type Source } from "./api";
import { AnswerText } from "./components/AnswerText";
import { MessageView, Progress } from "./components/MessageView";
import { SourceViewer } from "./components/SourceViewer";

const cite = {
  number: 1, source_type: "document" as const, doc_id: "DOC-085", title: "Travel Policy", owner: "finance",
  version: "v3", effective: "2026-04-01 to present", section: "Per diem", quote: "INR 4,000",
};
const answer: Message = {
  message_id: "m1", role: "assistant", text: "L3 per diem is INR 4,000. [1]", status: "answered",
  created_at: "", citations: [cite], label: "Provisional",
  why: { intent: "policy_lookup", as_of: "today", rewritten_question: "", retrieved_count: 5, sources_cited: 1,
    claims_verified: 1, claims_removed: 0, reason: "", model: "qwen", prompt: "answer_v2", total_ms: 1234 },
};

afterEach(() => vi.restoreAllMocks());

describe("answer rendering", () => {
  it("turns [n] markers into accessible citation buttons", async () => {
    const onCite = vi.fn();
    render(<AnswerText text={answer.text} citations={[cite]} onCite={onCite} />);
    await userEvent.click(screen.getByRole("button", { name: "Open source 1: Travel Policy" }));
    expect(onCite).toHaveBeenCalledWith(1);
  });

  it("never renders HTML or links from answer text", () => {
    const { container } = render(
      <AnswerText text={'<img src=x onerror=alert(1)> [link](https://evil.example) [7]'} citations={[cite]} onCite={() => {}} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("a")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull(); // [7] is not a known citation
  });

  it("shows refusal state without citations, and the why panel on demand", async () => {
    render(<MessageView message={{ ...answer, status: "refused", citations: [], text: "I can't answer that." }} onCite={() => {}} />);
    expect(screen.getByText("No answer")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Sources" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Why this answer?" }));
    expect(screen.getByText("policy_lookup")).toBeInTheDocument();
  });
});

describe("progress", () => {
  it("lists the authorized source titles being read, never answer text", () => {
    render(<Progress stage="generating" sources={["Travel Policy", "Expense Policy"]} />);
    expect(screen.getByText(/Reading documents you can access: Travel Policy · Expense Policy/)).toBeInTheDocument();
  });
});

describe("SSE parsing", () => {
  it("parses progress and answer events", () => {
    const ev = parseSse('event: progress\ndata: {"stage":"retrieving"}\n\nevent: answer\ndata: {"message":{"text":"x"}}\n\n');
    expect(ev.map((e) => e.event)).toEqual(["progress", "answer"]);
  });
});

function mockFetch(status: number, body: unknown) {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

describe("source viewer", () => {
  const base: Source = {
    number: 1, doc_id: "DOC-085", title: "Travel Policy", owner: "finance", version: "v3", effective: "2026",
    classification: "internal", source_format: "pdf", quote: "INR 4,000", viewer: "pdf_page", precision: "exact",
    precision_note: "Highlighted words are the verified quote.", location: "Page 2", section: "",
    pages: [{ page: 2, width: 600, height: 800, boxes: [[60, 80, 300, 100]], image_url: "/api/documents/DOC-085/pages/2.png" }],
    text_before: "", text_after: "",
  };

  it("overlays exact highlight boxes on the page image", async () => {
    mockFetch(200, base);
    const { container } = render(<SourceViewer messageId="m1" number={1} onClose={() => {}} />);
    await screen.findByText("Exact highlight.");
    expect(screen.getByRole("img", { name: "Page 2 of Travel Policy" })).toHaveAttribute("src", base.pages[0].image_url);
    const box = container.querySelector<HTMLElement>("[data-highlight]")!;
    expect(box.style.left).toBe("10%");
    expect(box.style.width).toBe("40%");
  });

  it("labels approximate highlights and marks text spans", async () => {
    mockFetch(200, { ...base, viewer: "text", precision: "approximate", pages: [], text_before: "before ", text_after: " after" });
    render(<SourceViewer messageId="m1" number={1} onClose={() => {}} />);
    await screen.findByText("Approximate highlight.");
    expect(screen.getByText("INR 4,000", { selector: "mark" })).toBeInTheDocument();
  });

  it("shows a generic message for unavailable sources and closes on Escape", async () => {
    mockFetch(404, { detail: "Not found" });
    const onClose = vi.fn();
    render(<SourceViewer messageId="m1" number={1} onClose={onClose} />);
    await screen.findByText("This source is not available to you.");
    expect(screen.getByRole("dialog")).toHaveAttribute("aria-modal", "true");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
});
