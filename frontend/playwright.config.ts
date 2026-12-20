import { defineConfig, devices } from "@playwright/test";

// End-to-end tests run the real stack: the FastAPI app (scripts/e2e_server.py: real Postgres,
// in-process Redis and tasks, captured emails) and a production build of this Next.js app.
// The API server resets the test database on start; global-setup seeds it through the API.
const API_PORT = 8020;
const WEB_PORT = 3100;
const CI = !!process.env.CI;

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false, // the tests share one seeded workspace
  workers: 1,
  retries: CI ? 1 : 0,
  forbidOnly: CI,
  reporter: CI ? [["github"], ["html", { open: "never" }]] : "list",
  timeout: 45_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "uv run python scripts/e2e_server.py",
      cwd: "../backend",
      url: `http://127.0.0.1:${API_PORT}/health/ready`,
      env: { E2E_API_PORT: String(API_PORT), WEB_BASE_URL: `http://localhost:${WEB_PORT}` },
      reuseExistingServer: !CI,
      timeout: 120_000,
    },
    {
      command: `npm run build && npx next start -p ${WEB_PORT}`,
      url: `http://localhost:${WEB_PORT}/login`,
      env: { BACKEND_URL: `http://127.0.0.1:${API_PORT}`, NEXT_TELEMETRY_DISABLED: "1" },
      reuseExistingServer: !CI,
      timeout: 300_000,
    },
  ],
});
