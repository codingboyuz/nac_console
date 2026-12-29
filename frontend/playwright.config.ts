import { defineConfig, devices } from "@playwright/test";
import { API, CONSOLE, SESSION } from "./e2e/support";

/*
 * Browser tests of the production build against the real API with fictional switches
 * (backend/tests/browser_server.py): `npm run test:e2e`. E2E_NO_BUILD=1 reuses the last build.
 */
const python = process.env.E2E_PYTHON ?? "uv run python";
const nextPort = 3101;

export default defineConfig({
  testDir: "e2e",
  timeout: 20_000,
  workers: 1, // one backend with one set of switches
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: CONSOLE,
    locale: "uz-UZ",
    timezoneId: "Asia/Tashkent",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "sign-in", testMatch: "session.setup.ts" },
    {
      name: "desktop",
      testIgnore: "phone.spec.ts",
      dependencies: ["sign-in"],
      use: { ...devices["Desktop Chrome"], storageState: SESSION },
    },
    {
      name: "phone",
      testMatch: ["phone.spec.ts", "pages.spec.ts"],
      dependencies: ["sign-in"],
      use: { ...devices["Pixel 7"], storageState: SESSION },
    },
  ],
  webServer: [
    {
      command: `${python} -m tests.browser_server`,
      cwd: "../backend",
      url: `${API}/test/ready`,
      timeout: 120_000,
      env: { BROWSER_TEST_API_PORT: new URL(API).port },
    },
    {
      command: `${process.env.E2E_NO_BUILD ? "" : "npm run build && "}node node_modules/next/dist/bin/next start -H 127.0.0.1 -p ${nextPort}`,
      timeout: 300_000,
      url: `http://127.0.0.1:${nextPort}/login`,
      // Empty as on a server: the browser opens WebSockets on the address of the console.
      env: { BACKEND_URL: API, COOKIE_SECURE: "false", NEXT_PUBLIC_WS_URL: "" },
    },
    {
      command: "node e2e/reverse-proxy.mjs",
      timeout: 300_000, // answers once the console does
      url: `${CONSOLE}/login`,
      env: { PROXY_PORT: new URL(CONSOLE).port, NEXT_PORT: String(nextPort), API_PORT: new URL(API).port },
    },
  ],
});
