import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { Governance } from "./components/Governance";

afterEach(() => vi.restoreAllMocks());

const json = (status: number, body: unknown) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));

describe("Phase 6 sign-in", () => {
  it("shows the password form (not the persona picker) in session mode and reports generic failures", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      calls.push({ url, init });
      if (url.endsWith("/api/auth/mode")) return json(200, { mode: "session" });
      if (url.endsWith("/api/me")) return json(401, { detail: "Sign in required" });
      if (url.endsWith("/api/auth/login")) return json(401, { detail: "Sign-in failed. Check your employee ID and password." });
      return json(404, {});
    });
    render(<App />);
    await userEvent.type(await screen.findByLabelText("Employee ID"), "SCE-0057");
    await userEvent.type(screen.getByLabelText("Password"), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Sign-in failed");
    expect(screen.queryByText(/Development persona/)).toBeNull();
    const login = calls.find((c) => c.url.endsWith("/api/auth/login"));
    expect(login?.init?.headers).toMatchObject({ "X-Shank-Client": "web" });
    expect(JSON.parse(String(login?.init?.body))).toEqual({ employee_id: "SCE-0057", password: "wrong-password" });
    await waitFor(() => expect(screen.getByLabelText("Password")).toHaveValue("")); // cleared after attempt
  });

  it("cross-department review items never render document text", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/review/queue"))
        return json(200, [{ doc_id: "UPL-1", title: "Quarterly Notes", owner: "operations", kind: "cross_department",
          scopes: ["finance"], uploader_department: "operations" }]);
      return json(200, []);
    });
    render(<Governance department="finance" onClose={() => {}} />);
    expect(await screen.findByText(/Its text is not shown to you/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /release/ })).toBeInTheDocument();
    expect(document.querySelector("pre")).toBeNull();
  });
});
