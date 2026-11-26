import { defineConfig, devices } from "@playwright/test";

// Browser test against the DEPLOYED app (CloudFront URL, real Cognito, real API). No local
// servers. scripts/aws/smoke.ps1 -Ui runs it with a temporary signed-in editor:
//   DEPLOYED_URL, COGNITO_AUTHORITY, COGNITO_CLIENT_ID, ID_TOKEN, ACCESS_TOKEN, REFRESH_TOKEN,
//   USER_EMAIL
export default defineConfig({
  testDir: "./e2e-deployed",
  timeout: 120_000,
  retries: 0, // it writes to the real app: never repeat it silently
  use: { baseURL: process.env.DEPLOYED_URL, trace: "retain-on-failure" },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"], channel: process.env.PW_CHANNEL } },
  ],
});
