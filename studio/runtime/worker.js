// All dependencies, including the release wheel and the C grammar, are hosted
// alongside this module. Only the worker sees source text and parsing state.
import { loadPyodide } from "./pyodide.mjs";
import { Parser, Language } from "./web-tree-sitter.js";

const base = new URL(".", import.meta.url).href;
let initializing;

async function asset(name) {
  const url = new URL(name, base);
  url.search = new URL(import.meta.url).search;
  const response = await fetch(url);
  if (!response.ok)
    throw new Error(`Failed to load ${name} (HTTP ${response.status})`);
  return response.arrayBuffer();
}

async function makeParser() {
  await Parser.init({ locateFile: (name) => new URL(name, base).href });
  const parser = new Parser();
  parser.setLanguage(
    await Language.load(new Uint8Array(await asset("tree-sitter-c.wasm"))),
  );
  return parser;
}

async function start() {
  const [py, parser, wheel, binding, studio] = await Promise.all([
    loadPyodide({
      indexURL: base,
      packageBaseUrl: base,
      packages: ["pyyaml", "jinja2"],
    }),
    makeParser(),
    asset("c2puml.zip"),
    asset("tree_sitter.py"),
    asset("studio.py"),
  ]);
  py.unpackArchive(wheel, "zip", { extractDir: "/runtime" });
  py.FS.writeFile("/runtime/tree_sitter.py", new Uint8Array(binding));
  py.FS.writeFile("/runtime/studio.py", new Uint8Array(studio));
  py.registerJsModule("tree_sitter_c", { language: () => parser });
  return py.runPython(
    "import sys\nsys.path.insert(0, '/runtime')\nfrom studio import generate\ngenerate",
  );
}

self.onmessage = async ({ data }) => {
  const { id } = data;
  try {
    initializing ??= start();
    const generate = await initializing;
    const startTime = performance.now();
    const result = JSON.parse(generate(JSON.stringify(data)));
    self.postMessage({
      ...result,
      id,
      ms: Math.round(performance.now() - startTime),
    });
  } catch (error) {
    initializing = undefined;
    self.postMessage({
      id,
      error: String(error.message || error),
      diagnostics: [],
    });
  }
};
