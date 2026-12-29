import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";

async function ready(page) {
  await expect(page.locator("#status")).toHaveText("Generated", {
    timeout: 35000,
  });
  await expect(page.locator("#preview")).toHaveJSProperty("complete", true);
  await expect(page.locator("#stale")).toBeHidden();
}
async function download(page, label) {
  await page.locator("#export").click();
  const saved = page.waitForEvent("download");
  await page.getByRole("menuitem", { name: label, exact: true }).click();
  const file = await saved;
  return readFile(await file.path());
}
async function replace(page, source) {
  await page.locator("#code .cm-content").click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.insertText(source);
}
test("real generation, downloads, local rendering and error recovery", async ({
  page,
}) => {
  const requests = [];
  page.on("request", (req) => requests.push([req.method(), req.url()]));
  await page.goto("./");
  await ready(page);
  await expect(page.locator("#version")).toHaveText(/^c2puml [\d.]+$/);
  expect((await download(page, "SVG diagram")).toString()).toContain(
    "Motor_Init",
  );
  expect((await download(page, "PNG image")).toString("hex", 0, 8)).toBe(
    "89504e470d0a1a0a",
  );
  expect((await download(page, "PlantUML")).toString()).toContain(
    "TYPEDEF_MOTOR",
  );
  expect((await download(page, "Python script")).toString()).toContain(
    "Project.load",
  );
  expect(
    JSON.parse((await download(page, "Model JSON")).toString()).files,
  ).toBeTruthy();
  const before = await page.locator("#preview").getAttribute("src");
  await replace(page, "void New_Operation(void);");
  await expect(page.locator("#preview")).not.toHaveAttribute("src", before);
  await ready(page);
  await page.locator("[data-view=puml]").click();
  await expect(page.locator("#raw pre")).toContainText("New_Operation");
  await page.locator("[data-view=diagram]").click();
  const good = await page.locator("#preview").getAttribute("src");
  await page.locator('#tree [title="c2puml.yaml"]').click();
  await replace(page, "source_folders: [include, src]\nrender: ]\n");
  await expect(page.locator("#status")).toHaveText("Generation failed");
  await expect(page.locator("#preview")).toHaveAttribute("src", good);
  await expect(page.locator("#stale")).toBeVisible();
  await page.locator('#tree [title="src/main.c"]').click();
  await page.locator("#problems button").first().click();
  await expect(page.locator("#path")).toContainText("c2puml.yaml");
  await expect(page.locator("#position")).toHaveText("Ln 2, Col 9");
  await page.locator("#undo").click();
  await ready(page);
  for (const [method, url] of requests) {
    if (url.startsWith("blob:") || url.startsWith("data:")) continue;
    expect(method).toBe("GET");
    expect(new URL(url).origin).toBe(new URL(page.url()).origin);
    expect(url).not.toContain("New_Operation");
  }
});
test("all examples render and the template drives the preview", async ({
  page,
}) => {
  test.setTimeout(150000);
  await page.goto("./");
  await ready(page);
  await page.locator("#examples").click();
  const choices = page.locator(".examples button");
  const count = await choices.count();
  await expect(choices.filter({ hasText: "AUTOSAR Crypto Stack" })).toHaveCount(
    1,
  );
  for (let i = 1; i < count; i++) {
    if (i > 1) await page.locator("#examples").click();
    const choice = choices.nth(i);
    const title = await choice.locator("span").textContent();
    await choice.click();
    await expect(page.locator("#name")).toHaveText(title);
    await ready(page);
    if (title === "Template workshop") {
      await replace(
        page,
        '@startuml\nclass "{{ project_name }}" as Demo\n@enduml\n',
      );
      await page.locator("[data-view=puml]").click();
      await expect(page.locator("#raw pre")).toContainText(" as Demo");
      await ready(page);
    }
    if (title === "Layered firmware") {
      await page.locator("[data-view=puml]").click();
      const diagram = page.locator("#raw pre");
      const direct = "MAIN --> HEADER_SERVICE : <<include>>";
      const nested = "HEADER_SERVICE --> HEADER_SENSOR : <<include>>";
      await expect(diagram).toContainText(direct);
      await expect(diagram).not.toContainText("HEADER_SENSOR");
      await page.locator('#tree [title="c2puml.yaml"]').click();
      await page.locator("#formToggle").click();
      await page.getByLabel("Include depth").fill("2");
      await page.getByLabel("Include depth").blur();
      await expect(diagram).toContainText(nested);
      await expect(diagram).toContainText(direct);
      await ready(page);
    }
    if (title === "Many files")
      await expect(page.locator("#diagramList option")).toHaveCount(120);
  }
});
test.describe("touch diagnostics", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test("a YAML error opens at the offending character after Unicode", async ({ page }) => {
    await page.goto("./");
    await ready(page);
    await page.locator('button[data-pane="files"]').tap();
    await page.locator('#tree [title="c2puml.yaml"]').tap();
    await replace(page, 'source_folders: [include, src]\nrender: [é, "😀", }');
    await page.locator('button[data-pane="output"]').tap();
    const problem = page.locator("#problems button").first();
    await expect(problem).toContainText("c2puml.yaml:2:18  Invalid YAML");
    await expect(problem).not.toContainText("<unicode string>");
    await problem.tap();
    await expect(page.locator("#position")).toHaveText("Ln 2, Col 18");
    await page.keyboard.press("Delete");
    await expect(page.locator("#code .cm-content")).not.toContainText("}");
    await page.locator("#undo").tap();
    await page.locator("#undo").tap();
    await ready(page);
  });
});

test("phone layout keeps editor and preview operable", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("./");
  await page.locator('button[data-pane="output"]').click();
  await ready(page);
  await expect(page.locator("#preview")).toBeVisible();
  const zoom = await page.locator("#percent").textContent();
  await page.locator("#plus").click();
  await expect(page.locator("#percent")).not.toHaveText(zoom);
  await page.locator("#fit").click();
  await page.locator('button[data-pane="files"]').click();
  await page.locator('#tree [title="src/motor.c"]').click();
  await expect(page.locator("#code")).toBeVisible();
  expect(await page.evaluate(() => document.body.scrollWidth)).toBe(390);
});

test("warning overflow stays visible and navigable through recovery", async ({ page }) => {
  await page.goto("./");
  await ready(page);
  const missing = Array.from({ length: 51 }, (_, i) => `#include "lost${i}.h"\n`).join("");
  await replace(page, missing + "int start(void);");
  const panel = page.locator("#problems");
  await expect(page.locator("#status")).toHaveText("50+ warnings");
  await expect(panel.locator("small")).toContainText("More warnings omitted");
  await expect(panel.locator("button")).toHaveCount(50);
  await panel.locator("button").last().click();
  await expect(page.locator("#position")).toHaveText("Ln 50, Col 1");
  await replace(page, "int start(void);");
  await ready(page);
  await expect(panel).toBeHidden();
});

test("a preview limit keeps the new PlantUML available without blaming YAML", async ({ page }) => {
  await page.goto("./");
  await ready(page);
  await page.locator("#percent").click();
  await page.locator("#plus").click();
  await page.locator("[data-view=puml]").click();
  await page.locator("[data-view=diagram]").click();
  await expect(page.locator("#percent")).toHaveText("120%");
  const name = "LongName" + "W".repeat(1200);
  await replace(page, `void ${name}(void);`);
  await expect(page.locator("#status")).toHaveText("Preview unavailable");
  const problem = page.locator("#problems .error");
  await expect(problem).toContainText("8192 pixels");
  await expect(problem).not.toContainText("yaml");
  await expect(page.locator("#stale")).toBeVisible();
  await problem.click();
  await expect(page.locator("#raw pre")).toContainText(name);
  expect((await download(page, "PlantUML")).toString()).toContain(name);
  // Regenerate while the previous image is hidden behind the text view.
  const methods = Array.from({ length: 100 }, (_, i) => `void Read${i}(void);`);
  await replace(page, methods.join("\n"));
  await expect(page.locator("#raw pre")).toContainText("Read99");
  await ready(page);
  await expect(page.locator("#problems")).toBeHidden();
  await page.locator("[data-view=diagram]").click();
  const surface = await page.locator("#surface").boundingBox();
  await expect
    .poll(async () => (await page.locator("#preview").boundingBox()).height)
    .toBeLessThan(surface.height);
});
