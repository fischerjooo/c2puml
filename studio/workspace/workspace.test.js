import assert from "node:assert/strict";
import test from "node:test";
import "fake-indexeddb/auto";
import {
  BlobWriter,
  TextReader,
  ZipWriter,
} from "@zip.js/zip.js/lib/zip-core-native.js";
import {
  addPath,
  movePath,
  deletePath,
  validateProject,
  mergeFiles,
  importFiles,
  exportZip,
  saveProject,
  loadProject,
  listProjects,
  deleteProject,
} from "./index.js";

const project = {
  id: "p",
  name: "Pump",
  files: { "src/pump.c": "void Pump(void);" },
};
const MiB = 1024 * 1024;

test("create, rename, duplicate and delete files and nested folders atomically", () => {
  let model = addPath(project, "src/empty", true);
  model = addPath(model, "src/include/pump.h", false, "int start();");
  assert.deepEqual(model.folders, ["src", "src/empty", "src/include"]);
  model = movePath(model, "src", "src-copy", true);
  model = movePath(model, "src-copy/include", "inc");
  model = movePath(model, "inc/pump.h", "inc/motor.h");
  model = deletePath(model, "src");
  assert.deepEqual(model.folders, ["inc", "src-copy", "src-copy/empty"]);
  assert.deepEqual(model.files, {
    "inc/motor.h": "int start();",
    "src-copy/pump.c": "void Pump(void);",
  });
  assert.equal(model.id, "p");
  assert.deepEqual(project.files, { "src/pump.c": "void Pump(void);" });
  assert.throws(() => movePath(model, "inc", "inc/copy", true));
  assert.throws(() => movePath(model, "inc", "src-copy"));
  assert.throws(() => addPath(model, "inc/motor.h/test.c"));
  assert.throws(() => addPath(model, "inc"));
  assert.throws(() => deletePath(model, "no-such-file"));
});

test("reject path traversal, absolute paths and ambiguous names before editing", () => {
  for (const invalid of [
    "../bad.h",
    "C:\\bad.h",
    "/bin/test",
    "./x",
    "a//b",
    "src/../b",
    "a\\..\\b",
    "a\0b",
    "__proto__",
    "x/.git/config",
    "nul.h",
    "name.",
    " ",
    "dir/",
  ]) {
    assert.throws(() => addPath(project, invalid), /Invalid or reserved/);
  }
  assert.throws(
    () => mergeFiles(project, { files: { src: "file" } }, true),
    /both/,
  );
});

test("merge requires explicit consent for all overwrites", () => {
  const update = { files: { "src/pump.c": "updated", "inc/main.h": "" } };
  assert.throws(() => mergeFiles(project, update), {
    conflicts: ["src/pump.c"],
  });
  const result = mergeFiles(project, update, true);
  assert.deepEqual(result.files, update.files);
  assert.deepEqual(result.folders, ["inc", "src"]);
  assert.equal(project.files["src/pump.c"], "void Pump(void);");
});

test("file, byte and project limits include UTF-8 bytes and implied directories", () => {
  assert.throws(
    () => addPath(project, "big.c", false, "é".repeat(MiB / 2 + 1)),
    /1 MiB/,
  );
  const files = Object.fromEntries(
    Array.from({ length: 8 }, (_, i) => [i + ".c", "a".repeat(MiB)]),
  );
  assert.throws(() => mergeFiles(project, { files }), /8 MiB/);
  const many = Object.fromEntries(
    Array.from({ length: 1000 }, (_, i) => ["dir/" + i, ""]),
  );
  assert.throws(() => validateProject({ files: many }), /1,000/);
});

test("ZIP round trip preserves text, Unicode, binary-safe newlines, paths and empty folders", async () => {
  const original = {
    files: {
      ...project.files,
      "templates/é.j2": "{{ x }}\n",
      "c2puml.yaml": "render: {}\r\n",
      "empty.h": "",
      "u.c": "\uFEFF// © ✨",
    },
    folders: ["empty-dir", "src", "templates"],
  };
  const zip = await exportZip(original);
  assert.equal(zip.type, "application/zip");
  const imported = await importFiles([new File([zip], "pump.ZIP")]);
  assert.deepEqual(imported, { ...original, skipped: [] });
});

test("drop snapshots all entries synchronously, reads every batch and preserves folder root", async () => {
  const header = (name) => ({
    isFile: true,
    name,
    file: (resolve) => resolve(new File(["#define A 1"], name)),
  });
  const batches = [[header("a.h")], [header("b.h")], []];
  const folder = {
    isDirectory: true,
    name: "src",
    createReader: () => ({
      readEntries: (resolve) => resolve(batches.shift()),
    }),
  };
  let valid = true;
  const items = [folder, header("c.h")].map((entry) => ({
    kind: "file",
    webkitGetAsEntry() {
      assert.ok(valid);
      return entry;
    },
  }));
  const pending = importFiles({ items });
  valid = false;
  assert.deepEqual(Object.keys((await pending).files), [
    "src/a.h",
    "src/b.h",
    "c.h",
  ]);
});

test("folder input preserves paths and reports unsupported files without decoding them as C", async () => {
  const header = Object.assign(new File(["int x;"], "test.h"), {
    webkitRelativePath: "project/test.h",
  });
  const imported = await importFiles([
    header,
    new File(["\0"], "a.bin"),
    new File([new Uint8Array([255])], "a.c"),
    new File(["secret"], ".env"),
  ]);
  assert.deepEqual(imported.files, { "project/test.h": "int x;" });
  assert.deepEqual(imported.skipped, ["a.bin", "a.c", ".env"]);
  await assert.rejects(importFiles([header, header]), /Duplicate/);
});

async function zipFile(path, text = "hello") {
  const writer = new ZipWriter(new BlobWriter(), {
    useWebWorkers: false,
    level: 0,
  });
  await writer.add(path, new TextReader(text));
  return new File([await writer.close()], "input.zip");
}

test("Windows archive separators are normalized before validation and conflict checks", async () => {
  const zip = await zipFile("src\\win.c");
  assert.deepEqual((await importFiles([zip])).files, { "src/win.c": "hello" });
  await assert.rejects(
    importFiles([zip, await zipFile("src/win.c")]),
    /Duplicate/,
  );
  await assert.rejects(
    importFiles([await zipFile("src\\..\\bad.c")]),
    /Unsafe filename/,
  );
});

test("untrusted ZIPs reject traversal, corrupt data, unsafe sizes and path conflicts", async () => {
  await assert.rejects(
    importFiles([new File(["bad"], "broken.zip")]),
    /Cannot import/,
  );
  await assert.rejects(
    importFiles([await zipFile("../oops.c")]),
    /Unsafe filename/,
  );
  await assert.rejects(
    importFiles([await zipFile("huge.c", "x".repeat(MiB + 1))]),
    /1 MiB/,
  );
  const zip = await zipFile("a.h");
  await assert.rejects(importFiles([zip, new File([""], "a.h")]), /Duplicate/);
  const bytes = Buffer.from(await zip.arrayBuffer());
  const offset = bytes.indexOf("hello");
  assert.ok(offset > 0);
  bytes[offset] ^= 1;
  await assert.rejects(
    importFiles([new File([bytes], "crc.zip")]),
    /Cannot import/,
  );
});

test("IndexedDB saves snapshots and lists projects without leaking file content", async () => {
  const first = { ...project, editor: { tabs: ["src/pump.c"] } };
  const saving = saveProject(first);
  first.editor.tabs.push("x.h");
  await saving;
  await saveProject({ ...project, id: "other", name: "Other" });
  const items = await listProjects();
  assert.equal(items.length, 2);
  assert.ok(items[0].updatedAt >= items[1].updatedAt);
  assert.ok(items.every((item) => !("files" in item)));
  assert.deepEqual((await loadProject("p")).editor.tabs, ["src/pump.c"]);
  await assert.rejects(saveProject({ ...project, files: { "../bad": "" } }));
  assert.deepEqual((await loadProject("p")).files, project.files);
  await deleteProject("p", first.updatedAt);
  assert.equal(await loadProject("p"), undefined);
  assert.deepEqual(
    (await listProjects()).map((p) => p.id),
    ["other"],
  );
});

test("ZIP restores generation selections but never the local workspace ID", async () => {
  const options = {
    config: "c2puml.yaml",
    transformations: "rules/api.json",
    profile: "api",
    diagram: "pump-api.puml",
    root: "src/pump.c",
    active: "src/pump.c",
    template: "",
  };
  const zip = await exportZip({
    ...project,
    ...options,
    files: {
      ...project.files,
      "c2puml.yaml": "source_folders: [src]",
      "rules/api.json": '{"transformations": {}}',
    },
  });
  const imported = await importFiles([new File([zip], "restored.zip")]);
  assert.deepEqual(imported.studio, options);
  assert.equal(imported.id, undefined);
});

test("a stale tab cannot overwrite or resurrect a project", async () => {
  const initial = { ...project, id: "shared" };
  await saveProject(initial);
  const first = await loadProject(initial.id);
  const stale = await loadProject(initial.id);
  first.files["api.h"] = "void First(void);";
  await saveProject(first);
  stale.files["api.c"] = "void Second(void) {}";
  await assert.rejects(saveProject(stale), /another tab/);
  assert.deepEqual((await loadProject(initial.id)).files, first.files);
  const zip = await exportZip(stale);
  const copy = await importFiles([new File([zip], "recovery.zip")]);
  assert.deepEqual(copy.files, stale.files);
  await assert.rejects(
    deleteProject(initial.id, stale.updatedAt),
    /another tab/,
  );
  await deleteProject(initial.id, first.updatedAt);
  await assert.rejects(saveProject(first), /another tab/);
  assert.equal(await loadProject(initial.id), undefined);
});
