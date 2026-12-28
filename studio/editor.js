import { basicSetup } from "codemirror";
import { EditorState, Compartment } from "@codemirror/state";
import { EditorView, keymap } from "@codemirror/view";
import { indentWithTab, undo, redo } from "@codemirror/commands";
import { cpp } from "@codemirror/lang-cpp";
import { yaml } from "@codemirror/lang-yaml";
import { json } from "@codemirror/lang-json";
import { python } from "@codemirror/lang-python";
import {
  StreamLanguage,
  syntaxHighlighting,
  HighlightStyle,
  indentUnit,
} from "@codemirror/language";
import { tags } from "@lezer/highlight";
import { jinja2 } from "@codemirror/legacy-modes/mode/jinja2";
import { oneDark } from "@codemirror/theme-one-dark";
import { $, el, icon, notice } from "./ui.js";
import { showSettings } from "./settings.js";
export const isConfig = (path) => /\.(ya?ml|json)$/i.test(path);
export const isTemplate = (path) =>
  /\.(j2|jinja2?|puml|plantuml|tpl)$/i.test(path);
export const isSource = (path) => /\.(c|h|cc|cpp|hpp|cxx|hxx)$/i.test(path);
export const basename = (p) => p.split("/").pop();
function language(path) {
  if (isSource(path)) return ["C", cpp()];
  if (/\.json$/i.test(path)) return ["JSON", json()];
  if (isConfig(path)) return ["YAML", yaml()];
  if (isTemplate(path)) return ["Jinja", StreamLanguage.define(jinja2)];
  if (/\.py$/i.test(path)) return ["Python", python()];
  return ["Text", []];
}
export function fileIcon(path) {
  if (isSource(path))
    return el(
      "b",
      /\.h/i.test(path) ? "letter header" : "letter",
      /\.h/i.test(path) ? "H" : "C",
    );
  return icon(
    isConfig(path) ? "FileCog" : isTemplate(path) ? "Braces" : "FileText",
  );
}
const light = syntaxHighlighting(
  HighlightStyle.define([
    {
      tag: [
        tags.keyword,
        tags.modifier,
        tags.definitionKeyword,
        tags.controlKeyword,
      ],
      color: "#803cc6",
      fontWeight: "550",
    },
    {
      tag: [tags.number, tags.bool, tags.constant(tags.variableName)],
      color: "#ae490e",
    },
    {
      tag: [tags.typeName, tags.standard(tags.typeName), tags.className],
      color: "#087973",
    },
    {
      tag: [
        tags.function(tags.variableName),
        tags.definition(tags.variableName),
      ],
      color: "#234fc9",
    },
    {
      tag: [tags.meta, tags.processingInstruction, tags.macroName],
      color: "#9050bc",
    },
    { tag: tags.string, color: "#137f51" },
    { tag: tags.comment, color: "#718099", fontStyle: "italic" },
  ]),
);
const theme = new Compartment();
const colors = () =>
  document.documentElement.dataset.theme === "dark" ? oneDark : light;
export class Editor {
  constructor(change) {
    this.change = change;
    this.states = new Map();
    this.view = new EditorView({ parent: $("#code") });
    $("#undo").onclick = () => undo(this.view);
    $("#redo").onclick = () => redo(this.view);
    $("#formToggle").onclick = () => this.toggle(!this.form);
  }
  clear() {
    this.states.clear();
    this.path = "";
    this.form = false;
  }
  recolor() {
    this.view.dispatch({ effects: theme.reconfigure(colors()) });
  }
  updatePosition() {
    const { doc, selection } = this.view.state;
    const pos = selection.main.head,
      line = doc.lineAt(pos);
    // A tab counts as one character, as does a UTF-16 surrogate pair.
    const prefix = line.text.slice(0, pos - line.from);
    const column = prefix.replace(/[\u{10000}-\u{10ffff}]/gu, "_").length + 1;
    $("#position").textContent = this.path
      ? `Ln ${line.number}, Col ${column}`
      : "";
  }
  open(path, text, profile = "", budget = 8388608) {
    this.budget = budget;
    if (this.path) this.states.set(this.path, this.view.state);
    this.path = path;
    this.profile = profile;
    $("#empty").hidden = !!path;
    $("#pathbar").hidden = !path;
    $("#formToggle").hidden = !isConfig(path);
    const crumbs = $("#path");
    crumbs.replaceChildren();
    path.split("/").forEach((part, i) => {
      if (i) crumbs.append(icon("ChevronRight"));
      crumbs.append(el("span", "", part));
    });
    const [name, lang] = language(path);
    $("#language").textContent = path ? name : "";
    let state = this.states.get(path);
    if (!state || state.doc.toString() !== text.replace(/\r\n/g, "\n")) {
      state = EditorState.create({
        doc: text,
        extensions: [
          basicSetup,
          theme.of(colors()),
          lang,
          indentUnit.of("    "),
          keymap.of([indentWithTab]),
          EditorView.contentAttributes.of({
            "aria-label": "Edit " + path,
            spellcheck: "false",
            autocapitalize: "off",
          }),
          EditorState.changeFilter.of((tr) => {
            if (!tr.docChanged) return true;
            if (tr.newDoc.length > 1048576) {
              notice("Edits must fit in a 1 MiB file.");
              return false;
            }
            const value = tr.newDoc.toString();
            const bytes = new TextEncoder().encode(value).length;
            if (bytes > this.budget) {
              notice("Project exceeds the 8 MiB limit.");
              return false;
            }
            if (
              value.includes("\0") ||
              /[\ud800-\udfff]/u.test(value) ||
              bytes > 1048576
            ) {
              notice("Use UTF-8 text up to 1 MiB per file.");
              return false;
            }
            return true;
          }),
          EditorView.updateListener.of((u) => {
            if (u.docChanged && this.path) this.change(u.state.doc.toString());
            if (u.selectionSet || u.docChanged) this.updatePosition();
          }),
        ],
      });
    }
    this.view.setState(state);
    this.recolor();
    this.updatePosition();
    this.toggle(false);
  }
  toggle(form) {
    this.form = form;
    $("#form").hidden = !form;
    $("#code").hidden = form || !this.path;
    $("#undo").hidden = $("#redo").hidden = form;
    $("#formToggle span").textContent = form ? "Code" : "Form";
    if (form)
      showSettings($("#form"), {
        text: this.view.state.doc.toString(),
        path: this.path,
        profile: this.profile,
        onChange: (text) =>
          this.view.dispatch({
            changes: { from: 0, to: this.view.state.doc.length, insert: text },
          }),
      });
    else this.view.requestMeasure();
  }
  jump(n, column = 1) {
    this.toggle(false);
    const doc = this.view.state.doc;
    const line = doc.line(Math.min(Math.max(1, n || 1), doc.lines));
    // Parser columns count Unicode code points. CodeMirror uses UTF-16 offsets.
    let pos = line.from;
    for (const char of line.text) {
      if (--column <= 0) break;
      pos += char.length;
    }
    this.view.dispatch({ selection: { anchor: pos }, scrollIntoView: true });
    this.view.focus();
  }
}
