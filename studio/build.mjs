import { build } from "esbuild";
import { readFile, writeFile, copyFile, mkdir } from "node:fs/promises";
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
await build({
  entryPoints: ["app.js"],
  bundle: true,
  outfile: out + "/app.js",
  format: "esm",
  target: "es2022",
  loader: { ".woff2": "file" },
  minify: true,
  legalComments: "linked",
  define: { CONTROLLER_FILES: JSON.stringify(repoFiles) },
});
for (const file of ["index.html", "mark.svg"])
  await copyFile(file, out + "/" + file);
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
