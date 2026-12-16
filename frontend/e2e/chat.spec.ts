import { expect, test } from "@playwright/test";

// Real query -> verified answer -> clickable source -> mapped highlight. No mocks.
test("verified answer opens its source with a highlight (keyboard)", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("note")).toContainText("Development persona");
  await page.getByRole("button", { name: /Nandini Pandey/ }).click();
  await page.getByRole("button", { name: "What is the domestic per diem for an L3 employee?" }).click();
  await expect(page.getByRole("status")).toContainText("Searching documents");
  await expect(page.getByText("Verified answer")).toBeVisible({ timeout: 200_000 });
  const chip = page.getByRole("button", { name: /^Open source 1:/ });
  await chip.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Verified quote");
  await expect(dialog).toContainText(/Exact highlight|Approximate highlight/);
  await expect(dialog.locator("[data-highlight]").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});

test("another persona cannot open a copied citation URL", async ({ page, browser }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /Nandini Pandey/ }).click();
  const convs = await (await page.request.get("/api/conversations")).json();
  let citationUrl = "";
  for (const c of convs) {
    const detail = await (await page.request.get(`/api/conversations/${c.conversation_id}`)).json();
    const m = detail.messages.find((x: { citations: unknown[] }) => x.citations.length > 0);
    if (m) { citationUrl = `/api/messages/${m.message_id}/citations/1`; break; }
  }
  test.skip(!citationUrl, "run the first test to create a cited answer");
  expect((await page.request.get(citationUrl)).status()).toBe(200);
  const other = await browser.newContext();
  const p2 = await other.newPage();
  await p2.goto("/");
  expect((await p2.request.get(citationUrl)).status()).toBe(401); // no session
  await p2.getByRole("button", { name: /Vikram Qureshi/ }).click();
  expect((await p2.request.get(citationUrl)).status()).toBe(404); // other owner: not found
  await other.close();
});
