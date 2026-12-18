import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Message } from "./api";
import { AnswerText } from "./components/AnswerText";
import { BrandReveal } from "./components/BrandReveal";
import { Composer } from "./components/Composer";
import { MessageView } from "./components/MessageView";

afterEach(() => vi.restoreAllMocks());

describe("Phase 11A brand reveal", () => {
  it("falls back to the complete static wordmark without WebGL (jsdom)", () => {
    render(<BrandReveal playKey={0} />);
    const mark = screen.getByRole("img", { name: "SHANK CORP" });
    expect(mark.textContent).toBe("SHANK CORP");
    expect(mark.querySelector("[data-reveal-o]")?.getAttribute("data-reveal-o")).toBe("shown");
    expect(document.querySelector("canvas")).toBeNull(); // no overlay left behind
  });
});

describe("Phase 11A composer", () => {
  function Harness({ onSubmit }: { onSubmit: (v: string) => void }) {
    const [v, setV] = useState("");
    return <Composer value={v} onChange={setV} onSubmit={() => onSubmit(v)} onStop={() => {}} busy={false} />;
  }
  it("Enter sends, Shift+Enter adds a newline, empty input cannot be sent", async () => {
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} />);
    expect(screen.getByRole("button", { name: "Ask" })).toBeDisabled();
    const box = screen.getByLabelText("Your question");
    await userEvent.type(box, "line one{Shift>}{Enter}{/Shift}line two");
    expect(box).toHaveValue("line one\nline two");
    await userEvent.type(box, "{Enter}");
    expect(onSubmit).toHaveBeenCalledWith("line one\nline two");
  });
  it("shows Stop (not Ask) while an answer is being prepared, and no fake media buttons", async () => {
    const onStop = vi.fn();
    render(<Composer value="q" onChange={() => {}} onSubmit={() => {}} onStop={onStop} busy />);
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onStop).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /microphone|image|attach/i })).toBeNull();
  });
});

describe("Phase 11A outcome states", () => {
  const base: Message = { message_id: "m", role: "assistant", text: "I can't share that.", status: "refused",
    created_at: "", citations: [], label: "", why: { intent: "x", as_of: "", rewritten_question: "", retrieved_count: 0,
      sources_cited: 0, claims_verified: 0, claims_removed: 0, reason: "sensitive_topic_denied", model: "", prompt: "", total_ms: 1 } };
  it("labels permission refusals without revealing the restricted content", () => {
    render(<MessageView message={base} onCite={() => {}} />);
    expect(screen.getByText("Not permitted")).toBeInTheDocument();
  });
  it("labels low-memory and quota unavailability distinctly", () => {
    const { rerender } = render(<MessageView message={{ ...base, status: "unavailable", why: { ...base.why!, reason: "resource_unavailable" } }} onCite={() => {}} />);
    expect(screen.getByText("Low memory")).toBeInTheDocument();
    rerender(<MessageView message={{ ...base, status: "unavailable", why: { ...base.why!, reason: "hosted_quota_exhausted" } }} onCite={() => {}} />);
    expect(screen.getByText("Provider quota reached")).toBeInTheDocument();
  });
});

describe("Phase 11A answer layout", () => {
  it("renders lists and pipe tables as elements while keeping text-only content", () => {
    const { container } = render(<AnswerText text={"Limits:\n- Hotel <b>x</b>\n- Meals\n| Grade | INR |\n|---|---|\n| L3 | 4,000 |"} citations={[]} onCite={() => {}} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByRole("columnheader", { name: "Grade" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "4,000" })).toBeInTheDocument();
    expect(container.querySelector("b")).toBeNull();
  });
});
