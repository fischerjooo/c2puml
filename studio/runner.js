// Coalesce edits while the current request is running, and discard stale replies.
let worker, active, queued, timer;
function finish(reply) {
  clearTimeout(timer);
  const request = active;
  active = null;
  if (request?.data.id === reply.id) request.resolve(reply);
  if (queued) {
    const next = queued;
    queued = null;
    dispatch(next);
  }
}
function fail(error) {
  worker?.terminate();
  worker = null;
  if (active) finish({ id: active.data.id, error, diagnostics: [] });
}
function dispatch(request) {
  active = request;
  if (!worker) {
    worker = new Worker(
      new URL(
        "runtime/worker.js" + new URL(import.meta.url).search,
        document.baseURI,
      ),
      {
        type: "module",
      },
    );
    worker.onmessage = (e) => finish(e.data);
    worker.onerror = (e) =>
      fail(
        e.message || "Cannot load the browser runtime. Reload to try again.",
      );
  }
  timer = setTimeout(
    () =>
      fail(
        "Generation timed out. Try a smaller project or a more specific root.",
      ),
    60000,
  );
  worker.postMessage(request.data);
}
export function stop() {
  queued?.resolve(null);
  queued = null;
  if (active) {
    active.resolve(null);
    active = null;
    clearTimeout(timer);
    worker?.terminate();
    worker = null;
  }
}
export function generate(data) {
  return new Promise((resolve) => {
    if (!active) return dispatch({ data, resolve });
    queued?.resolve(null);
    queued = { data, resolve };
  });
}
function shell(value) {
  return "'" + value.replaceAll("'", "'\\''") + "'";
}
export function recipe(p, result) {
  const cli = ["c2puml", "-j 1"],
    args = ["jobs=1"];
  if (p.config) {
    cli.push("-c " + shell("./" + p.config));
    args.push("path=" + JSON.stringify(p.config));
  } else {
    cli.push("-s .");
    args.push('sources="."');
  }
  if (p.profile) {
    cli.push("--profile=" + shell(p.profile));
    args.push("profile=" + JSON.stringify(p.profile));
  }
  if (p.transformations) {
    cli.push("--transform " + shell("./" + p.transformations));
    args.push("transformations=" + JSON.stringify(p.transformations));
  }
  const warning =
    !p.config &&
    ["c2puml.yaml", "c2puml.yml", "c2puml.json", "config.json"].some((file) =>
      Object.hasOwn(p.files, file),
    )
      ? "# The CLI detects root configs automatically. Move these aside to match No configuration.\n"
      : "";
  const root = p.root || result?.roots?.[0];
  if (root) {
    cli.push("--root=" + shell(root));
    args.push("roots=" + JSON.stringify(root));
  }
  if (p.template) {
    cli.push('--template "$PWD"/' + shell(p.template));
    args.push("template=Path(" + JSON.stringify(p.template) + ").resolve()");
  }
  return {
    cli: `# In the exported project directory (POSIX shell)\npython -I -m pip install c2puml==${result.version}\n${warning}${cli.join(" ")} -o diagrams --diagrams-only`,
    python: `${p.template ? "from pathlib import Path\n" : ""}from c2puml import Project\n\nproject = Project.load(\n    ${args.join(",\n    ")},\n)\nresult = project.run()\nfor path, diagram in result.diagrams.items():\n    print(path, diagram, sep="\\n")\n`,
  };
}
