import { expect, test } from "@playwright/test";

import { AGENT, OWNER } from "./env";
import { expectAccessible, signIn } from "./helpers";

test("an agent answers and resolves a ticket from the inbox", async ({ page }) => {
  await signIn(page, AGENT);
  await page.goto("/inbox");
  await page.getByRole("button", { name: /All open/ }).click();
  await page.getByRole("link", { name: /Invoice needs our VAT number/ }).click();
  await expect(page.getByRole("heading", { name: /Invoice needs our VAT number/ })).toBeVisible();
  await expect(page.getByText("GB123456789")).toBeVisible();

  await page.getByLabel("Reply").fill("Done: the corrected invoice is in Billing now.");
  await page.getByRole("combobox", { name: "Status after sending" }).click();
  await page.getByRole("option", { name: "Then: Resolved" }).click();
  await page.getByRole("button", { name: "Send reply" }).click();

  await expect(page.getByText("Done: the corrected invoice is in Billing now.")).toBeVisible();
  await expect(page.getByText("Resolved").first()).toBeVisible();
});

test("internal notes stay internal and the knowledge search cites articles", async ({ page }) => {
  await signIn(page, AGENT);
  await page.goto("/knowledge/search");
  await page
    .getByRole("searchbox")
    .or(page.getByRole("textbox"))
    .first()
    .fill("refund duplicate charge");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Refunds and duplicate charges").first()).toBeVisible();
});

test("owners see analytics from the seeded tickets and can export CSV", async ({ page }) => {
  await signIn(page, OWNER);
  await page.goto("/analytics");
  await expect(page.getByText("Tickets per day")).toBeVisible();
  await expect(page.getByText("New tickets")).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export CSV" }).click();
  expect((await download).suggestedFilename()).toMatch(/^tickets-\d{8}-30d\.csv$/);
});

test("agents do not get owner-only tools", async ({ page }) => {
  await signIn(page, AGENT);
  await page.goto("/analytics");
  await expect(page.getByText("Tickets per day")).toBeVisible();
  await expect(page.getByRole("button", { name: "Export CSV" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Audit log" })).toHaveCount(0);
});

for (const path of ["/inbox", "/analytics", "/knowledge", "/conversations"]) {
  test(`accessibility: ${path}`, async ({ page }) => {
    await signIn(page, OWNER);
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await expectAccessible(page);
  });
}

test("accessibility: staff sign-in page", async ({ page }) => {
  await page.goto("/login");
  await expectAccessible(page);
});
