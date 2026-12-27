import { readFile } from "node:fs/promises";
import { test, expect } from "@playwright/test";

test("mobile shows the editor build and the running Python package", async ({
  page,
}) => {
  const requests = [];
  page.on("request", (r) => requests.push(new URL(r.url())));
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("./?example=autosar");
  const release = JSON.parse(await readFile("dist/version.json", "utf8"));
  const packageInfo = JSON.parse(await readFile("package.json", "utf8"));
  expect(release.version).toBe(packageInfo.version);
  expect(release.build).toMatch(/^[a-f0-9]{12}$/);
  await expect(page.locator("#studioVersion")).toHaveText(
    "Studio " + release.version,
  );
  await expect(page.locator("#status")).toHaveText("Generated", {
    timeout: 35000,
  });
  await expect(page.locator("#version")).toHaveText(/^c2puml [0-9.]+$/);
  for (const width of [320, 360, 390, 768, 820, 1024, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    for (const id of ["#studioVersion", "#version", "#status"])
      await expect(page.locator(id)).toBeInViewport({ ratio: 1 });
  }
  await page.setViewportSize({ width: 360, height: 800 });
  await page.locator("#versions").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Build " + release.build);
  await expect(dialog).toContainText("latest Studio build");
  for (const asset of [
    "app.js",
    "app.css",
    "runtime/worker.js",
    "runtime/c2puml.zip",
    "runtime/studio.py",
    "diagram/worker.js",
  ]) {
    expect(
      requests.some(
        (r) =>
          r.pathname.endsWith("/" + asset) &&
          r.searchParams.get("v") === release.build,
      ),
      asset,
    ).toBe(true);
  }
});

test("updating an example saves the current edits and keeps its history entry", async ({
  page,
}) => {
  const build = "123456789abc";
  await page.route("**/version.json?*", (route) =>
    route.fulfill({ json: { version: "2.0.0", build } }),
  );
  await page.goto("./?example=autosar&profile=types");
  const versions = page.locator("#versions");
  await expect(versions).toHaveClass(/available/);
  const localId = await page.evaluate(() => history.state.studioExample);
  const editor = page.locator("#code .cm-content");
  await editor.click();
  await page.keyboard.press("ControlOrMeta+Home");
  await page.keyboard.insertText("// Edits before the update\n");
  await versions.click();
  await page.getByRole("button", { name: "Save and update" }).click();
  await page.waitForURL(/build=123456789abc/);
  await page.waitForLoadState("domcontentloaded");
  await expect(page.locator("#profile")).toHaveValue("types");
  await expect(editor).toContainText("Edits before the update");
  expect(await page.evaluate(() => history.state.studioExample)).toBe(localId);
});
