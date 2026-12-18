import { expect, test } from "@playwright/test";
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";

// Phase 10 non-regression probe: one attachment-free policy question through the real app (local
// model, offline profile), run on its own so RAM admission is not affected by earlier answers.
const CREDS = new Map(readFileSync("../var/secrets/demo_credentials.local.txt", "utf8").split("\n")
  .filter((l) => l && !l.startsWith("#")).map((l) => l.trim().split("\t") as [string, string]));
const CHIP = /^(Verified answer|Partly verified|No answer|Unavailable|Insufficient evidence|Not permitted|Blocked by safeguards|Could not verify|Low memory|Search unavailable|Timed out)$/;

test("attachment-free policy question (no attachments in the chat)", async ({ page }) => {
  test.setTimeout(400_000);
  mkdirSync("test-results/p10", { recursive: true });
  await page.goto("/");
  await page.getByLabel("Employee ID").fill("SCE-0057");
  await page.getByLabel("Password").fill(CREDS.get("SCE-0057") ?? "");
  await page.getByRole("button", { name: "Sign in" }).click();
  const nc = page.getByRole("button", { name: "New conversation", exact: true }).first();
  await expect(nc).toBeVisible();
  await nc.click();
  await page.getByPlaceholder("Ask about policies, people or business data").fill("What is the domestic per diem for an L3 employee?");
  const t0 = Date.now();
  await page.getByRole("button", { name: "Ask" }).click();
  const chip = page.locator("main").getByText(CHIP).last();
  await expect(chip).toBeVisible({ timeout: 300_000 });
  const rec = { outcome: (await chip.innerText()).trim(), ms: Date.now() - t0,
    citations: await page.getByRole("button", { name: /^Open source \d+:/ }).count() };
  const extra: Record<string, unknown>[] = [];
  for (const q of ["How many employees are in the Bengaluru office?", "Who is the head of the Finance department?"]) {
    await nc.click();
    await page.getByPlaceholder("Ask about policies, people or business data").fill(q);
    const t1 = Date.now();
    await page.getByRole("button", { name: "Ask" }).click();
    await expect(page.locator("main").getByText(/^(Verified answer|Partly verified|No answer|Unavailable|Insufficient evidence|Not permitted|Low memory|Assistant|Directory|From records)$/).last()).toBeVisible({ timeout: 120_000 }).catch(() => undefined);
    await page.waitForTimeout(500);
    extra.push({ question: q, ms: Date.now() - t1, text_len: (await page.locator("main").innerText()).length,
      sql_or_dir_answer: /\d/.test(await page.locator("main").innerText()) });
  }
  writeFileSync("test-results/p10/noattach.json", JSON.stringify({ policy: rec, no_model_routes: extra }, null, 2));
  await page.screenshot({ path: "test-results/p10/09-no-attachment-policy.png" });
});
