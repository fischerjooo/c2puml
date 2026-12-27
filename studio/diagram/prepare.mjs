import { copyFile, mkdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

// Keep Viz's UMD wrapper intact so it installs the global expected by PlantUML.
// All assets resolve next to the worker, including under a project Pages URL.
export async function prepareDiagram(outputDir) {
  const out = join(outputDir, "diagram");
  await mkdir(out, { recursive: true });
  const core = dirname(fileURLToPath(import.meta.resolve("@plantuml/core")));
  const xml = dirname(
    fileURLToPath(import.meta.resolve("@xmldom/xmldom/package.json")),
  );
  const modules = ["viz-global.js", "themes.js", "plantuml.js"];
  await Promise.all([
    copyFile(new URL("./index.js", import.meta.url), join(out, "index.js")),
    ...modules.map((file) => copyFile(join(core, file), join(out, file))),
    copyFile(join(core, "LICENSE"), join(out, "PlantUML-LICENSE.txt")),
    copyFile(join(xml, "LICENSE"), join(out, "xmldom-LICENSE.txt")),
    build({
      entryPoints: [fileURLToPath(new URL("./worker.js", import.meta.url))],
      outfile: join(out, "worker.js"),
      bundle: true,
      minify: true,
      format: "esm",
      external: modules.map((file) => "./" + file),
    }),
  ]);
}
