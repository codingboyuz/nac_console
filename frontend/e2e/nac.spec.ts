import { expect, test, type APIRequestContext } from "@playwright/test";
import { API, waitForLive } from "./support";

const SWITCH = "SW-NAC-01";

async function plug(request: APIRequestContext, port: number, device: { mac: string; ip?: string; hostname?: string; vendor_class?: string }) {
  expect((await request.post(`${API}/test/switches/${SWITCH}/ports/${port}/devices`, { data: device })).ok()).toBe(true);
}

async function unplug(request: APIRequestContext, port: number) {
  expect((await request.put(`${API}/test/switches/${SWITCH}/ports/${port}`, { data: { up: false } })).ok()).toBe(true);
}

test("a new device appears by itself, is found by 4 digits and added to NAC", async ({ page, request }) => {
  await page.goto("/nac/devices");
  await waitForLive(page);
  await page.getByRole("tab", { name: /Yangi ulanganlar/ }).click();
  await plug(request, 3, { mac: "50:00:00:0a:3a:7f", ip: "192.0.2.77", hostname: "PC-BUXGALTER", vendor_class: "MSFT 5.0" });
  await plug(request, 5, { mac: "50:00:00:0b:10:02" });
  const row = page.getByRole("row", { name: /50:00:00:0a:3a:7f/ });
  await expect(row).toBeVisible();
  await expect(row.getByRole("img", { name: /Windows/ })).toBeVisible();

  // Nothing is chosen until something is searched for.
  await page.getByRole("button", { name: "Qo'shish", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Tanlangan: 0")).toBeVisible();
  await dialog.getByLabel(/MAC manzil yoki/).fill("3a7f");
  await expect(dialog.getByText("Tanlangan: 1")).toBeVisible();
  await expect(dialog.getByText("PC-BUXGALTER")).toBeVisible();
  await dialog.getByLabel("VLAN", { exact: true }).fill("30");
  await dialog.getByRole("button", { name: "NAC'ga qo'shish" }).click();

  await expect(page.getByText("1 ta qurilma NAC'ga qo'shildi")).toBeVisible();
  await expect(row).toHaveCount(0); // gone from the temporary list
  await page.getByRole("tab", { name: "NAC'dagilar" }).click();
  await expect(row).toContainText("30");
});

test("a wildcard adds every matching device, and later ones by a rule", async ({ page, request }) => {
  await plug(request, 7, { mac: "52:11:00:00:00:01" });
  await plug(request, 9, { mac: "52:11:00:00:00:02" });
  await page.goto("/nac/devices");
  await waitForLive(page);
  await page.getByRole("button", { name: "Qo'shish", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(/MAC manzil yoki/).fill("5211*");
  await expect(dialog.getByText("Tanlangan: 2")).toBeVisible();
  await dialog.getByLabel("VLAN", { exact: true }).fill("10");
  await dialog.getByLabel(/Keyin ulanadigan/).check();
  await dialog.getByRole("button", { name: "NAC'ga qo'shish" }).click();
  await expect(page.getByText(/2 ta qurilma NAC'ga qo'shildi, qoida yaratildi/)).toBeVisible();
  await plug(request, 11, { mac: "52:11:00:00:00:03" });
  await expect(page.getByRole("row", { name: /52:11:00:00:00:03/ })).toBeVisible();
});

test("an unplugged device leaves the temporary list at once", async ({ page, request }) => {
  await plug(request, 13, { mac: "54:22:00:00:00:01" });
  await page.goto("/nac/devices");
  await waitForLive(page);
  await page.getByRole("tab", { name: /Yangi ulanganlar/ }).click();
  const row = page.getByRole("row", { name: /54:22:00:00:00:01/ });
  await expect(row).toBeVisible();
  await unplug(request, 13);
  await expect(row).toHaveCount(0);
});

test("NAC is set up for a switch", async ({ page }) => {
  await page.goto("/nac/devices");
  await page.getByRole("tab", { name: "Switchlar" }).click();
  const row = page.getByRole("row", { name: new RegExp(SWITCH) });
  await row.getByRole("button", { name: "Sozlash" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Bu switchda NAC ishlasin").check();
  await dialog.getByLabel(/Izolyatsiya VLAN/).fill("999");
  await expect(dialog.getByText(/Router, server/)).toBeVisible();
  await dialog.getByLabel("Gi0/0/2", { exact: true }).check();
  await dialog.getByRole("button", { name: "Saqlash" }).click();
  await expect(row).toContainText("Yoqilgan");
  await expect(row).toContainText("999");
});

test("switch ports show what is connected, in groups", async ({ page, request }) => {
  await plug(request, 15, { mac: "56:33:00:00:00:01", hostname: "PC-QABUL", vendor_class: "MSFT 5.0" });
  await plug(request, 17, { mac: "56:33:00:00:00:02" });
  await page.goto("/switch-ports");
  await page.getByRole("button", { name: "Guruh yaratish" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Guruh nomi").fill("1-qavat");
  await dialog.getByLabel(new RegExp(SWITCH)).check();
  await dialog.getByRole("button", { name: "Saqlash" }).click();
  await expect(page.getByRole("button", { name: "1-qavat" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("link", { name: "SW-CORE-01" })).toHaveCount(0);

  const windows = page.getByRole("button", { name: /^GigabitEthernet0\/0\/15:/ });
  await expect(windows.getByRole("img", { name: /Windows/ })).toBeVisible();
  const unknown = page.getByRole("button", { name: /^GigabitEthernet0\/0\/17:/ });
  await expect(unknown.getByRole("img", { name: "Noma'lum qurilma" })).toBeVisible();

  await windows.click();
  await expect(page.getByRole("dialog")).toContainText("56:33:00:00:00:01");
  await page.getByRole("dialog").getByRole("link", { name: "NAC'ga qo'shish" }).click();
  await expect(page.getByLabel(/MAC manzil yoki/)).toHaveValue("56:33:00:00:00:01");
});

test("the journal tells who added a device", async ({ page, request }) => {
  await plug(request, 19, { mac: "58:44:00:00:00:01" });
  await page.goto("/nac/devices?add=58:44:00:00:00:01");
  await page.getByLabel("VLAN", { exact: true }).fill("20");
  await page.getByRole("dialog").getByRole("button", { name: "NAC'ga qo'shish" }).click();
  await expect(page.getByText("1 ta qurilma NAC'ga qo'shildi")).toBeVisible();
  await page.goto("/nac/journal");
  const row = page.getByRole("row", { name: /58:44:00:00:00:01/ }).first();
  await expect(row).toContainText("admin");
  await expect(row).toContainText("VLAN 20");
});
