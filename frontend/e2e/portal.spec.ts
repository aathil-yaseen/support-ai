import { expect, test } from "@playwright/test";

import { CUSTOMER, PORTAL } from "./env";
import { expectAccessible, portalSignIn, signIn } from "./helpers";

test("a customer opens a request and the team sees it", async ({ browser }) => {
  const customer = await browser.newPage();
  await portalSignIn(customer, CUSTOMER);
  await expect(customer.getByText("Charged twice for March")).toBeVisible();

  await customer.getByRole("button", { name: "New request" }).click();
  await customer.getByLabel("Subject").fill("Refund for an annual plan");
  await customer
    .getByLabel("Details")
    .fill("I bought the annual plan by mistake last week. Can I get a refund?");
  // Help articles that may answer it appear while typing (real hybrid search).
  await expect(customer.getByText("These articles may answer your question")).toBeVisible();
  await expect(customer.getByText("Refunds and duplicate charges").first()).toBeVisible();
  await customer.getByRole("button", { name: "Send request" }).click();
  await expect(customer.getByRole("heading", { name: "Refund for an annual plan" })).toBeVisible();

  const staff = await browser.newPage();
  await signIn(staff, "priya@lumen.example.com");
  await staff.goto("/inbox");
  await staff.getByRole("button", { name: /All open/ }).click();
  await expect(staff.getByRole("link", { name: /Refund for an annual plan/ })).toBeVisible();
});

test("customers only see their own requests", async ({ page }) => {
  await portalSignIn(page, "kenji@customer.example.com");
  await expect(page.getByText("Cannot upload files larger than 2 GB")).toBeVisible();
  await expect(page.getByText("Charged twice for March")).toHaveCount(0);
});

test("accessibility: portal pages", async ({ page }) => {
  await page.goto(`${PORTAL}/login`);
  await expectAccessible(page);
  await portalSignIn(page, CUSTOMER);
  await expectAccessible(page);
  await page.goto(`${PORTAL}/new`);
  await expectAccessible(page);
});
