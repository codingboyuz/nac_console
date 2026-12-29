import { expect, test } from "@playwright/test";

test("the map joins switches and opens a node", async ({ page }) => {
  await page.goto("/topology");
  const map = page.getByRole("group", { name: "Tarmoq xaritasi" });
  // Other tests may have added switches: look for the seeded ones only.
  for (const name of ["SW-CORE-01", "SW-LIVE-01", "SW-VLAN-01", "SW-NAC-01", "R1-EDGE"]) {
    await expect(map.getByRole("button", { name })).toBeVisible();
  }
  await expect(page.getByRole("row", { name: /SW-LIVE-01.*SW-CORE-01/ })).toContainText("Ulangan");
  await page.getByLabel(/Begona qurilmalar/).uncheck();
  await expect(map.getByRole("button", { name: "R1-EDGE" })).toHaveCount(0);

  const node = map.getByRole("button", { name: "SW-NAC-01" });
  await node.click();
  await expect(page.getByRole("dialog")).toContainText("192.0.2.13");
  await page.keyboard.press("Escape");

  // A moved switch stays where it was put.
  const before = (await node.boundingBox())!;
  await page.mouse.move(before.x + 40, before.y + 20);
  await page.mouse.down();
  await page.mouse.move(before.x + 40, before.y + 90, { steps: 4 });
  await page.mouse.up();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.reload();
  await expect(node).toBeVisible();
  expect((await node.boundingBox())!.y).toBeGreaterThan(before.y + 40);
});
