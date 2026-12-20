import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

import { PASSWORD, PORTAL } from "./env";

export async function signIn(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).not.toHaveURL(/\/login/);
}

export async function portalSignIn(page: Page, email: string) {
  await page.goto(`${PORTAL}/login`);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Your requests" })).toBeVisible();
}

/** Fails on serious or critical WCAG 2.2 A/AA issues found by axe-core. */
export async function expectAccessible(page: Page) {
  // Measure the settled page: entrance fades blend colours while they run, which would make
  // contrast read lower than it is. Some pages show a loader first, so the page must stay
  // settled for half a second. Looping decoration (the AI orb, aria-hidden) is ignored.
  await page.waitForFunction(
    () => {
      const w = window as unknown as { __settledSince?: number };
      const settled =
        document
          .getAnimations()
          .every(
            (a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity,
          ) &&
        // Motion runs some transitions in JavaScript (inline opacity), outside getAnimations().
        Array.from(document.querySelectorAll<HTMLElement>("[style*=opacity]")).every(
          (el) =>
            el.style.opacity === "" ||
            el.style.opacity === "1" ||
            !!el.closest("[aria-hidden=true]"),
        );
      if (!settled) {
        w.__settledSince = undefined;
        return false;
      }
      w.__settledSince ??= performance.now();
      return performance.now() - w.__settledSince > 500;
    },
    undefined,
    { polling: 100 },
  );
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(
    serious.flatMap((v) =>
      v.nodes.map(
        (n) =>
          `${v.id} at ${n.target.join(" ")}: ${(n.failureSummary ?? "").replace(/\s+/g, " ").slice(0, 240)}`,
      ),
    ),
  ).toEqual([]);
}
