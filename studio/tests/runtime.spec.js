import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

const text = (path) =>
  readFile(new URL("../../" + path, import.meta.url), "utf8");

test.beforeEach(async ({ page }) => {
  await page.goto("./");
  await page.evaluate(() => {
    const worker = new Worker("runtime/worker.js", { type: "module" });
    let count = 0;
    window.generateProject = (snapshot) =>
      new Promise((resolve, reject) => {
        const id = ++count;
        worker.onerror = (error) => reject(new Error(error.message));
        worker.onmessage = ({ data }) => {
          if (data.id !== id) reject(new Error("Mismatched generation"));
          else resolve(data);
        };
        worker.postMessage({ ...snapshot, id });
      });
  });
});

const generate = (page, request) =>
  page.evaluate((snapshot) => window.generateProject(snapshot), request);

test("browser wheel matches every native CLI golden byte for byte", async ({
  page,
}) => {
  const files = {};
  for (const path of [
    "src/pump.c",
    "src/pump.h",
    "src/monitor.c",
    "c2puml.yaml",
    "architecture.puml.j2",
    "telemetry/packet.h",
    "telemetry.yaml",
  ]) {
    files[path] = await text("examples/controller/" + path);
  }
  for (const [config, profile, name] of [
    ["c2puml.yaml", "api", "pump-api.puml"],
    ["c2puml.yaml", "architecture", "system.puml"],
    ["telemetry.yaml", "", "packet.puml"],
    ["telemetry.yaml", "timestamped", "packet-time.puml"],
  ]) {
    const output = await generate(page, { files, config, profile });
    expect(output.error).toBeUndefined();
    expect(output.version).toMatch(/^\d+\.\d+\.\d+/);
    expect(output.diagrams).toEqual({
      [name]: await text("tests/golden/" + name),
    });
    expect(output.diagnostics).toEqual([]);
  }
});

test("reports editable diagnostics then recovers in the same worker", async ({
  page,
}) => {
  const config = "c2puml.yaml";
  const template = "style.j2";
  const source = { "motor.h": "typedef struct { int speed; } Motor;" };
  const broken = await generate(page, {
    files: { "motor.h": "int valid;\ntypedef struct { int speed;" },
  });
  expect(broken.diagnostics).toContainEqual(
    expect.objectContaining({ severity: "warning", path: "motor.h", line: 2 }),
  );
  const includes = {
    config,
    files: {
      [config]: "source_folders: [src]\ndefines: {USE_MOTOR: 1}",
      "include/driver.h": "void start(void);",
      "src/motor.c": `#include <stdio.h>
#if !USE_MOTOR
#include "missing.h"
#endif
#include "missing.h"
#include "missing.h"
#include "stdio.h"
#include "driver.h"
`,
    },
  };
  const unresolved = await generate(page, includes);
  expect(unresolved.diagnostics).toEqual([
    {
      severity: "warning",
      path: "src/motor.c",
      line: 5,
      message: "missing.h not found in project. Import it if your compiler does not supply it.",
    },
    {
      severity: "warning",
      path: "src/motor.c",
      line: 7,
      message: "stdio.h not found in project. Import it if your compiler does not supply it.",
    },
    {
      severity: "warning",
      path: "src/motor.c",
      line: 8,
      message: "driver.h not in model. Check source folders and filters.",
    },
  ]);
  includes.files[config] = "source_folders: [src, include]\ndefines: {USE_MOTOR: 1}";
  includes.files["src/missing.h"] = "void ready(void);";
  includes.files["src/stdio.h"] = "void local_print(void);";
  const resolved = await generate(page, includes);
  expect(resolved.diagnostics).toEqual([]);
  expect(resolved.diagrams["motor.puml"]).toContain("local_print");
  // Only wheels supporting two-step stringification record this include.
  const macro = await generate(page, {
    config,
    files: {
      [config]: "source_folders: [.]\ndefines: {}",
      "app.c": `#define RAW(x) #x
#define STR(x) RAW(x)
#define CONFIG board.h
#if 0
#include STR(CONFIG)
#endif
#include STR(CONFIG)
int run(void) { return 1; }
`,
    },
  });
  const headers = macro.model.files["app.c"].includes;
  expect(macro.diagnostics).toEqual(
    headers.map((name) =>
      expect.objectContaining({
        path: "app.c",
        line: 7,
        message: expect.stringContaining(name),
      }),
    ),
  );
  const duplicate = await generate(page, {
    config,
    root: "app/api.h",
    files: {
      [config]: "source_folders: [app, vendor]",
      "app/api.h": "void run(void);",
      "vendor/api.h": "void init(void);",
    },
  });
  expect(duplicate.diagnostics[0]).toMatchObject({
    severity: "error",
    path: config,
    message: expect.stringMatching(/common parent.*roots apply after parsing/),
  });
  const board = {
    config,
    files: {
      [config]: "source_folders: [.]\ndefines: {}\nfile_filters: {exclude: ['^board/']}",
      "src/app.c": '#if OFF\n#include "../board/api.h"\n#endif\n#include "../board/api.h"\n',
      "board/api.h": "void run(void);",
      "vendor/api.h": "void init(void);",
    },
  };
  const conflict = await generate(page, board);
  expect(conflict.diagnostics).toEqual([
    {
      severity: "warning",
      path: "src/app.c",
      line: 4,
      message: expect.stringMatching(/vendor.*board.*filters/),
    },
  ]);
  board.files[config] = board.files[config].replace("^board/", "^vendor/");
  expect((await generate(page, board)).diagnostics).toEqual([]);
  board.files["src/app.c"] = "#include <../vendor/api.h>";
  expect((await generate(page, board)).diagnostics).toEqual([]);
  const yaml = await generate(page, {
    files: { ...source, [config]: "source_folders: [.]\nrender: ]" },
    config,
  });
  expect(yaml).not.toHaveProperty("model");
  expect(yaml.diagnostics[0]).toMatchObject({
    severity: "error",
    path: config,
    line: 2,
    column: 9,
  });
  for (const [file, text, column] of [
    [config, "render:\n  roots: ]", 10],
    [config, "render:\n\troots: []", 1],
    ["config.json", '{\n  "render": ]}', 13],
  ]) {
    const result = await generate(page, {
      files: { ...source, [file]: text },
      config: file,
    });
    expect(result.diagnostics[0]).toMatchObject({ path: file, line: 2, column });
  }
  const nested = await generate(page, {
    files: {
      ...source,
      [config]: "extends: base.yaml",
      "base.yaml": "render: [very-long-header.h, }",
      "very-long-header.h": "",
    },
    config,
  });
  expect(nested.diagnostics[0]).toMatchObject({ path: "base.yaml", line: 1 });
  const jinja = await generate(page, {
    files: { ...source, [template]: "@startuml\n{{ bad %}" },
    template,
  });
  expect(jinja.diagnostics[0]).toMatchObject({
    severity: "error",
    path: template,
    line: 2,
  });
  const fixed = await generate(page, {
    files: { ...source, [template]: "{{ default }}" },
    template,
  });
  expect(fixed.diagnostics).toEqual([]);
  expect(fixed.roots).toEqual(["*"]);
  expect(fixed.diagrams["motor.puml"]).toContain("int speed");
});

test("standalone rules run after profile transforms and reject unrelated settings", async ({
  page,
}) => {
  const config = "project.yaml";
  const transformations = "rules.json";
  const files = {
    "motor.h": "void Motor_Open(void);",
    [config]:
      "source_folders: [.]\nprofiles:\n  api:\n    transformations:\n      rename: {functions: {'^Motor_': 'Public_'}}\n",
    [transformations]:
      '{"transformations":{"rename":{"functions":{"^Public_":""}}}}',
  };
  const request = { files, config, profile: "api", transformations };
  const output = await generate(page, request);
  expect(output.error).toBeUndefined();
  expect(output.diagrams["motor.puml"]).toContain("Open(");
  expect(output.diagrams["motor.puml"]).not.toMatch(/Public_Open|Motor_Open/);
  files[transformations] = '{"render":{"roots":["*"]}}';
  const invalid = await generate(page, request);
  expect(invalid.diagnostics[0]).toMatchObject({
    severity: "error",
    path: transformations,
  });
  const outside = await generate(page, {
    ...request,
    transformations: "../outside.json",
  });
  expect(outside.error).toContain("Outside the project");
});

test("preserves UTF-8 positions and isolates virtual projects", async ({
  page,
  context,
}) => {
  const requests = [];
  context.on("request", (request) => requests.push(request.url()));
  const config = "c2puml.yaml";
  for (const yaml of [
    "source_folders: [/tmp]",
    "extends: ../base.yaml",
    "source_folders: [.]\nrender: {template: ../outside.j2}",
  ]) {
    const result = await generate(page, {
      files: { [config]: yaml, "bad.h": "int stale;" },
      config,
    });
    expect(result.error).toContain("Outside the project");
  }
  const projectName = 'Température 🌡️ "A" {\\}';
  const output = await generate(page, {
    files: {
      "core.h":
        "/* température 🌡️ */ typedef struct { _Atomic(int) level; void (*callback)(int); } Gauge;",
      "yaml.py": "raise RuntimeError('imported a project file')",
      "config.json": JSON.stringify({
        source_folders: ["."],
        jobs: 4,
        project_name: projectName,
      }),
    },
    config: "config.json",
  });
  expect(output.error).toBeUndefined();
  expect(output.model.project_name).toBe(projectName);
  expect(Object.keys(output.model.files)).toEqual(["core.h"]);
  expect(output.diagrams["core.puml"]).toContain("_Atomic(int) level");
  expect(output.diagrams["core.puml"]).toContain("(*callback)");
  expect(
    requests.every((url) => new URL(url).origin === new URL(page.url()).origin),
  ).toBe(true);
});

test("distinguishes ambiguous field prefixes from missing semicolons", async ({
  page,
}) => {
  const fields = (body) =>
    generate(page, {
      files: { "regs.h": `typedef struct {\n${body}\n} Registers;` },
    });
  const result = await fields("  IO uint32_t CTRL;\n  READ Channel STATUS;");
  expect(result.diagnostics).toMatchObject(
    ["IO", "READ"].map((name, index) => ({
      path: "regs.h",
      line: index + 2,
      severity: "warning",
      message: expect.stringContaining(`near '${name}'`),
    })),
  );
  expect(result.diagnostics[0].message).toContain("defines");
  for (const body of ["Word a\nWord b;", "Word a Word b;", "int a"]) {
    expect((await fields(body)).diagnostics).toMatchObject([
      { line: 2, message: "Missing ;" },
    ]);
  }
  expect((await fields("int a b;")).diagnostics[0].message).toBe(
    "Unrecognized C syntax",
  );
  expect(
    (await fields("volatile uint32_t CTRL;\nconst Channel STATUS;")).diagnostics,
  ).toEqual([]);
});

test("automatic roots follow the selected source files", async ({ page }) => {
  const config = "c2puml.yaml";
  const header = { "include/valve.h": "void Valve_Open(void);" };
  const demo = { "examples/demo.c": "int main(void) { return 0; }" };
  const run = (settings, files = demo, root = "") =>
    generate(page, { config, files: { [config]: settings, ...header, ...files }, root });
  const selected = "source_folders: [include]";
  const baseline = await run(selected, {});
  expect(baseline.diagrams["valve.puml"]).toContain("Valve_Open");
  for (const result of [
    await run(selected),
    await run("source_folders: [.]\nfile_filters: {exclude: ['^examples/']}"),
    await run(selected + "\nrecursive_search: false", { "include/sub/demo.c": "int x;" }),
  ]) {
    expect(result.diagrams).toEqual(baseline.diagrams);
    expect(result.diagnostics).toEqual([]);
  }
  const all = "source_folders: [include, examples]";
  expect(Object.keys((await run(all)).diagrams)).toEqual(["demo.puml"]);
  expect((await run(all, demo, "valve.h")).diagrams).toEqual(baseline.diagrams);
  expect((await run(selected + "\nrender: {roots: ['*.c']}")).error).toBeTruthy();
});

test("reports warning overflow only after the limit and resets per run", async ({
  page,
}) => {
  let diagram;
  for (const count of [0, 1, 49, 50, 51, 1000, 50, 0]) {
    const source = Array.from(
      { length: count },
      (_, i) => `#include "missing${i}.h"\n`,
    ).join("");
    const result = await generate(page, {
      files: { "app.c": source + "int run(void);" },
    });
    expect(result.diagnostics).toHaveLength(Math.min(count, 50));
    expect(Boolean(result.warningsTruncated)).toBe(count > 50);
    if (count >= 50)
      expect(result.diagnostics.at(-1)).toMatchObject({
        path: "app.c",
        line: 50,
      });
    diagram ??= result.diagrams;
    expect(result.diagrams).toEqual(diagram);
  }
});
