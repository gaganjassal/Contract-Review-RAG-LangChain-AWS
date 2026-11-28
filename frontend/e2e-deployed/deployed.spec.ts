/**
 * The deployed app in a real browser: CloudFront -> React app -> Cognito sign-in -> API.
 *
 * Signing in through Cognito's hosted page would mean typing a password into a third-party form,
 * so the test does what oidc-client-ts does after a successful sign-in: it stores the user's
 * tokens (from a temporary user that smoke.ps1 creates and deletes) in sessionStorage under the
 * library's own key. Everything after that - token on every call, editor-only controls, S3,
 * Titan embeddings - is the real path. No Claude call is made (smoke.ps1 already checks /ask).
 */
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

const env = (name: string): string => {
  const v = process.env[name];
  if (!v) throw new Error(`${name} is not set (run this through scripts/aws/smoke.ps1 -Ui)`);
  return v;
};

const authority = env("COGNITO_AUTHORITY");
const clientId = env("COGNITO_CLIENT_ID");
const idToken = env("ID_TOKEN");
const email = env("USER_EMAIL");

test("a visitor without a session is sent to the Cognito sign-in page", async ({ page }) => {
  await page.goto("/library");
  await page.waitForURL(/amazoncognito\.com\/(login|oauth2\/authorize)/, { timeout: 30_000 });
});

test.describe("signed in as a contract editor", () => {
  test.beforeEach(async ({ page }) => {
    const claims = JSON.parse(Buffer.from(idToken.split(".")[1], "base64url").toString());
    const stored = JSON.stringify({
      id_token: idToken,
      access_token: env("ACCESS_TOKEN"),
      refresh_token: process.env.REFRESH_TOKEN,
      token_type: "Bearer",
      scope: "openid email profile",
      profile: claims,
      expires_at: claims.exp,
    });
    // oidc-client-ts key: "oidc." + "user:<authority>:<client id>" (WebStorageStateStore).
    await page.addInitScript(
      ([key, value]) => window.sessionStorage.setItem(key, value),
      [`oidc.user:${authority}:${clientId}`, stored],
    );
  });

  test("library, viewer and an editor upload work end to end", async ({ page, request }) => {
    // Signed in: the header shows who and that they're an editor; the seeded library is there.
    await page.goto("/library");
    await expect(page.getByRole("heading", { name: "Contract library" })).toBeVisible();
    await expect(page.locator("header .user")).toContainText(email);
    await expect(page.locator("header .user")).toContainText("editor");
    const seeded = page.getByRole("link", { name: "NDA-IRONBRIDGE-001" });
    await expect(seeded).toBeVisible();

    // Open a contract: its clauses come from the API (RDS) with the token attached.
    await seeded.click();
    await expect(page).toHaveURL(/\/documents\/NDA-IRONBRIDGE-001/);
    await expect(page.getByRole("heading", { name: "NDA-IRONBRIDGE-001" })).toBeVisible();

    // Upload as an editor: S3 for the file, Titan for the embeddings, RDS for the clauses.
    const id = `UITEST-${Date.now().toString(36).toUpperCase()}`;
    const file = join(mkdtempSync(join(tmpdir(), "ui-")), `${id}.md`);
    writeFileSync(
      file,
      `# Mutual Non-Disclosure Agreement\nContract ID: ${id}\nVendor: UI Test Ltd.\n` +
        `Document Type: NDA\nEffective Date: 2026-01-01\n## 5. Term\n` +
        `This Agreement remains in force for 2 years from the Effective Date.\n`,
    );
    await page.goto("/library");
    try {
      await page.getByTestId("upload-input").setInputFiles(file);
      await expect(page.getByRole("status")).toHaveText(`${id} uploaded as v1`, {
        timeout: 60_000,
      });
      await expect(page.getByRole("link", { name: id })).toBeVisible();
    } finally {
      // Leave the shared library as it was.
      await request.delete(`/api/documents/${id}`, {
        headers: { Authorization: `Bearer ${idToken}` },
      });
    }
  });
});
