import { defineConfig, devices } from "@playwright/test";

// Live end-to-end tests against the REAL local app (API + Ollama must be running:
// `python scripts/tasks.py run`). Uses the system Microsoft Edge, so no browser download.
export default defineConfig({
  testDir: "./e2e",
  timeout: 240_000,
  workers: 1, // one local LLM answer at a time
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:8000", channel: "msedge", trace: "off" },
  projects: [
    { name: "desktop", use: { viewport: { width: 1280, height: 800 } } },
    { name: "mobile", use: { ...devices["Pixel 7"], channel: "msedge" } },
  ],
});
