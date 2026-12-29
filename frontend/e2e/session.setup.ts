import { test } from "@playwright/test";
import { SESSION, signIn } from "./support";

test("sign in as administrator", async ({ page }) => {
  await signIn(page, "admin");
  await page.context().storageState({ path: SESSION });
});
