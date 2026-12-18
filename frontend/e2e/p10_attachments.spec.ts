import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";

// Phase 10 live verification against the REAL local app in system Edge (offline profile, Ollama
// running, attachments enabled). Real parsing/OCR/retrieval/local model; nothing prerecorded. Demo
// credentials come from the git-ignored local file and are never printed. Results (outcome chip,
// time, citations, leak checks; no answer text) -> test-results/p10/live.json; screenshots alongside.
// Run: P10_RECEIPT=<png path> npx playwright test e2e/p10_attachments.spec.ts --project=desktop
const CREDS = new Map(readFileSync("../var/secrets/demo_credentials.local.txt", "utf8").split("\n")
  .filter((l) => l && !l.startsWith("#")).map((l) => l.trim().split("\t") as [string, string]));
const OUT = "test-results/p10";
mkdirSync(OUT, { recursive: true });
const results: Record<string, unknown>[] = [];
const save = () => writeFileSync(`${OUT}/live.json`, JSON.stringify(results, null, 2));
const CHIP = /^(Verified answer|Partly verified|No answer|Unavailable|Needs detail|Insufficient evidence|Not permitted|Blocked by safeguards|Could not verify|Provider quota reached|Low memory|Search unavailable|Timed out|Stopped|Assistant)$/;
const NOTE = "The taxi reimbursement limit for the Pune offsite is 1800 rupees per day.\n\n"
  + "Hotel bookings for the Pune offsite are made by the travel desk only.\n";
const newConv = (page: Page) => page.getByRole("button", { name: "New conversation", exact: true }).first();

async function signIn(page: Page, id: string) {
  await page.goto("/");
  await page.getByLabel("Employee ID").fill(id);
  await page.getByLabel("Password").fill(CREDS.get(id) ?? "");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(newConv(page)).toBeVisible();
}

async function attach(page: Page, files: { name: string; mimeType: string; buffer: Buffer }[]) {
  const t0 = Date.now();
  await page.getByTestId("attach-input").first().setInputFiles(files);
  for (const f of files) await expect(page.getByRole("list", { name: "Attachments" }).getByRole("listitem").filter({ hasText: f.name })).toBeVisible();
  await expect(page.getByText("Reading…")).toHaveCount(0, { timeout: 120_000 });
  return Date.now() - t0;
}

async function askHere(page: Page, scenario: string, q: string, mustNot: string[] = []) {
  const box = page.getByPlaceholder("Ask about policies, people or business data");
  await box.fill(q);
  const before = await page.locator("main").getByText(CHIP).count();
  const t0 = Date.now();
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.locator("main").getByText(CHIP)).toHaveCount(before + 1, { timeout: 300_000 });
  const chip = page.locator("main").getByText(CHIP).last();
  const ms = Date.now() - t0;
  const body = await page.locator("main").innerText();
  const cites = await page.getByRole("button", { name: /^Open source \d+:/ }).count();
  const rec = { scenario, question: q, outcome: (await chip.innerText()).trim(), ms, citations: cites,
    leak: mustNot.some((m) => body.includes(m)) };
  results.push(rec); save();
  await page.screenshot({ path: `${OUT}/${scenario}.png` });
  return rec;
}

test.describe.configure({ mode: "serial" });

test("attachments: upload, grounded answer + citation, follow-up, OCR image, removal, isolation, no-attachment path", async ({ page, browser }) => {
  test.setTimeout(1_500_000);
  await signIn(page, "SCE-0057");
  await newConv(page).click();
  await expect(page.getByRole("button", { name: "Attach files" })).toBeVisible();
  results.push({ scenario: "00-attach-button-visible", ok: true });

  // 1. Text attachment -> attachment-only answer with an attachment citation
  const upMs = await attach(page, [{ name: "offsite_note.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) }]);
  await expect(page.getByRole("list", { name: "Attachments" }).getByRole("listitem").filter({ hasText: "offsite_note.txt" })).toContainText("TXT");
  results.push({ scenario: "01-upload-txt", ms: upMs }); save();
  const a1 = await askHere(page, "02-attachment-answer", "What is the taxi reimbursement limit in the attached note?");
  if (a1.citations > 0) {
    await page.getByRole("button", { name: /^Open source 1:/ }).first().click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("offsite_note.txt");
    results.push({ scenario: "02b-citation-viewer", attachment_source_shown: true }); save();
    await page.screenshot({ path: `${OUT}/02b-citation.png` });
    await page.keyboard.press("Escape");
  }
  // 2. Follow-up in the same conversation
  await askHere(page, "03-follow-up", "Who makes the hotel bookings according to this file?");

  // 3. Cross-user isolation (API from a second signed-in browser context)
  const cid = await page.evaluate(async () => (await (await fetch("/api/conversations")).json())[0].conversation_id as string);
  const other = await browser.newPage();
  await signIn(other, "SCE-0411");
  const status = await other.evaluate(async (c) => (await fetch(`/api/conversations/${c}/attachments`)).status, cid);
  results.push({ scenario: "04-cross-user-list", status, isolated: status === 404 }); save();
  await other.close();

  // 4. Image OCR in a new conversation
  await newConv(page).click();
  const png = readFileSync(process.env.P10_RECEIPT ?? "");
  const ocrMs = await attach(page, [{ name: "receipt.png", mimeType: "image/png", buffer: png }]);
  await expect(page.getByRole("list", { name: "Attachments" }).getByRole("listitem").filter({ hasText: "receipt.png" })).toContainText("OCR text");
  results.push({ scenario: "05-upload-png-ocr", ms: ocrMs, thumbnail: await page.locator("li img").count() > 0 }); save();
  await askHere(page, "06-ocr-answer", "What was the total paid on this receipt?");

  // 5. Remove the attachment -> the cited answer is withdrawn from history
  await page.getByRole("button", { name: "Remove receipt.png" }).click();
  await expect(page.getByRole("list", { name: "Attachments" }).getByRole("listitem").filter({ hasText: "receipt.png" })).toHaveCount(0);
  const withdrawn = await page.evaluate(async () => {
    const id = (await (await fetch("/api/conversations")).json())[0].conversation_id;
    const d = await (await fetch(`/api/conversations/${id}`)).json();
    return d.messages.filter((m: { role: string; status: string }) => m.role === "assistant").map((m: { status: string }) => m.status);
  });
  results.push({ scenario: "07-remove-withdraws", statuses: withdrawn }); save();

  // 6. Attachment-free question still uses the normal path (no attachment in this new chat)
  await newConv(page).click();
  await askHere(page, "08-no-attachment-policy", "What is the domestic per diem for an L3 employee?");
});
