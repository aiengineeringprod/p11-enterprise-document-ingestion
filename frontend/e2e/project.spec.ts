import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const screenshotDirectory = process.env.P11_SCREENSHOT_DIR ||
  fileURLToPath(new URL("../../docs/screenshots", import.meta.url));
const LEAVE_POLICY = [
  "# Leave policy",
  "",
  "Employees accrue 1.5 days of annual leave per month of service.",
  "Carry-over is limited to five days. Contact hr-benefits@example.com for exceptions.",
].join("\n");
const EXPENSES = "<html><script>steal()</script><body><h2>Expenses</h2>" +
  "<p>Receipts are required above 25 dollars. Email finance@example.com with questions.</p></body></html>";

/** Submits and waits for the server to accept the job, then confirms the UI selected that job. */
async function submitAndSelect(page: Page): Promise<{ id: string; status: string }> {
  const accepted = page.waitForResponse((response) =>
    response.request().method() === "POST" && new URL(response.url()).pathname.startsWith("/api/v1/documents"));
  await page.getByRole("button", { name: "Start ingestion", exact: true }).click();
  const job = await (await accepted).json();
  await expect(page.locator("tr.selected-row")).toContainText(job.id.slice(0, 8));
  return job;
}

test("ingests, redacts, searches and documents the running application", async ({ page }) => {
  const key = process.env.P11_API_KEY;
  if (!key) throw new Error("P11_API_KEY is required for end-to-end testing");
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));

  await page.goto("/");
  await page.getByLabel("API key", { exact: true }).fill(key);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText("Connected workspace")).toBeVisible();

  await page.getByLabel("Filename").fill("leave-policy.md");
  await page.getByLabel("Document text").fill(LEAVE_POLICY);
  const first = await submitAndSelect(page);
  await expect(page.locator(".stage-node")).toHaveCount(5);
  await expect(page.locator(".outcome-line")).toContainText(/Created|Unchanged/, { timeout: 20000 });
  await expect(page.locator('.stage-node[data-stage="store"]')).toHaveAttribute("data-status", "completed");
  expect(first.status).toBe("queued");
  await page.screenshot({ path: join(screenshotDirectory, "ingest-lab.png"), fullPage: true });

  await page.getByRole("button", { name: "Upload file", exact: true }).click();
  await page.getByLabel("Document file").setInputFiles({
    name: "expenses.html", mimeType: "text/html", buffer: Buffer.from(EXPENSES),
  });
  await submitAndSelect(page);
  await expect(page.locator(".outcome-line")).toContainText(/Created|Unchanged/, { timeout: 20000 });
  await expect(page.locator(".mini-metrics")).toContainText("email");

  await page.getByRole("button", { name: "Documents", exact: true }).click();
  await page.getByRole("button", { name: "leave-policy.md", exact: true }).click();
  await expect(page.locator(".chunk-list li").first()).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "documents.png"), fullPage: true });

  await page.getByRole("button", { name: "Semantic Search", exact: true }).click();
  await page.getByLabel("Search query").fill("How is annual leave accrued?");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.locator(".hit-card").first()).toContainText("leave-policy.md");
  await page.screenshot({ path: join(screenshotDirectory, "semantic-search.png"), fullPage: true });

  await page.getByRole("button", { name: "About this Project", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Governed in, searchable out." })).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "knowledge-base.png"), fullPage: true });
  await page.getByRole("button", { name: "Code Explained", exact: true }).click();
  await expect(page.locator(".source-code")).toContainText("class IngestionPipeline");
  await page.getByRole("button", { name: "Term Glossary", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Idempotency", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Tools & Frameworks", exact: true }).click();
  await expect(page.getByRole("heading", { name: "PostgreSQL + pgvector", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "API Explorer", exact: true }).click();
  await expect(page.locator(".api-list")).toContainText("/api/v1/documents/upload");
  await page.getByRole("button", { name: "Show interactive Swagger" }).click();
  await expect(page.frameLocator("iframe").locator(".swagger-ui")).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "api-explorer.png"), fullPage: true });

  await page.getByRole("button", { name: "Check My Understanding", exact: true }).click();
  for (const track of ["About this Project", "Pipeline & Idempotency", "Chunking & Embeddings", "PII & Access Control"]) {
    await page.locator(".tabs").getByRole("button", { name: track, exact: true }).click();
    await expect(page.locator(".question")).toHaveCount(7);
  }
  await page.locator(".tabs").getByRole("button", { name: "About this Project", exact: true }).click();
  await page.screenshot({ path: join(screenshotDirectory, "understanding.png"), fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Ingest Lab", exact: true }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: join(screenshotDirectory, "mobile.png"), fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1100 });

  await page.getByRole("button", { name: "Disconnect", exact: true }).click();
  await expect(page.getByLabel("API key", { exact: true })).toBeVisible();
  expect(failures).toEqual([]);
});
