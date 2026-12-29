import { expect, test, type Page } from "@playwright/test";
import { SIGNED_OUT, openDevice, signIn } from "./support";

const PAGES = [
  "/", "/devices", "/monitoring", "/alerts", "/jobs", "/backups", "/mac", "/discovery",
  "/switch-ports", "/topology", "/reports", "/nac/guests", "/nac/devices", "/nac/journal", "/nac/endpoints", "/nac/sessions", "/nac/policies", "/nac/radius", "/credentials", "/users", "/audit",
];

/** Script errors and failed requests, which a page may otherwise hide behind an empty table. */
function collectProblems(page: Page) {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(`exception: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && problems.push(`console: ${m.text()}`));
  page.on("response", (r) => r.status() >= 400 && problems.push(`HTTP ${r.status()}: ${r.url()}`));
  return problems;
}

async function expectSettled(page: Page) {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText(/Yuklanmoqda|yuklanmoqda|o'qilmoqda/)).toHaveCount(0);
}

async function expectNoSidewaysScroll(page: Page) {
  const [content, screen] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  expect(content, "page is wider than the screen").toBeLessThanOrEqual(screen);
}

for (const path of PAGES) {
  test(`${path} opens without errors and fits the screen`, async ({ page }) => {
    const problems = collectProblems(page);
    await page.goto(path);
    await expectSettled(page);
    await expectNoSidewaysScroll(page);
    expect(problems).toEqual([]);
  });
}

async function openEveryTab(page: Page, count: number) {
  await openDevice(page, "SW-CORE-01");
  const tabs = page.getByRole("tab");
  await expect(tabs).toHaveCount(count);
  for (const tab of await tabs.all()) {
    await tab.click();
    await expect(tab).toHaveAttribute("aria-selected", "true");
    await expectSettled(page);
    await expectNoSidewaysScroll(page);
  }
}

test("every tab of a switch opens without errors and fits the screen", async ({ page }) => {
  const problems = collectProblems(page);
  await openEveryTab(page, 8);
  expect(problems).toEqual([]);
});

test.describe("auditor", () => {
  test.use({ storageState: SIGNED_OUT });

  test("is offered only pages and tabs that work for this role", async ({ page, isMobile }) => {
    test.skip(isMobile, "the same permissions on every screen");
    await signIn(page, "auditor");
    const problems = collectProblems(page);
    const links = page.getByRole("complementary").getByRole("navigation").getByRole("link");
    const paths = await links.evaluateAll((all) => all.map((a) => a.getAttribute("href")!));
    expect(paths.length).toBeGreaterThan(5);
    for (const path of paths) {
      await page.goto(path);
      await expectSettled(page);
    }
    await openEveryTab(page, 5);
    expect(problems).toEqual([]);
  });
});
