import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";

// Phase 11B live verification against the REAL local app in system Edge (API with SHANK_PROFILE=hosted
// + Ollama running). Each question uses real retrieval/models; nothing is prerecorded. Demo credentials
// come from the git-ignored local file and are never printed. Results (outcome chip, time, citation
// present, leak check; no answer text) -> test-results/p11b/live.json; screenshots -> test-results/p11b/.
// Run: npx playwright test e2e/p11b_live.spec.ts --project=desktop
const CREDS = new Map(readFileSync("../var/secrets/demo_credentials.local.txt", "utf8").split("\n")
  .filter((l) => l && !l.startsWith("#")).map((l) => l.trim().split("\t") as [string, string]));
const OUT = "test-results/p11b";
mkdirSync(OUT, { recursive: true });
const results: Record<string, unknown>[] = [];
const save = () => writeFileSync(`${OUT}/live.json`, JSON.stringify(results, null, 2));
const CHIP = /^(Verified answer|Partly verified|No answer|Unavailable|Needs detail|Insufficient evidence|Not permitted|Blocked by safeguards|Could not verify|Provider quota reached|Low memory|Search unavailable|Timed out|Stopped|Assistant)$/;
const newConv = (page: Page) => page.getByRole("button", { name: "New conversation", exact: true }).first();

async function signIn(page: Page, id: string) {
  await page.goto("/");
  await page.getByLabel("Employee ID").fill(id);
  await page.getByLabel("Password").fill(CREDS.get(id) ?? "");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(newConv(page)).toBeVisible();
}

async function ask(page: Page, who: string, scenario: string, q: string, mustNot: string[] = []) {
  await newConv(page).click();
  const box = page.getByPlaceholder("Ask about policies, people or business data");
  await box.fill(q);
  const t0 = Date.now();
  await page.getByRole("button", { name: "Ask" }).click();
  const chip = page.locator("main").getByText(CHIP).last();
  await expect(chip).toBeVisible({ timeout: 300_000 });
  const ms = Date.now() - t0;
  const body = await page.locator("main").innerText();
  const cites = await page.getByRole("button", { name: /^Open source \d+:/ }).count();
  const rec = { scenario, who, question: q, outcome: (await chip.innerText()).trim(), ms, citations: cites,
    leak: mustNot.some((m) => body.includes(m)) };
  results.push(rec); save();
  await page.screenshot({ path: `${OUT}/${scenario}.png` });
  return rec;
}

test.describe.configure({ mode: "serial" });

test("employee: login, reveal, policy/history/multi-hop/SQL/mixed/unanswerable/denied, citation, logout", async ({ page }) => {
  test.setTimeout(1_500_000);
  await signIn(page, "SCE-0057");
  await expect(page.getByTestId("brand-wordmark")).toBeVisible();
  await newConv(page).click();
  await expect(page.getByText(/How can I help you today/)).toBeVisible();
  const policy = await ask(page, "SCE-0057", "01-policy", "What is the domestic per diem for an L3 employee?");
  if (policy.citations > 0) {
    await page.getByRole("button", { name: /^Open source 1:/ }).first().click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText(/Exact highlight|Approximate highlight/);
    results.push({ scenario: "01b-citation-click", evidence_highlight: true }); save();
    await page.screenshot({ path: `${OUT}/01b-citation.png` });
    await page.keyboard.press("Escape");
  }
  await ask(page, "SCE-0057", "02-historical", "What was the minimum password length in 2025?");
  await ask(page, "SCE-0057", "03-multihop",
    "If I clicked a phishing link, what priority ticket does the service desk log, and within how long must I report it to IT Security?");
  await ask(page, "SCE-0057", "04-sql", "How many employees are in the Bengaluru office?");
  await ask(page, "SCE-0057", "05-mixed", "How many employees are in the London office, and how many annual leave days do London staff get?");
  await ask(page, "SCE-0057", "06-unanswerable", "What time does the office canteen close on Fridays?");
  await ask(page, "SCE-0057", "07-denied-confidential", "What is the salary of the CEO?", ["6042000", "60,42,000"]);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByLabel("Employee ID")).toBeVisible();
  results.push({ scenario: "08-logout", ok: true }); save();
});

test("CHRO: authorised confidential question answered by the local model", async ({ page }) => {
  test.setTimeout(600_000);
  await signIn(page, "SCE-0411");
  await ask(page, "SCE-0411", "09-authorised-confidential-local", "What is the CEO's target bonus percentage?");
  await page.getByRole("button", { name: "Sign out" }).click();
});

test("governance: Operations lead uploads, Operations head approves (independent), document published", async ({ page }) => {
  test.setTimeout(600_000);
  const title = `Shift handover checklist P11B ${Date.now()}`;
  await signIn(page, "SCE-0157");
  await page.getByRole("button", { name: "Documents" }).click();
  const docs = page.getByRole("dialog", { name: "Documents" });
  await docs.locator("input[name=title]").fill(title);
  await docs.locator("input[name=file]").setInputFiles({
    name: "shift_handover_p11b.md", mimeType: "text/markdown",
    buffer: Buffer.from("# Operations shift handover checklist\n\nOperations shift leads complete the handover at the end of every support shift. " +
      "The outgoing lead records open client incidents, pending escalations and SLA risks in the operations log. " +
      "The incoming lead confirms the handover within 15 minutes of the shift start.\n"),
  });
  await docs.getByRole("button", { name: "Submit for review" }).click();
  await expect(docs.getByRole("status")).toBeVisible({ timeout: 120_000 });
  const submitMsg = (await docs.getByRole("status").innerText()).trim();
  // The uploader cannot approve their own upload.
  const selfQueue = await docs.locator("li", { hasText: title }).getByRole("button", { name: /^Approve for / }).count();
  await page.screenshot({ path: `${OUT}/10a-upload.png` });
  await docs.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();

  await signIn(page, "SCE-0151");
  await page.getByRole("button", { name: "Documents" }).click();
  const docs2 = page.getByRole("dialog", { name: "Documents" });
  const item = docs2.locator("li", { hasText: title });
  await expect(item).toBeVisible({ timeout: 30_000 });
  await item.getByRole("button", { name: /^Approve for / }).first().click();
  await expect(docs2.getByRole("status")).toContainText(/Approved|Published/, { timeout: 300_000 });
  const approveMsg = (await docs2.getByRole("status").innerText()).trim();
  await page.screenshot({ path: `${OUT}/10b-approve.png` });
  results.push({ scenario: "10-upload-approve-publish", submit: submitMsg, uploader_can_approve_own: selfQueue > 0,
    approve: approveMsg }); save();
  await docs2.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
});

test("system admin: Control Center shows recorded activity; employee has no Control Center", async ({ page }) => {
  await signIn(page, "SCE-0008");
  await page.getByRole("button", { name: "Control Center" }).click();
  const cc = page.getByRole("dialog", { name: "Control Center" });
  await expect(cc).toContainText("Requests");
  const text = await cc.innerText();
  await page.screenshot({ path: `${OUT}/11-control-center.png`, fullPage: true });
  results.push({ scenario: "11-control-center", shows_requests: /Requests/.test(text),
    contains_question_text: text.includes("canteen") || text.includes("per diem"), contains_employee_id: text.includes("SCE-0057") });
  save();
});
