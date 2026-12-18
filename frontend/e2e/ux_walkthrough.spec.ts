import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

// Phase 11A live walkthrough against the REAL local app (API + Ollama running). One real-model
// question; everything else is UI behaviour. Demo credentials are read from the git-ignored local
// file and never printed. Screenshots go to test-results/p11a (git-ignored).
// Run: npx playwright test e2e/ux_walkthrough.spec.ts --project=desktop
const CREDS = readFileSync("../var/secrets/demo_credentials.local.txt", "utf8").split("\n")
  .filter((l) => l && !l.startsWith("#")).map((l) => l.trim().split("\t") as [string, string]);
const shot = (page: Page, name: string) => page.screenshot({ path: `test-results/p11a/${name}.png` });

async function signIn(page: Page, id: string, pw: string) {
  await page.goto("/");
  await page.getByLabel("Employee ID").fill(id);
  await page.getByLabel("Password").fill(pw);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("employee journey: reveal, ask, cite, new conversation, history, documents, stop, sign out", async ({ page }) => {
  const [id, pw] = CREDS[0];
  await page.goto("/");
  await page.getByLabel("Employee ID").fill(id);
  await page.getByLabel("Password").fill("not-the-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("Sign-in failed");
  await shot(page, "01-login-failure");

  await signIn(page, id, pw);
  const mark = page.getByTestId("brand-wordmark");
  await expect(mark).toBeVisible();
  await expect(page.locator("body > canvas")).toHaveCount(1, { timeout: 5000 }); // ring overlay running
  await page.waitForTimeout(700);
  await shot(page, "02-reveal-mid");
  await expect(page.locator("body > canvas")).toHaveCount(0, { timeout: 6000 });  // disposed after ~2.2 s
  await expect(mark.locator("[data-reveal-o]")).toHaveAttribute("data-reveal-o", "shown");
  await expect(page.getByText(/How can I help you today/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Control Center" })).toHaveCount(0); // employee: no ops nav
  await shot(page, "03-home");

  // One real-model question (P11A_SKIP_MODEL=1 reuses the conversation already in history).
  if (!process.env.P11A_SKIP_MODEL) {
  await page.getByRole("list", { name: "Example questions" }).getByRole("button", { name: "What is the domestic per diem for an L3 employee?" }).click();
  await expect(page.getByTestId("brand-wordmark")).toHaveCount(0); // welcome layout left
  await expect(page.getByRole("status")).toBeVisible();
  await shot(page, "04-processing");
  const chip = page.getByText(/Verified answer|Partly verified|Insufficient evidence|No answer|Unavailable|Low memory|Could not verify/).first();
  await expect(chip).toBeVisible({ timeout: 220_000 });
  await shot(page, "05-answer");
  const src = page.getByRole("button", { name: /^Open source 1:/ });
  if (await src.count()) {
    await src.first().click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText(/Exact highlight|Approximate highlight/);
    await page.waitForTimeout(600);
    await shot(page, "06-citation");
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
  }
  }

  // New conversation: welcome layout + reveal replays.
  await page.getByRole("button", { name: "New conversation" }).click();
  await expect(page.getByTestId("brand-wordmark")).toBeVisible();
  await expect(page.locator("body > canvas")).toHaveCount(1, { timeout: 5000 });
  await expect(page.locator("body > canvas")).toHaveCount(0, { timeout: 6000 });

  // History: opening an existing conversation never replays the reveal.
  await page.getByRole("navigation", { name: "Conversations" }).getByRole("button", { name: /per diem/i }).first().click();
  await expect(page.getByRole("article", { name: "Assistant answer" }).first()).toBeVisible();
  await expect(page.getByTestId("brand-wordmark")).toHaveCount(0);
  await expect(page.locator("body > canvas")).toHaveCount(0);

  // Stop: cancel immediately (before any model output); a "Stopped" note, no answer text.
  await page.getByLabel("Your question").fill("Summarise the leave policy for probationers.");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText("Stopped", { exact: true })).toBeVisible();
  await shot(page, "07-stopped");

  // Documents drawer.
  await page.getByRole("button", { name: "Documents" }).click();
  await expect(page.getByRole("dialog", { name: "Documents" })).toBeVisible();
  await shot(page, "08-documents");
  await page.getByRole("button", { name: "Close" }).click();

  // Sidebar collapse.
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await page.waitForTimeout(350);
  await shot(page, "09-collapsed");
  await page.getByRole("button", { name: "Expand sidebar" }).click();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByLabel("Employee ID")).toBeVisible();
});

test("ops role sees the Control Center; reduced motion and mobile show the static wordmark", async ({ page, browser }) => {
  // Find an account whose server-side roles include an ops role (display hint; server enforces).
  let admin: [string, string] | null = null;
  for (const [id, pw] of CREDS) {
    const r = await page.request.post("/api/auth/login", { data: { employee_id: id, password: pw }, headers: { "X-Shank-Client": "web" } });
    if (!r.ok()) continue;
    const roles: string[] = (await r.json()).roles;
    await page.request.post("/api/auth/logout", { headers: { "X-Shank-Client": "web" } });
    if (roles.some((x) => x.startsWith("system_admin:") || x.startsWith("security_auditor:"))) { admin = [id, pw]; break; }
  }
  test.skip(!admin, "no ops account in the demo set");
  await signIn(page, admin![0], admin![1]);
  await page.getByRole("button", { name: "Control Center" }).click();
  await expect(page.getByRole("dialog", { name: "Control Center" })).toContainText("Requests");
  await page.waitForTimeout(500);
  await shot(page, "10-control-center");

  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce", isMobile: true, hasTouch: true });
  const m = await ctx.newPage();
  await signIn(m, CREDS[0][0], CREDS[0][1]);
  await expect(m.getByTestId("brand-wordmark").locator("[data-reveal-o]")).toHaveAttribute("data-reveal-o", "shown");
  await expect(m.locator("body > canvas")).toHaveCount(0);
  await shot(m, "11-mobile-reduced-motion");
  await m.getByRole("button", { name: "Open navigation" }).click();
  await expect(m.getByRole("button", { name: "New conversation" })).toBeVisible();
  await shot(m, "12-mobile-nav");
  await ctx.close();
});

test("citation drawer on an existing verified answer from history (no model call)", async ({ page }) => {
  const acct = CREDS[Number(process.env.P11A_ACCOUNT ?? 0)];
  await signIn(page, acct[0], acct[1]);
  const items = page.getByRole("navigation", { name: "Conversations" }).locator("li > button:first-child");
  await items.first().waitFor({ timeout: 10_000 }).catch(() => undefined);
  const n = Math.min(await items.count(), 25);

  let found = false;
  for (let i = 0; i < n && !found; i++) {
    await items.nth(i).click();
    await page.waitForTimeout(400);
    found = (await page.getByRole("list", { name: /^(Sources|Data sources)$/ }).getByRole("button").count()) > 0;
  }
  test.skip(!found, "no cited answer in this account's history");
  await expect(page.getByTestId("brand-wordmark")).toHaveCount(0); // history never replays the reveal
  await shot(page, "05b-history-answer");
  await page.getByRole("list", { name: /^(Sources|Data sources)$/ }).getByRole("button").first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(/Exact highlight|Approximate highlight|not available to you/);
  await page.waitForTimeout(800);
  await shot(page, "06-citation");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});
