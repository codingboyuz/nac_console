import { expect, test } from "@playwright/test";

test("the bottom bar and the menu lead to every section", async ({ page }) => {
  await page.goto("/");
  const bar = page.getByRole("navigation", { name: "Asosiy bo'limlar" });
  await bar.getByRole("link", { name: "Qurilmalar" }).tap();
  await expect(page).toHaveURL(/\/devices$/);

  await bar.getByRole("button", { name: "Menyu" }).tap();
  await page.getByRole("link", { name: "Audit jurnali" }).tap();
  await expect(page).toHaveURL(/\/audit$/);
  await expect(page.getByRole("link", { name: "Audit jurnali" })).toHaveCount(0); // the menu closed itself
});

test("the search field opens from the header", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Qidirish" }).tap();
  await page.getByPlaceholder("Qurilma, IP yoki MAC qidirish...").fill("SW-CORE-01");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/devices\?q=SW-CORE-01/);
  await expect(page.getByRole("link", { name: "SW-CORE-01" })).toBeVisible();
});
