import "./style.css";
import { versionInfo } from "./versions.js";
import { parseDocument } from "yaml";
import { examples, starterConfig, starterTemplate } from "./examples.js";
import {
  Editor,
  basename,
  fileIcon,
  isConfig,
  isSource,
  isTemplate,
} from "./editor.js";
import { output } from "./output.js";
import {
  validateProject,
  addPath,
  deletePath,
  movePath,
  mergeFiles,
  importFiles,
  exportZip,
  saveProject,
  markOpened,
  loadProject,
  listProjects,
  deleteProject,
} from "./workspace/index.js";
import {
  $,
  $$,
  init,
  icon,
  el,
  button,
  small,
  menu,
  modal,
  field,
  request,
  options,
  notice,
  download,
} from "./ui.js";

init();
let p,
  saveTimer,
  version,
  serial = 0,
  unsaved = false;
const closed = new Set();
const keys = () => Object.keys(p.files);
const exists = (path) => Object.hasOwn(p.files, path);
const paths = ["active", "root", "config", "transformations", "template"];
const isTransformFile = (name) =>
  /(^|\/)transformations?\.(ya?ml|json)$/i.test(name);
const defaults = () => ({
  id: crypto.randomUUID(),
  name: "Untitled",
  files: {},
  folders: [],
  active: "",
  config: "",
  transformations: "",
  template: "",
  profile: "",
  root: "",
  tabs: [],
});
function pane(name) {
  document.body.dataset.pane = name;
}
for (const b of $$("#mobile [data-pane]"))
  b.onclick = () => pane(b.dataset.pane);
function theme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("#theme").replaceChildren(icon(dark ? "Sun" : "Moon"));
}
try {
  theme(localStorage.getItem("theme") === "dark");
} catch {
  theme(false);
}
$("#theme").onclick = () => {
  const next = document.documentElement.dataset.theme !== "dark";
  theme(next);
  editor.recolor();
  try {
    localStorage.setItem("theme", next ? "dark" : "light");
  } catch {}
};
function saved(text) {
  $("#saved").textContent = text;
}
async function flush() {
  clearTimeout(saveTimer);
  const seq = ++serial;
  try {
    await saveProject(p, version);
    if (seq === serial) {
      unsaved = false;
      saved("Saved locally");
    }
  } catch (e) {
    if (seq === serial) {
      saved("Unsaved");
      notice("Local save failed. Export a ZIP. " + e.message);
    }
  }
}
versionInfo(async () => {
  if (unsaved) await flush();
  return !unsaved;
});
function persist() {
  unsaved = true;
  serial++;
  saved("Saving…");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(flush, 250);
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden && unsaved) flush();
});
window.addEventListener("beforeunload", (e) => {
  if (unsaved) {
    flush();
    e.preventDefault();
    e.returnValue = true;
  }
});
let profileTimer;
const editor = new Editor((text) => {
  p.files[p.active] = text;
  if (p.active === p.config) {
    clearTimeout(profileTimer);
    profileTimer = setTimeout(refreshProfiles, 300);
  }
  persist();
  out.changed();
});
const out = output(
  () => p,
  (path, line, column) => {
    if (exists(path)) {
      openFile(path);
      editor.jump(line, column);
    }
  },
  pane,
  saveZip,
  persist,
);
function profileNames(project, config = project.config) {
  if (!config) return [];
  try {
    const doc = parseDocument(project.files[config]);
    if (doc.errors.length) return [];
    return (
      doc
        .get("profiles")
        ?.items.map((pair) => pair.key.value)
        .filter((name) => typeof name === "string" && name) || []
    );
  } catch {
    // The generation worker reports invalid or incomplete documents.
    return [];
  }
}
function refreshProfiles() {
  clearTimeout(profileTimer);
  const names = profileNames(p);
  $("#profileChoice").hidden = !names.length && !p.profile;
  if (p.profile && !names.includes(p.profile)) names.push(p.profile);
  options($("#profile"), [["", "Base"], ...names], p.profile);
}
function syncExampleLink() {
  const entry = examples[p.example];
  if (!entry?.slug && !history.state?.studioExample) return;
  const url = new URL(location.href);
  url.searchParams.delete("profile");
  if (entry?.slug) {
    url.searchParams.set("example", entry.slug);
    // Share only public profile names. Local edits and the project ID stay
    // in the browser, even when the user has customized the example.
    if (
      p.config === entry.config &&
      p.profile !== entry.profile &&
      profileNames(entry).includes(p.profile)
    )
      url.searchParams.set("profile", p.profile);
    history.replaceState({ studioExample: p.id }, "", url);
  } else {
    url.searchParams.delete("example");
    history.replaceState(null, "", url);
  }
}
function refresh(restoring = false) {
  $("#name").textContent = p.name;
  document.title = p.name + " · c2puml Studio";
  const names = keys();
  for (const key of paths) if (!exists(p[key])) p[key] = "";
  if (!isConfig(p.transformations) || p.config === p.transformations)
    p.transformations = "";
  if (!p.config) p.profile = "";
  if (!p.active) p.active = names.find(isSource) || names[0] || "";
  p.tabs = p.tabs.filter(exists);
  const root = options(
    $("#root"),
    [
      ["", p.config ? "From config" : "Automatic"],
      ...names.filter(isSource).sort(),
    ],
    p.root,
  );
  root.title = p.root || "Follow the config or default roots";
  refreshProfiles();
  syncExampleLink();
  openFile(p.active, { refreshing: true });
  if (!restoring) persist();
}
function mount(next) {
  out.reset();
  editor.clear();
  closed.clear();
  p = validateProject({ ...defaults(), ...next });
  // A reset keeps the same project and any in-flight save.
  if (version?.id !== p.id) version = { id: p.id, updatedAt: p.updatedAt };
  const restoring = p.updatedAt !== undefined;
  if (restoring) {
    clearTimeout(saveTimer);
    serial++;
    unsaved = false;
    saved("Saved locally");
    markOpened(p.id).catch(() => notice("Could not update recent projects."));
  }
  refresh(restoring);
  pane("editor");
  out.setView("diagram");
  out.changed(true);
}
async function switchProject(next) {
  if (unsaved) await flush();
  if (
    unsaved &&
    !window.confirm(
      "This browser could not save the project. Switch and discard the unsaved changes? Cancel to export a ZIP first.",
    )
  )
    throw Error("Project switch canceled.");
  mount(next);
}
function example(index) {
  const { name, files, config, active, profile } = examples[index];
  return {
    name,
    files: { ...files },
    config,
    active,
    profile,
    example: index,
    exampleRevision: examples[index].revision,
    tabs: [active, ...(config ? [config] : [])],
  };
}
// Early Studio copies have no revision. Recognize the retired example only
// on projects created from the bundle, never on a user's imported files.
function needsUpdate(project, entry) {
  if (!entry?.revision) return false;
  if (project.exampleRevision != null)
    return project.exampleRevision < entry.revision;
  return (
    entry.slug === "autosar" &&
    (Object.hasOwn(project.files, "templates/sequence.puml.j2") ||
      profileNames(project, entry.config).includes("sequence"))
  );
}
const seenUpdates = new Set();
async function restoreProject(project) {
  const entry = examples[project.example];
  if (!needsUpdate(project, entry)) return switchProject(project);
  const key = `c2puml:example-update:${project.id}:${entry.revision}`;
  try {
    if (sessionStorage.getItem(key)) seenUpdates.add(key);
  } catch {
    // The in-memory set still works when browser storage is restricted.
  }
  if (seenUpdates.has(key)) return switchProject(project);
  const d = modal("Updated AUTOSAR example");
  const controls = el("div", "controls");
  const open = button(
    "Open updated example",
    "FolderOpen",
    () => d.close("update"),
    "primary",
  );
  controls.append(
    button("Keep saved copy", null, () => d.close()),
    open,
  );
  d.append(
    el(
      "p",
      "",
      "Your saved example includes a handwritten sequence. The updated example generates every diagram from C code and headers.",
    ),
    el(
      "p",
      "",
      "The update opens as a new project. Find your original and all your edits under Open saved project.",
    ),
    controls,
  );
  d.returnValue = "";
  open.focus();
  await new Promise((resolve) =>
    d.addEventListener("close", resolve, { once: true }),
  );
  seenUpdates.add(key);
  try {
    sessionStorage.setItem(key, "seen");
  } catch {
    // Session storage is optional.
  }
  if (d.returnValue !== "update") return switchProject(project);
  await switchProject({
    ...example(project.example),
    name: entry.name + " (updated)",
  });
  pane("output");
}
function openFile(path, { refreshing = false } = {}) {
  p.active = path;
  if (path && !p.tabs.includes(path)) p.tabs.push(path);
  for (let dir = path; dir.includes("/");) {
    dir = dir.slice(0, dir.lastIndexOf("/"));
    closed.delete(dir);
  }
  const encoder = new TextEncoder();
  const otherBytes = keys().reduce(
    (sum, key) =>
      key === path ? sum : sum + encoder.encode(p.files[key]).length,
    0,
  );
  editor.open(
    path,
    p.files[path] ?? "",
    p.config === path ? p.profile : "",
    8388608 - otherBytes,
  );
  // The configuration form also offers keys that standalone rules cannot use.
  if (path === p.transformations) $("#formToggle").hidden = true;
  // A tab or diagnostic can point into a previously collapsed folder.
  const file =
    !refreshing && path && $(`#tree .file[title="${CSS.escape(path)}"]`);
  if (!file) renderTree();
  else {
    $("#tree .selected")?.classList.remove("selected");
    file.parentElement.classList.add("selected");
  }
  renderTabs();
  if (!refreshing) {
    pane("editor");
    persist();
  }
}
function change(next, active) {
  editor.clear();
  p = next;
  if (active) p.active = active;
  refresh();
  out.changed();
  if (active) pane("editor");
}
function renderTabs() {
  const tabs = $("#tabs");
  tabs.replaceChildren();
  for (const path of p.tabs) {
    const node = el("div", "tab" + (path === p.active ? " active" : ""));
    const b = button(basename(path), null, () => openFile(path));
    b.title = path;
    b.prepend(fileIcon(path));
    node.append(
      b,
      small("Close " + path, "X", () => {
        p.tabs = p.tabs.filter((v) => v !== path);
        if (path === p.active) openFile(p.tabs.at(-1) || "");
        else {
          renderTabs();
          persist();
        }
      }),
    );
    tabs.append(node);
  }
  tabs
    .querySelector(".active")
    ?.scrollIntoView({ block: "nearest", inline: "nearest" });
}
function renderTree() {
  const tree = $("#tree");
  tree.replaceChildren();
  const folders = new Set(p.folders),
    groups = new Map();
  for (const path of [...p.folders, ...keys().sort()]) {
    const dir = path.slice(0, Math.max(0, path.lastIndexOf("/")));
    if (!groups.has(dir)) groups.set(dir, []);
    groups.get(dir).push(path);
  }
  function add(dir, depth) {
    for (const path of groups.get(dir) || []) {
      const folder = folders.has(path),
        collapsed = closed.has(path);
      const item = el("div", "entry" + (p.active === path ? " selected" : ""));
      item.style.setProperty("--level", depth);
      const b = button(basename(path), null, () => {
        if (!folder) return openFile(path);
        if (collapsed) closed.delete(path);
        else closed.add(path);
        renderTree();
      });
      b.title = path;
      if (folder) {
        b.prepend(
          icon(collapsed ? "ChevronRight" : "ChevronDown"),
          icon(collapsed ? "Folder" : "FolderOpen"),
        );
        b.setAttribute("aria-expanded", !collapsed);
      } else {
        b.prepend(fileIcon(path));
        b.className = "file";
      }
      const more = small("Actions for " + path, "Ellipsis", () =>
        fileMenu(more, path, folder),
      );
      item.append(b, more);
      item.oncontextmenu = (e) => {
        e.preventDefault();
        fileMenu(item, path, folder);
      };
      tree.append(item);
      if (folder && !collapsed) add(path, depth + 1);
    }
  }
  add("", 0);
  if (!tree.childElementCount)
    tree.append(button("New file", "Plus", () => create(), "new"));
}
function fileMenu(anchor, path, folder) {
  if (!path) return create();
  function rename(duplicate) {
    request(
      duplicate ? "Duplicate" : "Rename or move",
      "Project path",
      path,
      duplicate ? "Duplicate" : "Save",
      (to) => {
        const next = movePath(p, path, to, duplicate);
        const remap = (key) =>
          key === path || key.startsWith(path + "/")
            ? to + key.slice(path.length)
            : key;
        if (!duplicate) {
          for (const key of paths) next[key] = remap(next[key]);
          next.tabs = next.tabs.map(remap);
        }
        change(next, folder ? "" : to);
      },
    );
  }
  const actions = [
    ["Rename or move", "FilePenLine", () => rename(false)],
    ["Duplicate", "Copy", () => rename(true)],
    null,
    [
      "Delete",
      "Trash2",
      () =>
        request(
          "Delete " + basename(path) + "?",
          folder
            ? "All files in this folder will be removed."
            : "This file will be removed from the project.",
          null,
          "Delete",
          () => change(deletePath(p, path)),
        ),
    ],
  ];
  if (folder)
    actions.unshift(
      ["New file", "FilePlus2", () => create(false, path + "/")],
      ["New folder", "FolderPlus", () => create(true, path + "/")],
      null,
    );
  else {
    actions.unshift(
      ["Download file", "FileDown", () => download(path, p.files[path])],
      null,
    );
    if (isSource(path))
      actions.unshift([
        "Set as root",
        "FolderTree",
        () => {
          p.root = path;
          refresh();
          out.changed(true);
        },
      ]);
    if (isConfig(path))
      actions.unshift(
        [
          "Use configuration",
          "Settings2",
          () => {
            p.config = path;
            p.profile = "";
            refresh();
            out.changed(true);
          },
        ],
        [
          "Use transformations",
          "Workflow",
          () => {
            if (path === p.config) p.config = "";
            p.transformations = path;
            refresh();
            out.changed(true);
          },
        ],
      );
    if (isTemplate(path))
      actions.unshift([
        "Use template",
        "Braces",
        () => {
          p.template = path;
          refresh();
          out.changed(true);
        },
      ]);
  }
  menu(anchor, actions);
}
function create(folder = false, prefix = "", kind = "empty") {
  const type = options(
    el("select"),
    [
      ["empty", "Empty file"],
      ["config", "Starter YAML configuration"],
      ["transformations", "Standalone transformations"],
      ["template", "Jinja diagram template"],
    ],
    kind,
  );
  const names = {
    empty: "",
    config: "c2puml.yaml",
    transformations: "transformations.yaml",
    template: "layout.puml.j2",
  };
  const input = request(
    folder ? "New folder" : "New file",
    "Project path",
    prefix + names[kind],
    "Create",
    (path) => {
      const rules =
        type.value === "transformations" ||
        (type.value === "empty" && isTransformFile(path));
      if (rules && !isConfig(path))
        throw Error("Use a .yaml, .yml or .json file for transformations.");
      const text =
        {
          template: starterTemplate,
          config: starterConfig,
          transformations: /\.json$/i.test(path)
            ? '{"transformations": {"remove": {"functions": ["^internal_"]}}}\n'
            : "transformations:\n  remove:\n    functions: ['^internal_']\n",
        }[type.value] || "";
      const next = addPath(p, path, folder, text);
      if (!folder) {
        if (rules) next.transformations = path;
        else if (type.value === "config" || (!p.config && isConfig(path))) {
          next.config = path;
          next.profile = "";
        }
        if (
          type.value === "template" ||
          (!p.template && !p.config && isTemplate(path))
        )
          next.template = path;
      }
      change(next, folder ? "" : path);
    },
    folder ? null : field("Start with", type),
  );
  input.placeholder = folder ? "include" : "include/motor.h";
  type.onchange = () => {
    input.value = prefix + names[type.value];
    input.focus();
    input.select();
  };
}
$("#add").onclick = $("#firstFile").onclick = () => create();
$("#mkdir").onclick = () => create(true);
$("#editorMenu").onclick = (e) => fileMenu(e.currentTarget, p.active, false);
function newProject() {
  request("New project", "Project name", "Untitled", "Create", async (name) => {
    if (!name) throw Error("Enter a project name.");
    await switchProject({ name });
  });
}
function showExamples() {
  const d = modal("Example projects");
  const links = el("div", "startlinks");
  links.append(
    button("New project", "FilePlus2", newProject),
    button("Import project", "FolderUp", () => {
      d.close();
      $("#newImport").click();
    }),
  );
  d.append(links);
  const grid = el("div", "examples");
  examples.forEach(({ name, description }, i) => {
    const b = button(
      name,
      [
        "Settings2",
        "FileCode",
        "Workflow",
        "FileCode2",
        "Box",
        "FileCog",
        "Braces",
        "CodeXml",
        "FolderTree",
        "Files",
        "FolderTree",
      ][i],
      async () => {
        try {
          await switchProject(example(i));
          if (examples[i].slug) pane("output");
          d.close();
        } catch (e) {
          alert(e.message);
        }
      },
    );
    b.append(el("small", "", description));
    grid.append(b);
  });
  d.append(grid);
}
$("#examples").onclick = $("#firstExample").onclick = showExamples;
async function projects() {
  const d = modal("Projects on this device");
  d.append(button("New project", "Plus", newProject, "primary"));
  try {
    const list = el("div", "projects");
    d.append(list);
    for (const { id, name, updatedAt } of await listProjects()) {
      const row = el("div", "recent");
      const b = button(name, id === p.id ? "Check" : "FolderOpen", async () => {
        try {
          if (id !== p.id) await restoreProject(await loadProject(id));
          d.close();
        } catch (e) {
          d.append(el("p", "error", e.message));
        }
      });
      b.append(el("small", "", new Date(updatedAt).toLocaleString()));
      row.append(b);
      if (id !== p.id)
        row.append(
          small("Delete " + name, "Trash2", () =>
            request(
              "Delete " + name + "?",
              "This removes the saved workspace from this browser.",
              null,
              "Delete",
              async () => {
                await deleteProject(id, updatedAt);
                projects();
              },
            ),
          ),
        );
      list.append(row);
    }
  } catch (e) {
    d.append(el("p", "error", e.message));
  }
}
function projectMenu(e) {
  const items = [
    ["New project", "Plus", newProject],
    ["Open saved project", "FolderOpen", projects],
    ["Examples", "Blocks", showExamples],
    null,
    [
      "Rename project",
      "Pencil",
      () =>
        request("Rename project", "Project name", p.name, "Save", (name) => {
          if (!name) throw Error("Name required");
          p.name = name;
          $("#name").textContent = name;
          document.title = name + " · c2puml Studio";
          persist();
        }),
    ],
    [
      "Duplicate project",
      "Copy",
      () =>
        request(
          "Duplicate project",
          "Name",
          p.name + " copy",
          "Create",
          (name) => {
            if (!name) throw Error("Name required");
            return switchProject({
              ...p,
              id: crypto.randomUUID(),
              updatedAt: undefined,
              name,
            });
          },
        ),
    ],
    ["Export project ZIP", "FileArchive", saveZip],
  ];
  if (p.example != null)
    items.push(null, [
      "Reset example",
      "RotateCcw",
      () =>
        request(
          "Reset example?",
          "Edits and added files in this copy will be removed.",
          null,
          "Reset",
          () => mount({ ...example(p.example), id: p.id }),
        ),
    ]);
  menu(e.currentTarget, items);
}
$("#project").onclick = $("#actions").onclick = projectMenu;
function importMenu(anchor) {
  menu(anchor, [
    ["Add files or ZIP", "FileArchive", () => $("#picker").click()],
    ["Add folder", "FolderUp", () => $("#directory").click()],
    null,
    ["Import as new project", "PackageOpen", () => $("#newImport").click()],
  ]);
}
$("#import").onclick = $("#firstImport").onclick = (e) =>
  importMenu(e.currentTarget);
$("#drop").onclick = () => $("#picker").click();
$("#more").onclick = (e) =>
  menu(e.currentTarget, [
    ["New project", "Plus", newProject],
    ["Examples", "Blocks", showExamples],
    ["Import", "Upload", () => $("#picker").click()],
    ["Export", "Download", () => out.exportMenu($("#more"))],
    ["Switch theme", "Moon", () => $("#theme").click()],
    [
      "Documentation",
      "BookOpen",
      () => window.open("../", "_blank", "noopener"),
    ],
  ]);
async function receive(input, fresh = false) {
  const projectId = p.id;
  try {
    const incoming = await importFiles(input);
    const names = Object.keys(incoming.files);
    if (!names.length && !incoming.folders.length)
      throw Error("No supported UTF-8 files found.");
    const msg = `Added ${names.length} ${names.length === 1 ? "file" : "files"}${incoming.skipped.length ? " · Skipped " + incoming.skipped.length + " unsupported entries" : ""}`;
    const apply = async (overwrite) => {
      if (projectId !== p.id)
        throw Error("The active project changed. Please import again.");
      const next = mergeFiles(fresh ? defaults() : p, incoming, overwrite);
      if (!next.config)
        next.config =
          // ZIP and folder order can put a dependency before the project.
          names
            .filter((v) => /(^|\/)c2puml\.(ya?ml|json)$/i.test(v))
            .sort((a, b) => a.split("/").length - b.split("/").length)[0] ||
          names.find(
            (v) =>
              isConfig(v) &&
              /^\s*(source_folders|render|project_name|profiles):/m.test(
                incoming.files[v],
              ),
          ) ||
          "";
      // An imported configuration may already extend a rule file. In that case
      // let the user opt in to an additional stage through Generation settings.
      if (!next.config && !next.transformations) {
        const rules = names.filter(isTransformFile);
        if (rules.length === 1) next.transformations = rules[0];
      }
      const restoring = (fresh || !keys().length) && incoming.studio;
      if (restoring) Object.assign(next, restoring);
      const first = restoring?.active || names.find(isSource) || names[0];
      if (fresh) {
        next.name = (input[0]?.name || "Imported project").replace(
          /\.zip$/i,
          "",
        );
        next.active = first || "";
        await switchProject(next);
      } else change(next, first);
      notice(msg);
    };
    try {
      await apply(false);
    } catch (e) {
      if (!e.conflicts) throw e;
      request(
        "Replace existing files?",
        e.conflicts.slice(0, 6).join(", ") +
          (e.conflicts.length > 6
            ? " and " + (e.conflicts.length - 6) + " others"
            : "") +
          " will be overwritten.",
        null,
        "Replace",
        () => apply(true),
      );
    }
  } catch (e) {
    notice(e.message);
  }
}
for (const input of $$("input[type=file]"))
  input.onchange = () => {
    const files = Array.from(input.files);
    input.value = "";
    if (files.length) receive(files, input.id === "newImport");
  };
let dragDepth = 0;
function endDrag() {
  dragDepth = 0;
  $("#drag").hidden = true;
}
window.addEventListener("dragenter", (e) => {
  if (e.dataTransfer.types.includes("Files")) {
    dragDepth++;
    $("#drag").hidden = false;
  }
});
window.addEventListener("dragleave", () => {
  if (--dragDepth <= 0) endDrag();
});
window.addEventListener("dragover", (e) => {
  if (e.dataTransfer.types.includes("Files")) e.preventDefault();
});
window.addEventListener(
  "drop",
  (e) => {
    if (!e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    e.stopPropagation();
    endDrag();
    receive(e.dataTransfer);
  },
  true,
);
async function saveZip() {
  try {
    download(p.name.replace(/[\\/:?*"<>|]/g, "-") + ".zip", await exportZip(p));
    if (unsaved) await flush();
  } catch (e) {
    notice(e.message);
  }
}
$("#root").onchange = (e) => {
  p.root = e.target.value;
  persist();
  out.changed(true);
};
$("#profile").onchange = (e) => {
  p.profile = e.target.value;
  syncExampleLink();
  if (p.active === p.config) {
    editor.profile = p.profile;
    if (editor.form) editor.toggle(true);
  }
  persist();
  out.changed(true);
};
$("#configure").onclick = () => {
  const d = modal("Generation settings"),
    form = el("form");
  const config = options(
    el("select"),
    [["", "No configuration"], ...keys().filter(isConfig)],
    p.config,
  );
  const profile = el("select");
  const transformations = el("select");
  function update() {
    const names = profileNames(p, config.value);
    options(
      profile,
      [["", "Base settings"], ...names],
      config.value === p.config ? p.profile : "",
    );
    profile.disabled = !names.length;
    options(
      transformations,
      [
        ["", "No additional transformations"],
        ...keys().filter((path) => isConfig(path) && path !== config.value),
      ],
      transformations.options.length
        ? transformations.value
        : p.transformations,
    );
  }
  update();
  config.onchange = update;
  const template = options(
    el("select"),
    [["", "Use configuration or default"], ...keys().filter(isTemplate)],
    p.template,
  );
  const controls = el("div", "controls");
  function apply() {
    p.config = config.value;
    p.transformations = transformations.value;
    p.profile = profile.value;
    p.template = template.value;
    d.close();
    refresh();
    out.changed(true);
  }
  const edit = button("Edit config", "FileCog", () => {
    apply();
    if (p.config) {
      openFile(p.config);
      editor.toggle(true);
    } else create(false, "", "config");
  });
  controls.append(
    edit,
    button("New template", "Braces", () => {
      d.close();
      create(false, "", "template");
    }),
    button("Apply", null, apply, "primary"),
  );
  form.append(
    field("Configuration", config),
    field("Profile", profile),
    field("Transformation file", transformations),
    field("Template override", template),
    controls,
  );
  d.append(form);
};
$("#toggleFiles").onclick = () => document.body.classList.toggle("collapsed");
$("#expand").onclick = () => {
  const open = document.body.classList.toggle("expanded");
  $("#expand").replaceChildren(icon(open ? "Minimize2" : "Maximize2"));
  $("#expand").title = open ? "Restore split view" : "Expand output";
};
const split = $("#split");
function resize(x) {
  let box = $("#editor").getBoundingClientRect();
  const width = innerWidth - box.left;
  document.body.style.setProperty(
    "--editor",
    Math.min(width - 340, Math.max(285, x - box.left)) + "px",
  );
}
split.onpointerdown = (e) => {
  split.setPointerCapture(e.pointerId);
  e.preventDefault();
};
split.onpointermove = (e) => {
  if (split.hasPointerCapture(e.pointerId)) resize(e.clientX);
};
split.ondblclick = () => document.body.style.removeProperty("--editor");
split.onkeydown = (e) => {
  if (["ArrowLeft", "ArrowRight"].includes(e.key))
    resize(
      split.getBoundingClientRect().x + (e.key === "ArrowRight" ? 16 : -16),
    );
};
window.addEventListener("resize", split.ondblclick);
document.addEventListener(
  "keydown",
  (e) => {
    if ($("#dialog").open) return;
    if (e.key === "Escape" && document.body.classList.contains("expanded"))
      $("#expand").click();
    if (!e.ctrlKey && !e.metaKey) return;
    if (e.key === "Enter") {
      e.preventDefault();
      out.run();
    }
    if (e.key.toLowerCase() === "s") {
      e.preventDefault();
      flush();
    }
    if (e.key.toLowerCase() === "b") {
      e.preventDefault();
      $("#toggleFiles").click();
    }
  },
  true,
);
async function start() {
  const params = new URLSearchParams(location.search);
  const index = examples.findIndex(
    (item) => item.slug && item.slug === params.get("example"),
  );
  if (index >= 0) {
    // A public link creates an independent copy. Its own history entry
    // remembers the local copy across reloads without exposing its ID.
    let savedCopy;
    if (history.state?.studioExample) {
      try {
        savedCopy = await loadProject(history.state.studioExample);
      } catch {
        notice("Local projects unavailable. Export your work as ZIP.");
      }
    }
    if (savedCopy?.example === index) await restoreProject(savedCopy);
    else {
      const next = example(index);
      const requested = params.get("profile");
      if (profileNames(next).includes(requested)) next.profile = requested;
      mount(next);
    }
    pane("output");
    return;
  }
  try {
    const recent = (await listProjects())[0];
    if (recent) {
      await restoreProject(await loadProject(recent.id));
      return;
    }
  } catch (e) {
    notice("Local projects unavailable. Export your work as ZIP.");
  }
  mount(example(0));
}
start();
