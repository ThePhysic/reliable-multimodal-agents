import { test, expect } from "@playwright/test";

test("recorded evidence navigation and artifact identities", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 400) errors.push(response.url());
  });
  const response = await page.goto("./");
  expect(response?.ok()).toBe(true);
  await expect(
    page.getByRole("heading", { name: "Evidence explorer" }),
  ).toBeVisible();
  await expect(
    page.getByText("Recorded replay · no live execution"),
  ).toBeVisible();
  await page.getByRole("button", { name: "Before pod termination" }).click();
  await expect(page.getByRole("cell", { name: "started" })).toBeVisible();
  await page.getByRole("button", { name: "After reconciliation" }).click();
  await expect(
    page.getByText("Reconciled receipt", { exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Research", exact: true }).click();
  await expect(page.getByText("Passage SHA-256")).toBeVisible();
  await page.getByLabel("Export revision").selectOption("0");
  await expect(
    page.getByText("This revision predates human review."),
  ).toBeVisible();
  await page.getByLabel("Export revision").selectOption("2");
  await expect(
    page.getByText(/Reviewed the endpoint and population/),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Simulated study results" }),
  ).toBeVisible();
  await page
    .getByRole("link", { name: "Robot inspection", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Verified indoor inspection" }),
  ).toBeVisible();
  expect(
    await page
      .locator("main img")
      .first()
      .evaluate(
        (image: HTMLImageElement) => image.complete && image.naturalWidth > 0,
      ),
  ).toBe(true);
  await page
    .getByRole("link", { name: "Generated plans", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Compiled operations" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Rejected plan" }).click();
  await page.getByLabel("Proposal attempt").selectOption("1");
  await expect(page.getByText(/No workflow was submitted/)).toBeVisible();
  await page.getByRole("link", { name: "Measurements", exact: true }).click();
  await page.getByLabel("Experiment").selectOption("admission");
  await expect(
    page.getByRole("columnheader", { name: "HTTP 429" }),
  ).toBeVisible();
  expect(errors).toEqual([]);
});

test("small viewport and direct link preserve navigation", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("./#research");
  await expect(
    page.getByRole("link", { name: "Research", exact: true }),
  ).toHaveAttribute("aria-current", "page");
  for (const tab of [
    "Worker recovery",
    "Robot inspection",
    "Generated plans",
    "Measurements",
  ]) {
    await page.getByRole("link", { name: tab, exact: true }).click();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
  }
  await page.getByLabel("Experiment").selectOption("citations");
  await expect(
    page.getByRole("heading", { name: "Structured citation checks" }),
  ).toBeVisible();
});
