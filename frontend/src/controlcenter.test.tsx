import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ControlCenter } from "./components/ControlCenter";

afterEach(() => vi.restoreAllMocks());

const json = (status: number, body: unknown) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));

const EMPTY = {
  window_hours: 24, total: 0, mode: "offline", outcomes: {}, latency_ms: { n: 0, p50: 0, p95: 0, mean: 0 },
  latency_by_execution: { local: { n: 0, p50: 0, p95: 0 }, hosted: { n: 0, p50: 0, p95: 0 }, no_llm: { n: 0, p50: 0, p95: 0 } },
  stages: {}, execution: {}, providers: {}, intents: {}, fallback_reasons: {}, flags: {}, tokens_by_provider: {},
  quota_today_utc: [], providers_status: [], recent: [],
};

describe("Phase 9 Control Center", () => {
  it("renders an honest empty state (no invented numbers)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() => json(200, EMPTY));
    render(<ControlCenter onClose={() => undefined} />);
    expect(await screen.findByText("Requests")).toBeTruthy();
    expect(screen.getAllByText("–").length).toBeGreaterThanOrEqual(2); // p50/p95 with no samples
    expect(screen.getAllByText("None recorded.").length).toBeGreaterThan(0);
    expect(screen.getByText(/offline mode/)).toBeTruthy();
  });

  it("shows the server's refusal instead of data when access is denied", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() => json(403, { detail: "Request not permitted." }));
    render(<ControlCenter onClose={() => undefined} />);
    expect((await screen.findByRole("alert")).textContent).toMatch(/not permitted/i);
    expect(screen.queryByText("Requests")).toBeNull();
  });
});
