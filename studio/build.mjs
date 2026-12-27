import { build } from "esbuild";
import { createHash } from "node:crypto";
import {
  readFile,
  writeFile,
  copyFile,
  mkdir,
  readdir,
} from "node:fs/promises";
import { join, relative, sep } from "node:path";
import { prepareDiagram } from "./diagram/prepare.mjs";
const out = "dist";
await mkdir(out, { recursive: true });
await prepareDiagram(out);
const repoFiles = {};
for (const path of [
  "src/monitor.c",
  "src/pump.c",
  "src/pump.h",
  "architecture.puml.j2",
  "c2puml.yaml",
  "telemetry.yaml",
  "telemetry/packet.h",
]) {
  repoFiles[path] = await readFile("../examples/controller/" + path, "utf8");
}
// Keep the Studio workspace identical to the downloadable C example, even
// when built on Windows. Include source files only, never generated outputs.
const autosar = "../examples/autosar";
const autosarFiles = {};
const entries = await readdir(autosar, {
  recursive: true,
  withFileTypes: true,
});
for (const entry of entries) {
  if (!entry.isFile() || !/\.(?:c|h|j2|yaml)$/.test(entry.name)) continue;
  const path = join(entry.parentPath, entry.name);
  const name = relative(autosar, path).split(sep).join("/");
  autosarFiles[name] = await readFile(path, "utf8");
}
await build({
  entryPoints: ["app.js"],
  bundle: true,
  outfile: out + "/app.js",
  format: "esm",
  target: "es2022",
  loader: { ".woff2": "file" },
  minify: true,
  legalComments: "linked",
  define: {
    CONTROLLER_FILES: JSON.stringify(repoFiles),
    AUTOSAR_FILES: JSON.stringify(autosarFiles),
  },
});
await copyFile("mark.svg", out + "/mark.svg");
// Fingerprint the actual deployable assets, including a new Python release
// when the Studio sources themselves have not changed.
const { version } = JSON.parse(await readFile("package.json"));
const page = await readFile("index.html", "utf8");
const digest = createHash("sha256").update(version).update(page);
for (const name of [
  "app.js",
  "app.css",
  "runtime/worker.js",
  "runtime/studio.py",
  "runtime/tree_sitter.py",
  "runtime/c2puml.zip",
  "diagram/worker.js",
])
  digest.update(await readFile(join(out, name)));
const buildId = digest.digest("hex").slice(0, 12);
await writeFile(
  join(out, "version.json"),
  JSON.stringify({ version, build: buildId }),
);
await writeFile(
  join(out, "index.html"),
  page
    .replaceAll("__BUILD__", buildId)
    .replaceAll("__STUDIO_VERSION__", version),
);
const licenses = [];
for (const mod of Object.keys(
  JSON.parse(await readFile("package.json")).dependencies,
)) {
  for (const name of ["LICENSE", "LICENSE.md", "LICENSE.txt", "LICENSE-MIT"]) {
    try {
      licenses.push(
        mod +
          "\n" +
          (await readFile("node_modules/" + mod + "/" + name, "utf8")),
      );
      break;
    } catch (e) {
      if (e.code !== "ENOENT") throw e;
    }
  }
}
await writeFile(out + "/licenses.txt", licenses.join("\n\n"));
