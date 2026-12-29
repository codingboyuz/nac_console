import { expect, test } from "@playwright/test";
import { CONSOLE, SIGNED_OUT, fillLogin, signIn } from "./support";

test.use({ storageState: SIGNED_OUT });

test("a wrong password is refused with a readable message", async ({ page }) => {
  await page.goto("/login");
  await fillLogin(page, "auditor", "Wrong!Passw0rd1");
  await expect(page.getByText("Login yoki parol noto'g'ri")).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
});

test("signing in returns to the page that was asked for", async ({ page }) => {
  await page.goto("/devices?q=SW-CORE");
  await expect(page).toHaveURL(/\/login\?next=/);
  await fillLogin(page, "admin");
  await expect(page).toHaveURL(`${CONSOLE}/devices?q=SW-CORE`);
  await expect(page.getByRole("link", { name: "SW-CORE-01" })).toBeVisible();
});

for (const next of ["//evil.test/", "/\t/evil.test/", "https://evil.test/", "/\\evil.test/"]) {
  test(`a login link cannot lead to another site: ${JSON.stringify(next)}`, async ({ page }) => {
    const foreign: string[] = [];
    await page.route((url) => url.hostname === "evil.test", (route) => {
      foreign.push(route.request().url());
      return route.fulfill({ body: "" });
    });
    await page.goto(`/login?next=${encodeURIComponent(next)}`);
    await fillLogin(page, "admin");
    await expect(page.getByRole("button", { name: "Hisob menyusi" })).toBeVisible();
    expect(new URL(page.url()).origin).toBe(CONSOLE);
    expect(foreign).toEqual([]);
  });
}

test("signing out ends the session", async ({ page }) => {
  await signIn(page, "leaver");
  await page.getByRole("button", { name: "Hisob menyusi" }).click();
  await page.getByRole("button", { name: "Tizimdan chiqish" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/devices");
  await expect(page).toHaveURL(/\/login\?next=/);
});

test("an auditor can look but gets no buttons that change things", async ({ page }) => {
  await signIn(page, "auditor");
  await page.goto("/devices");
  await expect(page.getByRole("link", { name: "SW-CORE-01" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Qurilma qo'shish" })).toHaveCount(0);
  await page.getByRole("link", { name: "SW-CORE-01" }).click();
  await page.getByRole("tab", { name: "Interfeyslar" }).click();
  await expect(page.getByRole("cell", { name: "GigabitEthernet0/0/1", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Terminal" })).toHaveCount(0);
});
