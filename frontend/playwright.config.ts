import { defineConfig, devices } from "@playwright/test";

// The smoke test starts its own offline backend (throwaway Postgres, scripted LLM, no API keys)
// and a Vite dev server pointed at it, on ports that won't clash with a running dev setup.
const python =
  process.env.PYTHON ??
  (process.platform === "win32" ? "..\\.venv\\Scripts\\python.exe" : "../.venv/bin/python");

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  retries: process.env.CI ? 1 : 0,
  use: { baseURL: "http://localhost:5174", trace: "retain-on-failure" },
  // PW_CHANNEL=msedge uses the Edge installed on Windows instead of Playwright's own Chromium.
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"], channel: process.env.PW_CHANNEL } },
  ],
  webServer: [
    {
      command: `${python} ../backend/scripts/e2e_server.py --port 8766`,
      url: "http://127.0.0.1:8766/health",
      timeout: 180_000,
      reuseExistingServer: false,
    },
    {
      command: "npx vite --port 5174 --strictPort",
      url: "http://localhost:5174",
      env: { API_TARGET: "http://127.0.0.1:8766" },
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
});
