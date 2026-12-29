import { $, $$, icon, button, options, download, notice, menu } from "./ui.js";
import { generate, stop, recipe } from "./runner.js";
import {
  preview,
  cancelPreview,
  resetPreview,
  saveImage,
  hasImage,
} from "./preview.js";
import { isSource, basename } from "./editor.js";
import { validateProject, exportZip } from "./workspace/index.js";

export function output(project, jump, pane, saveZip, persist) {
  let revision = 0,
    renderId = 0,
    timer,
    closeExport,
    busy = false,
    result,
    view = "diagram",
    current = false;
  let displayed,
    problems = [],
    imageFor = "",
    live = true;
  const raw = $("#raw pre"),
    state = $("#status"),
    list = $("#diagramList"),
    waiting = $("#waiting span");
  function status(text, style = "") {
    state.className = style;
    state.replaceChildren(
      icon(
        {
          busy: "LoaderCircle",
          error: "CircleX",
          warn: "TriangleAlert",
          idle: "CircleX",
        }[style] || "CircleCheck",
      ),
      document.createTextNode(text),
    );
    busy = style === "busy";
    $("#run").replaceChildren(
      icon(busy ? "Square" : "Play"),
      document.createTextNode(busy ? "Stop" : "Run"),
    );
    $("#run").title = busy ? "Stop generation" : "Run (Ctrl + Enter)";
    if (!result) waiting.textContent = text;
  }
  function diagnostics(items, open = false, truncated = false) {
    problems = items;
    const panel = $("#problems");
    panel.replaceChildren();
    panel.hidden = !items.length || !open;
    if (truncated) {
      const hint = document.createElement("small");
      hint.textContent =
        "More warnings omitted. Fix the listed issues and run again.";
      panel.append(hint);
    }
    for (const { message, path, line, column, severity, action } of items) {
      const location = [path, line || 1, column].filter(Boolean).join(":");
      const b = button(
        (path ? location + "  " : "") + message,
        severity === "error" ? "CircleX" : "TriangleAlert",
        action || (path ? () => jump(path, line, column) : null),
        severity,
      );
      if (severity === "error") panel.prepend(b);
      else panel.append(b);
    }
    panel.scrollTop = 0;
  }
  state.onclick = () => {
    if (problems.length) $("#problems").hidden = !$("#problems").hidden;
    else notice("No diagnostics for this run.");
  };
  function display() {
    const name = list.value;
    const show = view === "diagram",
      image = show && hasImage();
    $("#surface").hidden = !image;
    $("#waiting").hidden = (!!result && !show) || image;
    $("#raw").hidden = show || !result;
    // Rendering an old selection would replace the current run’s diagnostics.
    list.disabled = !current;
    list.hidden =
      !result || list.options.length < 2 || !["diagram", "puml"].includes(view);
    $("#stale").hidden = !(
      (result && !current) ||
      (image && imageFor !== name)
    );
    for (const b of $$("#views button"))
      b.classList.toggle("active", b.dataset.view === view);
    // Status changes and edits can redisplay the same multi-megabyte model.
    // Worker results are immutable, so only format a changed source.
    let source;
    if (result && !show) {
      if (view === "model") source = result.model;
      if (view === "puml") source = result.diagrams[name];
      if (view === "usage") source = result.recipe;
    }
    if (source === displayed) return;
    if (source === undefined) raw.textContent = "";
    else if (view === "model")
      raw.textContent = JSON.stringify(source, null, 2);
    else if (view === "usage")
      raw.textContent = source.cli + "\n\n# Python API\n" + source.python;
    else raw.textContent = source;
    displayed = source;
  }
  function setView(next) {
    view = next;
    display();
  }
  for (const b of $$("#views button"))
    b.onclick = () => setView(b.dataset.view);
  $("#copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(raw.textContent);
      notice("Copied to clipboard");
    } catch {
      const range = document.createRange();
      range.selectNodeContents(raw);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      notice("Output selected. Use Copy.");
    }
  };
  function failure(error, items = [], truncated = false) {
    current = false;
    status("Generation failed", "error");
    diagnostics(
      items.length ? items : [{ message: error, severity: "error" }],
      true,
      truncated,
    );
    waiting.textContent = "Check the problems below, then run again.";
    display();
  }
  async function render() {
    // Export labels and filenames belong to the previous result or selection.
    closeExport?.();
    const name = list.value;
    const id = ++renderId;
    imageFor = "";
    display();
    status("Rendering diagram", "busy");
    waiting.textContent = "Rendering diagram…";
    try {
      await preview(result.diagrams[name]);
      if (id !== renderId) return;
      imageFor = name;
      diagnostics(
        result.diagnostics,
        result.diagnostics.length > 0,
        result.warningsTruncated,
      );
      const count = problems.length;
      const total = result.warningsTruncated ? `${count}+` : count;
      status(
        count ? `${total} warning${count === 1 ? "" : "s"}` : "Generated",
        count ? "warn" : "",
      );
    } catch (e) {
      if (id !== renderId) return;
      status("Preview unavailable", "error");
      waiting.textContent =
        "Preview unavailable. You can still download PlantUML.";
      diagnostics(
        [
          ...result.diagnostics,
          {
            severity: "error",
            message: e.message + " → Open PlantUML",
            action: () => setView("puml"),
          },
        ],
        true,
        result.warningsTruncated,
      );
    }
    display();
  }
  function rememberDiagram() {
    const p = project();
    if (p.diagram === list.value) return;
    p.diagram = list.value;
    persist();
  }
  list.onchange = () => {
    rememberDiagram();
    render();
  };
  function invalidate() {
    revision++;
    renderId++;
    clearTimeout(timer);
    cancelPreview();
    current = false;
  }
  async function run() {
    invalidate();
    const id = revision;
    const p = project();
    if (!Object.keys(p.files).some(isSource)) {
      reset();
      return;
    }
    status(result ? "Generating" : "Starting Python", "busy");
    diagnostics([]);
    display();
    try {
      const { files, config, transformations, root, template, profile } =
        validateProject(p);
      const next = await generate({
        id,
        files,
        config,
        transformations,
        root,
        template,
        profile,
      });
      if (!next || id !== revision) return;
      if (next.version) $("#version").textContent = "c2puml " + next.version;
      if (next.error) {
        failure(next.error, next.diagnostics, next.warningsTruncated);
        return;
      }
      result = next;
      result.recipe = recipe(p, next);
      current = true;
      // options falls back to the first generated name for stale ZIP selections.
      options(list, Object.keys(next.diagrams), p.diagram || "");
      rememberDiagram();
      const count = Object.keys(files).filter(isSource).length;
      $("#metrics").textContent =
        `${count} source ${count === 1 ? "file" : "files"} · ${next.ms} ms`;
      await render();
    } catch (e) {
      if (id === revision) failure(e.message);
    }
  }
  function cancel() {
    invalidate();
    stop();
    status("Stopped", "idle");
    display();
  }
  function reset() {
    closeExport?.();
    invalidate();
    stop();
    result = null;
    list.replaceChildren();
    imageFor = "";
    resetPreview();
    diagnostics([]);
    $("#metrics").textContent = "";
    status("Ready", "idle");
    waiting.textContent =
      "Add a C source file or header to generate a diagram.";
    display();
  }
  function changed(immediate = false) {
    invalidate();
    if (!Object.keys(project().files).some(isSource)) {
      reset();
      return;
    }
    if (immediate) {
      run();
      return;
    }
    status(live ? "Changes pending" : "Run to update", "idle");
    display();
    if (live) timer = setTimeout(run, 500);
  }
  $("#live").onclick = () => {
    live = !live;
    $("#live").setAttribute("aria-pressed", String(live));
    if (live) run();
    else clearTimeout(timer);
  };
  $("#run").onclick = () => {
    if (busy) cancel();
    else {
      pane("output");
      run();
    }
  };
  function exportMenu(anchor) {
    const name = list.value;
    const disabled = !hasImage() || !imageFor || imageFor !== name;
    const stem = basename(name).replace(/\.puml$/i, "");
    const label = result && !current ? " (previous)" : "";
    closeExport = menu(anchor, [
      [
        "SVG diagram" + label,
        "FileImage",
        () => saveImage(stem, "svg"),
        disabled,
      ],
      [
        "PNG image" + label,
        "FileImage",
        () => saveImage(stem, "png"),
        disabled,
      ],
      [
        "Print / Save PDF" + label,
        "Printer",
        () => saveImage(stem, "pdf"),
        disabled,
      ],
      [
        "PlantUML" + label,
        "FileCode",
        () => download(name, result.diagrams[name]),
        !result,
      ],
      [
        "All PlantUML files (ZIP)" + label,
        "FileArchive",
        async () => {
          try {
            download(
              "diagrams.zip",
              await exportZip({ files: result.diagrams }),
            );
          } catch (e) {
            notice(e.message);
          }
        },
        !result,
      ],
      [
        "Model JSON" + label,
        "FileJson",
        () =>
          download(
            stem + ".json",
            JSON.stringify(result.model, null, 2),
            "application/json",
          ),
        !result,
      ],
      [
        "Python script" + label,
        "Terminal",
        () => download("generate.py", result.recipe.python),
        !result,
      ],
      null,
      ["Project ZIP", "FileArchive", saveZip],
    ]);
  }
  for (const id of ["#export", "#saveOutput"])
    $(id).onclick = (e) => exportMenu(e.currentTarget);
  return { reset, changed, run, cancel, setView, exportMenu };
}
