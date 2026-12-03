import { expect, test } from "@playwright/test";
import type { Research, Task } from "./src/types";

test("researcher inspects a passage, annotates it, exports and disconnects", async ({
  page,
}) => {
  const record: Research = {
    type: "research",
    question: "Compare trial reports",
    claims: [
      {
        id: "a",
        document_id: "PMID:1",
        text: "Reference effect estimate",
        section: "Results",
        passage: "Reference evidence",
        quantities: { value: 0.8, measure: "hazard ratio" },
      },
    ],
    documents: [
      {
        id: "PMID:1",
        title: "Fixture report",
        study: "Study A",
        kind: "publication",
        url: "https://pubmed.ncbi.nlm.nih.gov/1/",
        section: "Results",
        rights: "Test fixture",
        date: "2020-01-01",
      },
    ],
    studies: [
      {
        id: "PMID:1",
        study: "Study A",
        population: "Synthetic",
        outcome: "Test endpoint",
        sample: 30,
        design: "Test",
        follow_up: null,
        intervention: null,
        comparator: null,
      },
    ],
    comparison: [],
    reviews: [],
    limitations: ["Test fixture"],
    finding: "source_evidence",
    source_retrieved_at: "2026-01-01",
    corpus_version: "local",
  };
  let submitted = false;
  const row: Task = {
    task_id: "task1",
    objective: record.question,
    status: "completed",
    kind: "research",
    revision: 0,
    artifact: record,
    operations: [],
    events: [],
  };
  await page.route("**/api/**", async (route) => {
    expect(route.request().headers().authorization).toBe(
      "Bearer fixture-token",
    );
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/projects")
      return route.fulfill({ json: { projects: [] } });
    if (path === "/api/tasks" && route.request().method() === "POST") {
      submitted = true;
      return route.fulfill({ status: 202, json: { task_id: "task1" } });
    }
    if (path === "/api/tasks")
      return route.fulfill({ json: { tasks: submitted ? [row] : [] } });
    if (path.endsWith("/reviews")) {
      const body = route.request().postDataJSON();
      expect(body.revision).toBe(0);
      row.revision++;
      record.reviews.push({
        revision: 1,
        claim_id: "a",
        decision: body.decision,
        replacement: body.replacement,
        note: body.note,
        reviewer: "test",
        at: new Date().toISOString(),
      });
    }
    return route.fulfill({ json: path.endsWith("/export") ? record : row });
  });
  await page.goto("/");
  await page.getByLabel("Workspace access token").fill("fixture-token");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Run synthesis" }).click();
  await expect(
    page.getByText("Reference evidence", { exact: true }),
  ).toBeVisible();
  await page.getByLabel("Review decision").selectOption("correct");
  await page.getByLabel("Corrected claim").fill("Corrected estimate");
  await page.getByLabel("Review note").fill("Comparison label corrected");
  await page.getByRole("button", { name: "Save review" }).click();
  await expect(page.getByText("Latest human decision · correct")).toBeVisible();
  await expect(
    page.getByRole("button", {
      name: /Corrected estimate.*Human-revised wording/,
    }),
  ).toBeVisible();
  await page.getByRole("button", { name: "History", exact: true }).click();
  await page.getByRole("button", { name: row.objective, exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Study comparison" }),
  ).toBeVisible();
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export artifact" }).click();
  expect((await downloaded).suggestedFilename()).toBe("research-task1.json");
  await page.getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByLabel("Workspace access token")).toHaveValue("");
});

test("mobile simulation form requires explicit assumptions and switches outcome fields", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/projects", (r) =>
    r.fulfill({ json: { projects: [] } }),
  );
  await page.route("**/api/tasks", (r) => r.fulfill({ json: { tasks: [] } }));
  await page.goto("/");
  await page.getByLabel("Workspace access token").fill("local");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Trial simulation" }).click();
  await page.getByLabel("Outcome distribution").selectOption("survival");
  await expect(page.getByLabel("Control hazard")).toHaveValue("0.1");
  await expect(page.getByLabel("Mean difference")).toHaveCount(0);
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(overflow).toBe(false);
});

test("project memory preference is limited to supported research workflows", async ({
  page,
}) => {
  let payload;
  await page.route("**/api/projects", (route) =>
    route.fulfill({
      json: {
        projects: [{ project_id: "two", name: "Recent" }],
        next_before: "two",
      },
    }),
  );
  await page.route("**/api/projects?before=two", (route) =>
    route.fulfill({
      json: {
        projects: [{ project_id: "one", name: "Example" }],
        next_before: null,
      },
    }),
  );
  const firstNote = {
    id: "b",
    text: "Current note",
    source_task_id: "abc",
    expires_at: "2029-01-01",
  };
  await page.route("**/api/projects/one/memory", (route) =>
    route.fulfill({ json: { records: [firstNote], next_before: "b" } }),
  );
  await page.route("**/api/projects/one/memory?before=b", (route) =>
    route.fulfill({
      json: {
        records: [{ ...firstNote, id: "a", text: "Earlier note" }],
        next_before: null,
      },
    }),
  );
  await page.route("**/api/tasks**", (route) => {
    if (route.request().method() === "POST") {
      payload = route.request().postDataJSON();
      return route.fulfill({ status: 202, json: { task_id: "simulation" } });
    }
    return route.fulfill({
      json: route.request().url().endsWith("/simulation")
        ? {
            task_id: "simulation",
            kind: "simulation",
            status: "completed",
            objective: "Simulation",
            operations: [],
            events: [],
          }
        : { tasks: [] },
    });
  });
  await page.goto("/");
  await page.getByLabel("Workspace access token").fill("local");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Load older projects" }).click();
  await page.getByLabel("Project", { exact: true }).selectOption("one");
  await page.getByText("Project notes (1+)", { exact: true }).click();
  await page.getByRole("button", { name: "Load older notes" }).click();
  await expect(page.getByText("Earlier note", { exact: true })).toBeVisible();
  await page.getByLabel("Use project notes for planning").check();
  await page.getByLabel("Execution mode").selectOption("deterministic");
  await expect(page.getByLabel("Use project notes for planning")).toHaveCount(
    0,
  );
  await page.getByRole("button", { name: "Trial simulation" }).click();
  await page.getByRole("button", { name: "Run simulation" }).click();
  await expect
    .poll(() => payload)
    .toMatchObject({
      kind: "simulation",
      project_id: "one",
      use_project_memory: false,
    });
});

test("live scientific workflow completes with study and evidence panes", async ({
  page,
}) => {
  test.skip(
    !process.env.P8_BROWSER_TOKEN || !process.env.P8_BASE_URL,
    "Requires a running deployment with a research workspace credential",
  );
  await page.goto("/");
  await page
    .getByLabel("Workspace access token")
    .fill(process.env.P8_BROWSER_TOKEN!);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText("Create project", { exact: true }).click();
  await page.getByLabel("Project name").fill("Study comparisons " + Date.now());
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByLabel("Use project notes for planning")).toBeVisible();
  await page.getByLabel("Include a hypothetical trial analysis").check();
  await page.getByLabel("Execution mode").selectOption("deterministic");
  await page.getByRole("button", { name: "Run synthesis" }).click();
  await expect(
    page.getByRole("heading", { name: "Study comparison" }),
  ).toBeVisible({ timeout: 35000 });
  await expect(page.getByText("Source passage", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Simulated study results" }),
  ).toBeVisible();
  await page.getByRole("button", { name: /PMID:20228401 ACCORD BP/ }).click();
  await page
    .getByLabel("Review note")
    .fill("Source passage and population checked.");
  await page.getByRole("button", { name: "Save review" }).click();
  await expect(page.getByText("Latest human decision · accept")).toBeVisible();
  await page.getByText("Project notes (0)", { exact: true }).click();
  await page
    .getByLabel("Note from this analysis")
    .fill("Keep registry enrollment distinct from the analyzed population.");
  await page.getByRole("button", { name: "Save for 30 days" }).click();
  await expect(
    page.getByText("Project notes (1)", { exact: true }),
  ).toBeVisible();
  if (process.env.P8_UI_SCREENSHOT) {
    await page
      .locator("section.panel")
      .filter({ has: page.getByRole("heading", { name: "Evidence review" }) })
      .screenshot({ path: process.env.P8_UI_SCREENSHOT });
  }
  await page.getByLabel("Review decision").selectOption("correct");
  await page.getByLabel("Correction target").selectOption("population");
  await page
    .getByLabel("Corrected field value")
    .fill("Adults with type 2 diabetes at elevated cardiovascular risk");
  await page
    .getByLabel("Review note")
    .fill("Standardized the population description.");
  await page.getByRole("button", { name: "Save review" }).click();
  await expect(
    page.getByText("Human correction recorded", { exact: true }),
  ).toBeVisible();
});
