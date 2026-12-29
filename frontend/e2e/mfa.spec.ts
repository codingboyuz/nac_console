import { createHmac } from "node:crypto";
import { expect, test } from "@playwright/test";
import { fillLogin, PASSWORD, SIGNED_OUT, signIn } from "./support";

function totp(secret: string, shift = 0): string {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const step = Buffer.alloc(8);
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + shift));
  const digest = createHmac("sha1", key).update(step).digest();
  return String((digest.readUInt32BE(digest[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

test.use({ storageState: SIGNED_OUT });

test("two-step login is turned on, asked for and turned off", async ({ page }) => {
  await signIn(page, "twostep");
  await page.goto("/users");
  await page.getByRole("button", { name: "Ikki bosqichli kirish" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Joriy parol").fill(PASSWORD);
  await dialog.getByRole("button", { name: "Davom etish" }).click();
  await expect(dialog.locator("svg", { hasText: "Ilova uchun QR kod" })).toBeVisible();
  const secret = await dialog.getByTestId("mfa-secret").innerText();
  await dialog.getByLabel("Ilovadagi 6 xonali kod").fill(totp(secret));
  await dialog.getByRole("button", { name: "Yoqish" }).click();
  const codes = dialog.getByRole("list", { name: "Zaxira kodlar" }).getByRole("listitem");
  await expect(codes).toHaveCount(8);
  const [first, second] = await codes.allInnerTexts();

  await page.context().clearCookies();
  await page.goto("/login");
  await fillLogin(page, "twostep");
  await page.getByLabel("Ilovadagi kod").fill("000000");
  await page.getByRole("button", { name: "Kirish", exact: true }).click();
  await expect(page.getByText(/Kod noto'g'ri/)).toBeVisible();
  await page.getByLabel("Ilovadagi kod").fill(first);
  await page.getByRole("button", { name: "Kirish", exact: true }).click();
  await expect(page.getByRole("button", { name: "Hisob menyusi" })).toBeVisible();

  await page.goto("/users");
  await page.getByRole("button", { name: "Ikki bosqichli kirish: yoqilgan" }).click();
  await dialog.getByLabel("Joriy parol").fill(PASSWORD);
  await dialog.getByLabel("Ilovadagi kod yoki zaxira kod").fill(second);
  await dialog.getByRole("button", { name: "O'chirish", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Ikki bosqichli kirish", exact: true })).toBeVisible();
});
