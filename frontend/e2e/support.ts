import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const API = "http://127.0.0.1:8100";
export const CONSOLE = "http://127.0.0.1:3100";
export const SESSION = "e2e/.auth/admin.json";
export const PASSWORD = "Test!Passw0rd1"; // the same in backend/tests/browser_server.py
export const SIGNED_OUT = { cookies: [], origins: [] };

export async function fillLogin(page: Page, username: string, password = PASSWORD) {
  await page.getByLabel("Foydalanuvchi nomi").fill(username);
  await page.getByLabel("Parol").fill(password);
  await page.getByRole("button", { name: "Kirish" }).click();
}

export async function signIn(page: Page, username: string, password = PASSWORD) {
  await page.goto("/login");
  await fillLogin(page, username, password);
  await expect(page.getByRole("button", { name: "Hisob menyusi" })).toBeVisible();
}

export async function openDevice(page: Page, hostname: string) {
  await page.goto("/devices");
  await page.getByRole("link", { name: hostname }).click();
  await expect(page.getByRole("heading", { level: 1, name: hostname })).toBeVisible();
}

/** The live connection is up; what happens from now on must appear without a reload. */
export async function waitForLive(page: Page) {
  await expect(page.getByTitle("O'zgarishlar darhol ko'rinadi")).toBeVisible();
}

export async function setReachable(request: APIRequestContext, hostname: string, reachable: boolean) {
  expect((await request.put(`${API}/test/switches/${hostname}`, { data: { reachable } })).ok()).toBe(true);
}

export async function setPort(request: APIRequestContext, hostname: string, port: number, up: boolean) {
  expect((await request.put(`${API}/test/switches/${hostname}/ports/${port}`, { data: { up } })).ok()).toBe(true);
}
