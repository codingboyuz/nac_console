import { expect, test } from "@playwright/test";

test("an operator makes a guest code and the public page asks for it", async ({ page, browser }) => {
  await page.goto("/nac/guests");
  await page.getByRole("button", { name: "Kod yaratish" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Mehmon VLAN'i").fill("30");
  await dialog.getByLabel("Izoh").fill("Seminar");
  await dialog.getByRole("button", { name: "Yaratish" }).click();
  await expect(dialog.getByTestId("guest-code")).toHaveText(/^[2-9A-Z]{4}-[2-9A-Z]{4}$/);
  await dialog.getByRole("button", { name: "Yopish", exact: true }).last().click();
  await expect(page.getByRole("row", { name: /Seminar/ })).toContainText("0 / 1");

  // Without an account: the page opens and a wrong code is refused in words.
  const visitor = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 390, height: 800 } });
  const guest = await visitor.newPage();
  await guest.goto(new URL("/guest", page.url()).href);
  await expect(guest.getByText(/hali aniqlanmadi/)).toBeVisible();
  await guest.getByLabel("Ismingiz").fill("Ali");
  await guest.getByLabel("Kod").fill("AAAA-AAAA");
  await guest.getByRole("button", { name: "Internetni ochish" }).click();
  await expect(guest.getByText(/Kod noto'g'ri/)).toBeVisible();
  await visitor.close();
});
