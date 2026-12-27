import { checkSize } from "./workspace/model.js";
import { isMap, isScalar, isSeq, parseDocument } from "yaml";

// Mutate nodes in the selected layer only. Materializing a merged configuration
// here would copy defaults into every profile and discard unexposed settings.
export function configView(text, path, profile) {
  const json = /\.json$/i.test(path);
  const source = text.replace(/^\uFEFF/, "");
  if (json && source.trim())
    JSON.parse(source, (_, value) => {
      if (
        typeof value === "number" &&
        (!Number.isFinite(value) ||
          (Number.isInteger(value) && !Number.isSafeInteger(value)))
      ) {
        throw new Error(
          "Edit large numeric constants in Code to preserve their precision.",
        );
      }
      return value;
    });
  const doc = parseDocument(source, { intAsBigInt: !json });
  if (doc.errors.length) throw doc.errors[0];
  if (!doc.contents) doc.contents = doc.createNode({});
  if (!isMap(doc.contents))
    throw new Error("The configuration must be a mapping.");
  const layer = profile ? ["profiles", profile] : [];
  const selected = doc.getIn(layer, true);
  if (!isMap(selected))
    throw new Error(`Profile “${profile}” is not defined in this file.`);
  const defines = new Set();
  for (const section of [doc.contents, selected]) {
    for (const key of ["render", "defines"]) {
      if (section.has(key) && !isMap(section.get(key)))
        throw new Error(`Expected a mapping for ${key}.`);
    }
    for (const pair of section.get("defines")?.items || []) {
      if (/^[A-Za-z_]\w*$/.test(pair.key.value))
        defines.add(String(pair.key.value));
    }
  }

  function get(key, fallback) {
    const keys = key.split(".");
    const target = [...layer, ...keys];
    const node = doc.getIn(doc.hasIn(target) ? target : keys, true);
    if (node === undefined) return fallback;
    if (isScalar(node)) return node.value;
    if (isSeq(node) && node.items.every((item) => isScalar(item)))
      return node.items.map((item) => item.value);
    throw new Error(`Edit ${key} in Code.`);
  }

  function write(key, value) {
    const next = doc.clone();
    const target = [...layer, ...key.split(".")];
    // Changing an anchor would also edit aliases elsewhere in the document.
    for (let i = 0; i <= target.length; i++) {
      if (next.getIn(target.slice(0, i), true)?.anchor)
        throw new Error("Edit shared YAML anchors in Code.");
    }
    const current = next.getIn(target, true);
    if (value === undefined) next.deleteIn(target);
    else if (Array.isArray(value) && isSeq(current)) {
      // Retain comments on the list and each retained item.
      current.items = value.map(
        (v) => current.items.find((item) => item.value === v) || stringNode(v),
      );
    } else if (Array.isArray(value)) {
      const sequence = next.createNode([]);
      sequence.flow = true;
      sequence.items = value.map(stringNode);
      next.setIn(target, sequence);
    } else if (typeof value === "string" && !current) {
      next.setIn(target, stringNode(value));
    } else {
      next.setIn(target, value);
      if (typeof value === "string" && key === "project_name")
        current.type = "QUOTE_DOUBLE";
    }
    function stringNode(v) {
      const node = next.createNode(v);
      // PyYAML resolves plain ON/OFF and yes/no as booleans.
      if (
        key === "project_name" ||
        key === "source_folders" ||
        key === "render.roots"
      )
        node.type = "QUOTE_DOUBLE";
      return node;
    }
    const result = json
      ? JSON.stringify(next.toJS(), null, 2) + "\n"
      : next.toString({ lineWidth: 0, flowCollectionPadding: false });
    return (
      (text.startsWith("\uFEFF") ? "\uFEFF" : "") +
      (text.includes("\r\n") ? result.replaceAll("\n", "\r\n") : result)
    );
  }

  return { get, write, defines, extendsFile: doc.has("extends") };
}

function element(parent, tag, text, className) {
  const el = document.createElement(tag);
  if (text) el.textContent = text;
  if (className) el.className = className;
  parent.append(el);
  return el;
}

export function showSettings(container, { text, path, profile, onChange }) {
  container.replaceChildren();
  const panel = element(container, "div", "", "settings");
  const error = element(panel, "div", "", "error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  let view;
  function report(e) {
    error.hidden = false;
    error.textContent = e.message;
    error.scrollIntoView({ block: "nearest" });
  }
  function commit(key, value) {
    const output = view.write(key, value);
    checkSize(path, new TextEncoder().encode(output).length, 0);
    const updated = configView(output, path, profile);
    onChange(output);
    view = updated;
    error.hidden = true;
  }

  function section(title) {
    const fieldset = element(panel, "fieldset");
    element(fieldset, "legend", title);
    return fieldset;
  }
  function checkbox(parent, label, key, initial, action) {
    const field = element(parent, "label", "", "check");
    const input = element(field, "input");
    input.type = "checkbox";
    input.checked = initial;
    input.name = key;
    field.append(label);
    input.onchange = () => {
      try {
        action(input.checked);
      } catch (e) {
        input.checked = !input.checked;
        report(e);
      }
    };
  }
  function toggle(parent, key, label, fallback = false) {
    const value = view.get(key, fallback);
    checkbox(
      parent,
      label,
      key,
      value === true || /^(yes|on)$/i.test(value),
      (checked) => commit(key, checked),
    );
  }
  function field(parent, key, label, fallback, choices) {
    const value = view.get(key, fallback);
    const list = Array.isArray(fallback);
    const number = typeof fallback === "number";
    const tag = choices ? "select" : list ? "textarea" : "input";
    const input = element(element(parent, "label", label), tag);
    input.name = key;
    if (choices) {
      for (const [id, title] of Object.entries(choices))
        element(input, "option", title).value = id;
    }
    if (number) {
      input.type = "number";
      input.min = 0;
      input.step = 1;
    }
    if (list) {
      if (!Array.isArray(value)) throw new Error(`${key} must be a list.`);
      input.rows = Math.max(2, Math.min(value.length, 5));
    }
    input.value = list ? value.join("\n") : value;
    input.onchange = () => {
      try {
        const raw = input.value.trim();
        let next = raw || undefined;
        if (number && raw) {
          next = Number(raw);
          if (!Number.isSafeInteger(next) || next < 0)
            throw new Error("Enter a non-negative integer.");
        }
        if (list && raw)
          next = raw
            .split("\n")
            .map((line) => line.trim())
            .filter(Boolean);
        commit(key, next);
        if (!raw) {
          const inherited = view.get(key, fallback);
          input.value = list ? inherited.join("\n") : inherited;
        }
      } catch (e) {
        report(e);
      }
    };
  }
  function checklist(key, title, labels) {
    const options = Object.keys(labels);
    const group = element(section(title), "div", "", "fields");
    const selected = view.get(key, options);
    if (!Array.isArray(selected) || selected.some((v) => !options.includes(v)))
      throw new Error(`Check ${key} in Code.`);
    for (const name of options) {
      checkbox(group, labels[name], key, selected.includes(name), (checked) => {
        const active = view.get(key, options);
        const next = active.filter((v) => v !== name);
        if (checked) next.push(name);
        // Keep custom ordering. For a default list, toggling a box twice
        // should also restore the default order.
        if (
          active.every(
            (v, i) => !i || options.indexOf(v) > options.indexOf(active[i - 1]),
          )
        ) {
          next.sort((a, b) => options.indexOf(a) - options.indexOf(b));
        }
        commit(key, next);
      });
    }
  }

  try {
    view = configView(text, path, profile);
    if (view.extendsFile)
      element(
        panel,
        "p",
        "Inherited values from other files are applied at generation time. The form shows local settings and defaults.",
        "hint",
      );
    const project = section(profile ? `Profile · ${profile}` : "Project");
    field(project, "project_name", "Project name", "");
    field(project, "source_folders", "Source folders · one per line", []);
    toggle(project, "recursive_search", "Search subfolders", true);
    const diagram = section("Diagram");
    field(diagram, "render.scope", "Scope", "file", {
      file: "One per root",
      project: "Combined project",
    });
    field(diagram, "render.roots", "Root patterns · one per line", ["*.c"]);
    field(diagram, "include_depth", "Include depth", 1);
    toggle(diagram, "always_show_includes", "Show filtered headers");
    const flags = [...view.defines].filter(
      (name) => typeof view.get("defines." + name) === "boolean",
    );
    if (flags.length) {
      const macros = section("Build flags");
      for (const flag of flags) toggle(macros, "defines." + flag, flag);
    }
    const members = section("Members");
    field(members, "render.visibility", "Visibility", "all", {
      all: "All",
      public: "Public",
      private: "Private",
    });
    field(members, "render.member_order", "Order", "name", {
      name: "Alphabetical",
      source: "Source order",
    });
    toggle(members, "render.group_by_visibility", "Group by visibility", true);
    toggle(members, "hide_macro_values", "Hide macro values");
    checklist("render.sections", "Sections", {
      macros: "Macros",
      globals: "Globals",
      functions: "Functions",
    });
    checklist("render.kinds", "Nodes", {
      source: "Sources",
      header: "Headers",
      struct: "Structs",
      enum: "Enums",
      alias: "Aliases",
      union: "Unions",
    });
    checklist("render.relationships", "Relationships", {
      include: "Includes",
      declares: "Declares",
      uses: "Uses",
      contains: "Contains",
    });
  } catch (e) {
    panel.replaceChildren(error);
    report(e);
  }
}
