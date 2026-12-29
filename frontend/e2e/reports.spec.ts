import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

test("a report is shown and downloaded, and prints without the menu", async ({ page }) => {
  await page.goto("/reports");
  await expect(page.getByRole("columnheader", { name: "Ishlagan, %" })).toBeVisible();
  await page.locator("select").selectOption("ports");
  await expect(page.getByRole("columnheader", { name: "Bandlik, %" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "SW-CORE-01" })).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "CSV" }).click();
  const file = await (await download).path();
  expect(readFileSync(file, "utf8")).toContain("SW-CORE-01");

  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("cell", { name: "SW-CORE-01" })).toBeVisible();
  await expect(page.locator("aside").first()).toBeHidden();
});

test("the backup page says that there is no external copy", async ({ page }) => {
  await page.goto("/backups");
  await expect(page.getByText(/Yoqilmagan: backuplar faqat shu serverda/)).toBeVisible();
});
