import {
  createElement,
  FolderOpen,
  Folder,
  ChevronDown,
  ChevronRight,
  Blocks,
  Upload,
  Download,
  Moon,
  Sun,
  BookOpen,
  Play,
  Square,
  Files,
  CodeXml,
  Workflow,
  Ellipsis,
  FilePlus2,
  FolderPlus,
  CloudUpload,
  PanelLeft,
  SlidersHorizontal,
  Undo2,
  Redo2,
  FileCode2,
  Maximize2,
  Minimize2,
  Minus,
  Plus,
  Scan,
  Copy,
  CircleCheck,
  TriangleAlert,
  CircleX,
  X,
  File,
  FileJson,
  Braces,
  FileText,
  Trash2,
  Pencil,
  RotateCcw,
  FileArchive,
  FolderInput,
  FolderUp,
  FileImage,
  Check,
  LoaderCircle,
  Terminal,
  Settings2,
  FileCog,
  FileCode,
  Monitor,
  Save,
  BookOpenText,
  FileDown,
  Printer,
  FolderTree,
  ArrowRight,
  FilePenLine,
  PackageOpen,
  PanelTop,
  Box,
} from "lucide";
const icons = {
  FolderOpen,
  Folder,
  ChevronDown,
  ChevronRight,
  Blocks,
  Upload,
  Download,
  Moon,
  Sun,
  BookOpen,
  Play,
  Square,
  Files,
  CodeXml,
  Workflow,
  Ellipsis,
  FilePlus2,
  FolderPlus,
  CloudUpload,
  PanelLeft,
  SlidersHorizontal,
  Undo2,
  Redo2,
  FileCode2,
  Maximize2,
  Minimize2,
  Minus,
  Plus,
  Scan,
  Copy,
  CircleCheck,
  TriangleAlert,
  CircleX,
  X,
  File,
  FileJson,
  Braces,
  FileText,
  Trash2,
  Pencil,
  RotateCcw,
  FileArchive,
  FolderInput,
  FolderUp,
  FileImage,
  Check,
  LoaderCircle,
  Terminal,
  Settings2,
  FileCog,
  FileCode,
  Monitor,
  Save,
  BookOpenText,
  FileDown,
  Printer,
  FolderTree,
  ArrowRight,
  FilePenLine,
  PackageOpen,
  PanelTop,
  Box,
};
export const $ = (selector) => document.querySelector(selector);
export const $$ = (selector) => [...document.querySelectorAll(selector)];
export function el(tag, cls = "", text = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
export function icon(name) {
  return createElement(icons[name], {
    width: 16,
    height: 16,
    "aria-hidden": "true",
    "stroke-width": 1.8,
    class: name,
  });
}
export function button(text, ico, fn, cls = "") {
  const b = el("button", cls);
  b.type = "button";
  if (ico) b.append(icon(ico));
  if (text) b.append(el("span", "", text));
  b.onclick = fn;
  return b;
}
export function small(title, ico, fn) {
  const b = button("", ico, fn, "icon");
  b.title = title;
  b.setAttribute("aria-label", title);
  return b;
}
export function init() {
  for (const tag of $$("[data-i]")) tag.replaceWith(icon(tag.dataset.i));
  for (const b of $$("button[title]"))
    if (!b.textContent.trim()) b.setAttribute("aria-label", b.title);
}
let timeout;
export function notice(text) {
  const n = $("#notice");
  n.textContent = text;
  n.hidden = false;
  clearTimeout(timeout);
  timeout = setTimeout(() => (n.hidden = true), 4200);
}
const menuRoot = $("#menu");
export function menu(anchor, items) {
  const rect = anchor.getBoundingClientRect();
  menuRoot.replaceChildren();
  menuRoot.hidden = false;
  for (const item of items) {
    if (!item) {
      menuRoot.append(el("hr"));
      continue;
    }
    const [label, ico, fn, disabled] = item;
    const b = button(label, ico, () => {
      menuRoot.hidden = true;
      fn();
    });
    b.disabled = !!disabled;
    b.setAttribute("role", "menuitem");
    menuRoot.append(b);
  }
  const { width, height } = menuRoot.getBoundingClientRect();
  menuRoot.style.left =
    Math.max(6, Math.min(innerWidth - width - 6, rect.left)) + "px";
  menuRoot.style.top =
    Math.max(
      6,
      rect.bottom + height + 6 < innerHeight
        ? rect.bottom + 4
        : rect.top - height - 4,
    ) + "px";
  menuRoot.querySelector("button:not(:disabled)")?.focus();
  // The shared popup may already contain a different menu when work finishes.
  const first = menuRoot.firstChild;
  return () => {
    if (menuRoot.firstChild === first) menuRoot.hidden = true;
  };
}
document.addEventListener("pointerdown", (e) => {
  if (!menuRoot.contains(e.target)) menuRoot.hidden = true;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") menuRoot.hidden = true;
});
window.addEventListener("resize", () => {
  menuRoot.hidden = true;
});
export function modal(title) {
  const d = $("#dialog");
  d.replaceChildren();
  const h = el("div", "heading");
  h.append(
    el("h2", "", title),
    small("Close", "X", () => d.close()),
  );
  d.append(h);
  if (!d.open) d.showModal();
  return d;
}
export function field(caption, node) {
  const row = el("label", "field");
  row.append(el("span", "", caption), node);
  return row;
}
export function options(sel, values, current) {
  sel.replaceChildren(
    ...values.map((v) =>
      Array.isArray(v) ? new Option(v[1], v[0]) : new Option(v, v),
    ),
  );
  sel.value = current;
  if (sel.selectedIndex < 0) sel.selectedIndex = 0;
  return sel;
}
export function request(title, caption, initial, action, accept, extra = null) {
  const d = modal(title);
  const form = el("form");
  const input = el("input");
  input.value = initial;
  if (extra) form.append(extra);
  if (initial !== null) {
    input.required = true;
    form.append(field(caption, input));
  } else form.append(el("p", "", caption));
  const error = el("div", "error");
  const controls = el("div", "controls");
  const submit = el("button", "primary", action);
  submit.type = "submit";
  controls.append(
    button("Cancel", null, () => d.close()),
    submit,
  );
  form.append(error, controls);
  d.append(form);
  form.onsubmit = async (e) => {
    e.preventDefault();
    submit.disabled = true;
    try {
      await accept(input.value.trim());
      if (form.isConnected) d.close();
    } catch (e) {
      error.textContent = e.message;
      submit.disabled = false;
    }
  };
  if (initial !== null) {
    input.focus();
    input.select();
  }
  return input;
}
export function download(name, data, type = "text/plain;charset=utf-8") {
  const link = el("a");
  link.href = URL.createObjectURL(
    data instanceof Blob ? data : new Blob([data], { type }),
  );
  link.download = name.split("/").pop();
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}
