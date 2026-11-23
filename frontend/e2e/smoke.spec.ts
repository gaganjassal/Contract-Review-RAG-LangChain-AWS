import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

const PDF = fileURLToPath(new URL("../../data/contracts/MSA-REDMAPLE-001.pdf", import.meta.url));

test("upload a PDF, ask a question, click the citation, see the clause highlighted", async ({
  page,
}) => {
  // 1. Upload
  await page.goto("/library");
  await page.getByTestId("upload-input").setInputFiles(PDF);
  await expect(page.getByRole("status")).toHaveText("MSA-REDMAPLE-001 uploaded as v1");
  await expect(page.getByRole("link", { name: "MSA-REDMAPLE-001" })).toBeVisible();

  // 2. Ask (a fresh matter, so no session is reused from an earlier run)
  await page.goto("/chat");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.getByLabel("Matter").fill(`e2e-${Date.now()}`);
  await page.getByLabel("Question").fill("What is the indemnity cap in the Red Maple MSA?");
  await page.getByRole("button", { name: "Send" }).click();
  const citation = page.getByRole("button", { name: /^Open citation 1: MSA-REDMAPLE-001/ });
  await expect(citation).toBeVisible();

  // 3. Click the citation -> the original PDF opens with the cited clause highlighted
  await citation.click();
  await expect(page).toHaveURL(/\/documents\/MSA-REDMAPLE-001\?clause=/);
  await expect(page.getByTestId("pdf-view")).toBeVisible();
  await expect(page.locator(".pdf mark.hl").first()).toBeVisible();
  expect(await page.locator(".pdf mark.hl").count()).toBeGreaterThan(0);
});
