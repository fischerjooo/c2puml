import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { parse } from "yaml";
import { configView } from "../settings.js";

test("changing a profile preserves base settings, sibling profiles and inherited flags", async () => {
  const text = await readFile(
    new URL("../../examples/controller/telemetry.yaml", import.meta.url),
    "utf8",
  );
  const view = configView(text, "telemetry.yaml", "timestamped");
  assert.deepEqual(view.get("render.roots"), ["packet.h"]);
  assert.equal(view.get("defines.WITH_TIME"), true);
  assert.deepEqual([...view.defines], ["WITH_TIME"]);
  const changed = view.write("render.roots", ["*.h"]);
  const expected = parse(text);
  expected.profiles.timestamped.render.roots = ["*.h"];
  assert.deepEqual(parse(changed), expected);
  assert.equal(
    configView(changed, "telemetry.yaml", "").get("defines.WITH_TIME"),
    false,
  );
});

test("comments and sequence order survive edits, including empty selections", () => {
  const text =
    "# header\nrender:\n  sections:\n    - functions # public\n    - globals\n  visibility: all # API\n";
  const changed = configView(text, "x.yml").write("render.sections", [
    "functions",
    "macros",
  ]);
  assert.match(changed, /# header/);
  assert.match(changed, /# public/);
  assert.match(changed, /# API/);
  const visibility = configView(changed, "x.yml").write(
    "render.visibility",
    "public",
  );
  assert.match(visibility, /visibility: public # API/);
  const empty = configView(visibility, "x.yml").write("render.sections", []);
  assert.deepEqual(parse(empty).render, { visibility: "public", sections: [] });
});

test("new fields are safely quoted where PyYAML would read a boolean", () => {
  const created = configView("", "config.yaml").write("project_name", "ON");
  assert.match(created, /project_name: "ON"/);
  const renamed = configView("project_name: Test # name\n", "x.yaml").write(
    "project_name",
    "OFF",
  );
  assert.match(renamed, /project_name: "OFF" # name/);
  const folders = configView(created, "x.yaml").write("source_folders", [
    "yes",
    "no",
  ]);
  assert.match(folders, /\["yes", "no"\]/);
  const numeric = configView(
    "defines: {SIZE: 18446744073709551615}\n",
    "x.yaml",
  ).write("include_depth", 2);
  assert.match(numeric, /18446744073709551615/);
});

test("JSON remains valid through nested edits and clearing a profile override", () => {
  const base = {
    include_depth: 0,
    render: { scope: "project" },
    profiles: { api: { include_depth: 2 }, dev: {} },
  };
  const text = JSON.stringify(base);
  const changed = configView(text, "x.json", "api").write("render.sections", [
    "functions",
  ]);
  base.profiles.api.render = { sections: ["functions"] };
  assert.deepEqual(JSON.parse(changed), base);
  const cleared = configView(changed, "x.json", "api").write(
    "include_depth",
    undefined,
  );
  assert.equal(configView(cleared, "x.json", "api").get("include_depth"), 0);
});

test("broken input and missing profiles cannot silently overwrite the base", () => {
  assert.throws(() => configView("{", "x.json"));
  assert.throws(() => configView('{"a":1,"a":2}', "x.json"));
  assert.throws(() => configView("render: [", "x.yaml"));
  assert.throws(() => configView("render: false", "x.yaml"));
  assert.throws(() => configView("profiles: {}", "x.yaml", "api"));
  assert.throws(() =>
    configView("render: &layout {scope: file}", "x.yaml").write(
      "render.scope",
      "project",
    ),
  );
});
