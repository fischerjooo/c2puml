import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { parse } from "yaml";
import { expect, test } from "@playwright/test";
import { exportZip } from "../workspace/archive.js";

test.use({ viewport: { width: 1440, height: 900 } });
const tree = (page, path) =>
  page.locator("#tree").getByTitle(path, { exact: true });
const editor = (page) => page.locator("#code .cm-content");
const textFile = (name, text) => ({
  name,
  mimeType: "text/plain",
  buffer: Buffer.from(text),
});
const menu = (page, name) =>
  page.getByRole("menuitem", { name, exact: true }).click();
const dialog = (page) => page.getByRole("dialog");

async function submit(page, text, action = "Create") {
  const box = dialog(page);
  if (text !== null) await box.getByRole("textbox").fill(text);
  await box.getByRole("button", { name: action, exact: true }).click();
  await expect(box).toBeHidden();
}

async function newProject(page) {
  await page.locator("#project").click();
  await menu(page, "New project");
  await submit(page, "Actuator");
  await expect(page.locator("#empty")).toBeVisible();
  await expect(page.locator("#tree .file")).toHaveCount(0);
}

async function pick(page, files, action = "Add files or ZIP") {
  await page.locator("#import").click();
  const chooser = page.waitForEvent("filechooser");
  await menu(page, action);
  await (await chooser).setFiles(files);
}

async function drop(page, files) {
  await page.evaluate((input) => {
    const dataTransfer = new DataTransfer();
    for (const [name, text] of Object.entries(input))
      dataTransfer.items.add(new File([text], name));
    for (const type of ["dragenter", "dragover", "drop"]) {
      document.body.dispatchEvent(
        new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer }),
      );
    }
  }, files);
  await expect(page.locator("#drag")).toBeHidden();
}

async function edit(page, text) {
  await editor(page).click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.insertText(text);
  await expect(editor(page)).toContainText(text, { useInnerText: true });
}

test.beforeEach(async ({ page }) => {
  await page.goto("./");
  await expect(page.locator("#name")).toHaveText("Motor controller");
});

test("empty workspace accepts later edits, file picker and drop, then restores saved changes", async ({
  page,
}) => {
  await newProject(page);
  await page.locator("#firstFile").click();
  await submit(page, "src/main.c");
  const source = '#include "valve.h"\nvoid open_valve(void) {}';
  await edit(page, source);
  await pick(page, [
    textFile("valve.h", "void open_valve(void);"),
    textFile("c2puml.yaml", "source_folders: [.]\n"),
  ]);
  await expect(tree(page, "valve.h")).toBeVisible();
  await expect(tree(page, "c2puml.yaml")).toBeVisible();
  await drop(page, {
    "types.h": "typedef unsigned int rpm_t;",
    "style.j2": "{{ project_name }}",
  });
  await expect(tree(page, "style.j2")).toBeVisible();
  await expect(editor(page)).toContainText("rpm_t");
  await drop(page, {
    "types.h": "typedef long rpm_t;",
    "new.h": "void extra(void);",
  });
  await expect(dialog(page)).toContainText("types.h");
  await submit(page, null, "Cancel");
  await expect(tree(page, "new.h")).toHaveCount(0);
  await expect(editor(page)).toContainText("unsigned int");
  await pick(page, [textFile("types.h", "typedef long rpm_t;")]);
  await submit(page, null, "Replace");
  await expect(editor(page)).toContainText("typedef long rpm_t;");
  await page.locator("#root").selectOption("src/main.c");
  await tree(page, "src").click({ button: "right" });
  await menu(page, "Rename or move");
  await submit(page, "firmware/src", "Save");
  await expect(page.locator("#root")).toHaveValue("firmware/src/main.c");
  await tree(page, "firmware/src/main.c").click();
  await expect(editor(page)).toContainText(source, { useInnerText: true });
  await page.locator("#editorMenu").click();
  await menu(page, "Duplicate");
  await submit(page, "backup/main_copy.c", "Duplicate");
  await edit(page, "void backup(void) {}");
  await expect(page.locator("#saved")).toHaveText("Saved locally");
  await page.reload();
  await expect(page.locator("#name")).toHaveText("Actuator");
  await expect(page.locator("#root")).toHaveValue("firmware/src/main.c");
  await expect(editor(page)).toContainText("void backup(void) {}");
  await tree(page, "firmware/src/main.c").click();
  await expect(editor(page)).toContainText(source, { useInnerText: true });
  await tree(page, "types.h").click();
  await expect(editor(page)).toContainText("typedef long rpm_t;");
});

test("standalone transformation file works with one header and no project config", async ({
  page,
}) => {
  await newProject(page);
  await drop(page, {
    "pump.h": "void Pump_Start(void);\nvoid internal_tick(void);",
    "transformations.yaml":
      "transformations:\n  remove: {functions: ['^internal_']}\ntransformations_2:\n  rename: {functions: {'^Pump_': ''}}\n",
  });
  await expect(page.locator("#status")).toHaveText("Generated", {
    timeout: 35000,
  });
  const generated = page.locator("#raw pre");
  await page.locator("[data-view=model]").click();
  await page.locator("#live").click();
  const text = await generated.evaluateHandle((pre) => pre.firstChild);
  await tree(page, "pump.h").click();
  await edit(
    page,
    "void Pump_Start(void);\nvoid internal_tick(void);\nvoid Pump_Stop(void);",
  );
  await expect(page.locator("#stale")).toBeVisible();
  expect(await text.evaluate((node) => node.isConnected)).toBe(true);
  await page.locator("#live").click();
  await expect(generated).toContainText("Stop");
  await page.locator("[data-view=puml]").click();
  await expect(generated).toContainText("Start(");
  await expect(generated).not.toContainText(/Pump_Start|internal_tick/);
  await page.locator("#configure").click();
  const rules = dialog(page).getByLabel("Transformation file");
  await expect(
    dialog(page).getByRole("combobox", { name: "Configuration", exact: true }),
  ).toHaveValue("");
  await expect(rules).toHaveValue("transformations.yaml");
  await rules.selectOption("");
  await submit(page, null, "Apply");
  await expect(generated).toContainText("internal_tick");
  await tree(page, "transformations.yaml").click({ button: "right" });
  await menu(page, "Use transformations");
  await tree(page, "transformations.yaml").click({ button: "right" });
  await menu(page, "Rename or move");
  await submit(page, "rules/view.yml", "Save");
  await expect(page.locator("#saved")).toHaveText("Saved locally");
  await page.reload();
  await expect(page.locator("#status")).toHaveText("Generated", {
    timeout: 35000,
  });
  await page.locator("[data-view=usage]").click();
  await expect(generated).toContainText("--transform './rules/view.yml'");
  await expect(generated).toContainText('transformations="rules/view.yml"');
  await page.locator("[data-view=puml]").click();
  await tree(page, "rules").click({ button: "right" });
  await menu(page, "Delete");
  await submit(page, null, "Delete");
  await expect(generated).toContainText("Pump_Start");
  await expect(generated).toContainText("internal_tick");
  await page.locator("#add").click();
  await dialog(page).getByLabel("Start with").selectOption("transformations");
  await submit(page, "rules.json");
  await expect(page.locator("#formToggle")).toBeHidden();
  await expect(generated).not.toContainText("internal_tick");
  await expect(generated).toContainText("Pump_Start");
});

test("folder input and ZIP round trip preserve nested paths and independent local projects", async ({
  page,
}, info) => {
  await newProject(page);
  const dir = info.outputPath("firmware");
  await mkdir(join(dir, "include"), { recursive: true });
  await writeFile(join(dir, "include", "motor.h"), "void start(void);");
  await writeFile(join(dir, "sensor.h"), "void sample(void);");
  await writeFile(join(dir, "layout.puml.j2"), "@startuml\n@enduml\n");
  await pick(page, dir, "Add folder");
  await expect(tree(page, "firmware/include/motor.h")).toBeVisible();
  await page.locator("#mkdir").click();
  await submit(page, "firmware/empty");
  const diagram = page.locator("#diagramList");
  await diagram.selectOption("sensor.puml");
  await page.locator("#export").click();
  const pending = page.waitForEvent("download");
  await menu(page, "Project ZIP");
  const archive = await pending;
  expect(archive.suggestedFilename()).toBe("Actuator.zip");
  await pick(
    page,
    [
      {
        name: "Restored.zip",
        mimeType: "application/zip",
        buffer: await readFile(await archive.path()),
      },
    ],
    "Import as new project",
  );
  await expect(page.locator("#name")).toHaveText("Restored");
  await expect(diagram).toHaveValue("sensor.puml", { timeout: 35000 });
  await page.locator("[data-view=puml]").click();
  await expect(page.locator("#raw pre")).toContainText("sample()");
  await expect(tree(page, "firmware/empty")).toBeVisible();
  await expect(tree(page, "firmware/layout.puml.j2")).toBeVisible();
  const sensor = await tree(page, "firmware/sensor.h").elementHandle();
  await tree(page, "firmware/include/motor.h").click();
  await expect(editor(page)).toContainText("void start(void);");
  expect(await sensor.evaluate((node) => node.isConnected)).toBe(true);
  await sensor.click();
  await tree(page, "firmware/include").click();
  await page.locator('#tabs [title="firmware/include/motor.h"]').click();
  await expect(page.locator("#tree .selected .file")).toHaveAttribute(
    "title",
    "firmware/include/motor.h",
  );
  await tree(page, "firmware/include").click({ button: "right" });
  await menu(page, "Delete");
  await submit(page, null, "Delete");
  await expect(tree(page, "firmware/include/motor.h")).toHaveCount(0);
  await page.locator("#project").click();
  await menu(page, "Open saved project");
  await dialog(page)
    .getByRole("button", { name: /^Actuator/ })
    .click();
  await expect(page.locator("#name")).toHaveText("Actuator");
  await expect(tree(page, "firmware/include/motor.h")).toBeVisible();
  await pick(page, [textFile("bad.zip", "broken")]);
  await expect(page.locator("#notice")).toContainText("Cannot import bad.zip");
  await expect(tree(page, "firmware/include/motor.h")).toBeVisible();
});

test("configuration form preserves inherited base settings through multiple profile edits", async ({
  page,
}) => {
  await page.locator("#examples").click();
  await dialog(page)
    .getByRole("button", { name: /Time-stamped data/ })
    .click();
  await tree(page, "telemetry.yaml").click();
  await page.locator("#formToggle").click();
  await expect(page.locator("#form")).toContainText("timestamped");
  await page.getByLabel("Include depth").fill("3");
  await page.getByLabel("WITH_TIME").uncheck();
  await page.getByRole("combobox", { name: "Scope" }).selectOption("project");
  await page.locator("#formToggle").click();
  // Read the complete document via a download, even for a virtualized editor.
  await page.locator("#editorMenu").click();
  const pending = page.waitForEvent("download");
  await menu(page, "Download file");
  const file = await pending;
  const yaml = parse(await readFile(await file.path(), "utf8"));
  expect(yaml.render.scope).toBeUndefined();
  expect(yaml.profiles.timestamped).toMatchObject({
    include_depth: 3,
    defines: { WITH_TIME: false },
    render: { scope: "project", filename: "packet-time.puml" },
  });
});

test("a nested dependency cannot select its build before the project config", async ({ page }) => {
  await newProject(page);
  const zip = await exportZip({
    folders: [],
    files: {
      "firmware/vendor/c2puml.yaml": "source_folders: [.]",
      "firmware/vendor/lib.c": "void Library(void) {}",
      "firmware/c2puml.yaml": "source_folders: [src]\ndefines: {FEATURE: true}",
      "firmware/src/app.c": "#if FEATURE\nvoid App(void) {}\n#endif",
    },
  });
  await pick(page, [{
    name: "firmware.zip",
    mimeType: "application/zip",
    buffer: Buffer.from(await zip.arrayBuffer()),
  }]);
  await page.locator("[data-view=puml]").click();
  await expect(page.locator("#raw pre")).toContainText("App()");
  await expect(page.locator("#diagramList")).toHaveValue("app.puml");
});
