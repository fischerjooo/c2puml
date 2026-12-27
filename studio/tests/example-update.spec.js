import { test, expect } from "@playwright/test";

const link = "./?example=autosar";
const oldTemplate = "templates/sequence.puml.j2";

// Simulate a workspace saved before the bundled examples tracked revisions.
async function seedOldCopy(
  page,
  { keepTemplate = true, imported = false } = {},
) {
  await page.goto(link);
  await expect(page.locator("#saved")).toHaveText("Saved locally");
  return page.evaluate(
    async ({ keepTemplate, imported, oldTemplate }) => {
      const id = history.state.studioExample;
      const db = await new Promise((resolve, reject) => {
        const open = indexedDB.open("c2puml-studio");
        open.onsuccess = () => resolve(open.result);
        open.onerror = () => reject(open.error);
      });
      await new Promise((resolve, reject) => {
        const tx = db.transaction("projects", "readwrite");
        tx.oncomplete = resolve;
        tx.onabort = () => reject(tx.error);
        const store = tx.objectStore("projects");
        const read = store.get(id);
        read.onsuccess = () => {
          const copy = read.result;
          delete copy.exampleRevision;
          if (imported) delete copy.example;
          copy.files[copy.active] = "// My changes\n" + copy.files[copy.active];
          copy.files[copy.config] +=
            "\n  sequence:\n    render:\n      filename: saved.puml\n";
          copy.profile = "sequence";
          if (keepTemplate) copy.files[oldTemplate] = "My custom template";
          store.put(copy);
        };
      });
      db.close();
      history.replaceState(
        history.state,
        "",
        "?example=autosar&profile=sequence",
      );
      return id;
    },
    { keepTemplate, imported, oldTemplate },
  );
}

test("a legacy AUTOSAR link opens an updated copy without overwriting edits", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const oldId = await seedOldCopy(page);
  await page.reload();
  const open = page.getByRole("button", { name: "Open updated example" });
  await expect(open).toBeFocused();
  await open.click();
  await expect(page.locator("#name")).toHaveText(
    "AUTOSAR Crypto Stack (updated)",
  );
  await expect(page.locator("#profile")).toHaveValue("architecture");
  await expect(page.locator('#profile option[value="sequence"]')).toHaveCount(
    0,
  );
  await expect(page.locator("#status")).toHaveText("Generated", {
    timeout: 35000,
  });
  await expect(page.locator("#preview")).toBeVisible();
  expect(await page.evaluate(() => history.state.studioExample)).not.toBe(
    oldId,
  );
  await page.locator("#project").click();
  await page.getByRole("menuitem", { name: "Open saved project" }).click();
  await expect(page.locator(".projects .recent")).toHaveCount(2);
  await page
    .locator(".projects .recent")
    .last()
    .getByRole("button")
    .first()
    .click();
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(page.locator("#profile")).toHaveValue("sequence");
  await expect(page.locator("#code .cm-content")).toContainText("My changes");
  await page.locator('[data-pane="files"]').click();
  await page.locator(`#tree [title="${oldTemplate}"]`).click();
  await expect(page.locator("#code .cm-content")).toContainText(
    "My custom template",
  );
  expect(await page.evaluate(() => history.state.studioExample)).toBe(oldId);
});

test("keeping the last saved example dismisses its update for the session", async ({
  page,
}) => {
  await seedOldCopy(page, { keepTemplate: false });
  await page.goto("./");
  await page.getByRole("button", { name: "Keep saved copy" }).click();
  await expect(page.locator("#profile")).toHaveValue("sequence");
  await expect(page.locator("#saved")).toHaveText("Saved locally");
  await page.reload();
  await expect(page.locator("#code .cm-content")).toContainText("My changes");
  await expect(page.getByRole("dialog")).toBeHidden();
});

test("a user project with the same files does not trigger a bundle update", async ({
  page,
}) => {
  await seedOldCopy(page, { imported: true });
  await page.goto("./");
  await expect(page.locator("#profile")).toHaveValue("sequence");
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(page).not.toHaveURL(/example=autosar/);
});
