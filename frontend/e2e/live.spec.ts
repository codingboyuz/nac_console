import { expect, test } from "@playwright/test";
import { openDevice, setPort, setReachable, waitForLive } from "./support";

const SWITCH = "SW-LIVE-01";

test.afterEach(async ({ request }) => {
  await setReachable(request, SWITCH, true);
  await setPort(request, SWITCH, 1, false);
});

test("an outage and the recovery appear on the dashboard without a reload", async ({ page, request }) => {
  await page.goto("/");
  await waitForLive(page);
  const headline = page.getByRole("heading", { level: 1 });
  await expect(headline).toHaveText(/ishlayapti$/);
  await page.evaluate(() => Object.assign(window, { notReloaded: true }));

  // Shorter than the page's own refetch interval, so only the live connection can pass this.
  await setReachable(request, SWITCH, false);
  await expect(headline).toHaveText("1 ta switch bilan aloqa yo'q", { timeout: 10_000 });
  await expect(page.getByText(`Huawei ${SWITCH} is unreachable`).first()).toBeVisible();

  await setReachable(request, SWITCH, true);
  await expect(headline).toHaveText(/ishlayapti$/, { timeout: 10_000 });
  await expect(page.getByText(`Tiklandi: Huawei ${SWITCH} is unreachable`)).toBeVisible();
  expect(await page.evaluate(() => "notReloaded" in window)).toBe(true);
});

test("a port that comes up lights its LED on the panel", async ({ page, request }) => {
  await openDevice(page, SWITCH);
  await waitForLive(page);
  const port = page.getByRole("button", { name: /^GigabitEthernet0\/0\/1:/ });
  await expect(port).toHaveAttribute("data-state", "down");
  await setPort(request, SWITCH, 1, true);
  await expect(port).toHaveAttribute("data-state", "up");
  await expect(port).toHaveAccessibleName(/ulangan/);
});
