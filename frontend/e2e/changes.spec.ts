import { expect, test } from "@playwright/test";
import { PASSWORD, SIGNED_OUT, openDevice, signIn } from "./support";

// Names differ on every run, for a backend that is still running from the last one.
const unique = () => Date.now().toString(36);

test("the header search also works on the page it leads to", async ({ page }) => {
  const search = page.getByPlaceholder("Qurilma, IP yoki MAC qidirish...");
  await page.goto("/devices?q=SW-VLAN");
  await expect(page.getByRole("link", { name: "SW-VLAN-01" })).toBeVisible();
  await search.fill("SW-CORE");
  await search.press("Enter");
  await expect(page.getByRole("link", { name: "SW-CORE-01" })).toBeVisible();
  await expect(page.getByRole("link", { name: "SW-VLAN-01" })).toHaveCount(0);

  for (const mac of ["02:00:5e:10:00:01", "02:00:5e:10:00:02"]) {
    await search.fill(mac);
    await search.press("Enter");
    await expect(page.getByPlaceholder("00e0-fc12-3456")).toHaveValue(mac);
  }
});

test("a new switch is added and can be found by its address", async ({ page }) => {
  const id = unique();
  const ip = `10.0.${Math.floor(Math.random() * 250)}.${1 + Math.floor(Math.random() * 250)}`;
  await page.goto("/devices");
  await page.getByRole("button", { name: "Qurilma qo'shish" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Hostname").fill(`SW-NEW-${id}`);
  await form.getByLabel("Boshqaruv IP").fill(ip);
  await form.getByLabel("CLI credential").selectOption({ label: "switch-ssh" });
  await form.getByRole("button", { name: "Saqlash" }).click();
  await expect(form).toHaveCount(0);

  await page.getByPlaceholder("Qurilma, IP yoki MAC qidirish...").fill(ip);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`/devices?q=${ip}`); // before that, the full list also shows it
  await expect(page.getByRole("link", { name: `SW-NEW-${id}` })).toBeVisible();
  await expect(page.getByRole("link", { name: "SW-CORE-01" })).toHaveCount(0);
});

test("required fields are red until they are filled in", async ({ page }) => {
  const border = (label: string) =>
    page.getByRole("dialog").getByLabel(label).evaluate((el) => getComputedStyle(el).boxShadow);
  const note = (label: string) =>
    page
      .getByRole("dialog")
      .locator("label", { hasText: label })
      .first()
      .evaluate((el) => getComputedStyle(el, "::after").content);
  await page.goto("/credentials");
  await page.getByRole("button", { name: "Credential", exact: true }).click();
  const form = page.getByRole("dialog");
  const save = form.getByRole("button", { name: "Saqlash" });
  expect(await note("Nomi")).toContain("To'ldirilishi shart");
  expect(await note("Tavsif")).toBe("none"); // optional
  const empty = await border("Nomi");
  await expect(save).toBeDisabled();
  await form.getByLabel("Nomi").fill("lab");
  expect(await note("Nomi")).toBe("none");
  expect(await border("Nomi")).not.toBe(empty);
  await form.getByLabel("Foydalanuvchi").fill("netops");
  await form.getByLabel("SSH private key (ixtiyoriy)").fill("key"); // replaces the password
  expect(await note("Parol")).toBe("none");
  await expect(save).toBeEnabled();
  await form.getByLabel("Tur").selectOption("snmp_v2c");
  expect(await note("Community")).toContain("To'ldirilishi shart");
  await expect(save).toBeDisabled();
});

test("a refused form names the wrong fields", async ({ page }) => {
  await page.goto("/devices");
  await page.getByRole("button", { name: "Qurilma qo'shish" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Hostname").fill("SW 1");
  await form.getByLabel("Boshqaruv IP").fill("192.0.2.300");
  await form.getByLabel("Uplink portlar").fill("uplink");
  await form.getByRole("button", { name: "Saqlash" }).click();
  await expect(page.getByText(/Hostname: noto'g'ri belgi bor/)).toBeVisible();
  await expect(page.getByText(/Boshqaruv IP: IP manzil noto'g'ri/)).toBeVisible();
  await expect(page.getByText(/Uplink portlar: port/)).toBeVisible();
  await expect(form).toBeVisible(); // what was typed is still there
});

test("a VLAN is previewed, created and deleted on the switch", async ({ page }) => {
  await openDevice(page, "SW-VLAN-01");
  await page.getByRole("tab", { name: "VLAN" }).click();
  const row = page.getByRole("row").filter({ has: page.getByRole("cell", { name: "345", exact: true }) });
  const dialog = page.getByRole("dialog");
  await expect(page.getByRole("cell", { name: "1", exact: true }).first()).toBeVisible();

  await page.getByRole("button", { name: "VLAN yaratish" }).click();
  await dialog.getByLabel("VLAN ID(lar)").fill("345");
  await dialog.getByRole("button", { name: "Preview (dry-run)" }).click();
  await expect(dialog.getByText(/vlan (batch )?345/).first()).toBeVisible();
  await expect(row).toHaveCount(0); // the preview changed nothing
  await dialog.getByRole("button", { name: "Qo'llash" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row).toBeVisible();

  await row.getByRole("button").last().click();
  await expect(dialog.getByText("undo vlan").first()).toBeVisible();
  await dialog.getByRole("button", { name: "Qo'llash" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row).toHaveCount(0);
});

test("the live terminal passes keys on as they are typed", async ({ page }) => {
  await openDevice(page, "SW-CORE-01");
  await page.getByRole("tab", { name: "Terminal" }).click();
  await expect(page.getByText("Ulangan", { exact: true })).toBeVisible();
  const screen = page.getByTestId("live-terminal").locator(".xterm-rows");
  await expect(screen).toContainText("<SW-CORE-01>");
  await page.keyboard.type("display clo"); // no Enter: the echo of the switch must already be there
  await expect(screen).toContainText("<SW-CORE-01>display clo");
  await page.keyboard.press("Backspace");
  await expect(screen).not.toContainText("display clo");
  await page.keyboard.type("ock");
  await page.keyboard.press("Enter");
  await expect(screen).toContainText(/display clock[^]*<SW-CORE-01>/);

  await page.getByRole("button", { name: "Uzish" }).click();
  await expect(page.getByText("Uzilgan", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Qayta ulanish" }).click();
  await expect(page.getByText("Ulangan", { exact: true })).toBeVisible();

  await page.goto("/audit");
  await expect(page.getByText("device.terminal.command").first()).toBeVisible();
});

test("the terminal shows the answer of the switch", async ({ page }) => {
  await openDevice(page, "SW-CORE-01");
  await page.getByRole("tab", { name: "Terminal" }).click();
  await page.getByRole("button", { name: "Tekshiruvli buyruqlar" }).click();
  await page.getByPlaceholder("display ...").fill("display version");
  await page.getByRole("button", { name: "Bajarish" }).click();
  await expect(page.getByText(/VRP \(R\) software/)).toBeVisible();
});

test("a dangerous command waits for a reason", async ({ page }) => {
  await openDevice(page, "SW-CORE-01");
  await page.getByRole("tab", { name: "Terminal" }).click();
  await page.getByRole("button", { name: "Tekshiruvli buyruqlar" }).click();
  await page.getByPlaceholder("display ...").fill("reboot");
  await page.getByRole("button", { name: "Bajarish" }).click();
  const run = page.getByRole("button", { name: "Tasdiqlash va bajarish" });
  await expect(run).toBeDisabled();
  await page.getByLabel("Audit sababi").fill("CHG-1");
  await expect(run).toBeEnabled();
  await page.getByRole("button", { name: "Bekor qilish" }).click();
  await expect(run).toHaveCount(0);
});

test("an acknowledged alert leaves the open list", async ({ page }) => {
  await page.goto("/alerts");
  const alert = page.getByRole("row").filter({ hasText: "SW-CORE-01: high cpu" });
  await alert.getByRole("button", { name: "Qabul qilish" }).click();
  await expect(alert).toHaveCount(0);
  await page.getByRole("button", { name: /Tasdiqlangan/ }).click();
  await expect(alert).toBeVisible();
});

test("a new user can sign in with the given role", async ({ page, browser }) => {
  const username = `operator-${unique()}`;
  await page.goto("/users");
  await page.getByRole("button", { name: "Foydalanuvchi", exact: true }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Foydalanuvchi nomi").fill(username);
  await form.getByLabel("Parol").fill(PASSWORD);
  await form.getByRole("combobox").selectOption("OPERATOR");
  await form.getByRole("button", { name: "Saqlash" }).click();
  await expect(page.getByRole("row").filter({ hasText: username })).toContainText("Operator");

  const other = await browser.newContext({ storageState: SIGNED_OUT });
  const theirs = await other.newPage();
  await signIn(theirs, username);
  await expect(theirs.getByRole("link", { name: "Foydalanuvchilar" })).toHaveCount(0);
  await other.close();
});
