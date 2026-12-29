import "./viz-global.js";
import "./themes.js";
import { renderToString } from "./plantuml.js";
import { DOMImplementation, DOMParser, XMLSerializer } from "@xmldom/xmldom";
import { cleanSvg } from "./svg.js";

// The TeaVM engine builds an SVG document and measures text, even when
// rendering to a string. Supply those APIs without an HTML document, script
// loader, filesystem or remote renderer in this dedicated worker.
const doc = new DOMImplementation().createDocument(null, "root", null);
const makeElement = doc.createElementNS.bind(doc);
const ctx = new OffscreenCanvas(1, 1).getContext("2d");
doc.body = doc.documentElement;
doc.createElement = (tag) => {
  if (tag === "canvas") return new OffscreenCanvas(1, 1);
  throw new Error("Unsupported PlantUML resource.");
};
doc.createElementNS = (ns, tag) => {
  const el = makeElement(ns, tag);
  if (tag === "svg") el.style = {};
  if (tag === "text") {
    el.getBBox = () => {
      const size = parseFloat(el.getAttribute("font-size")) || 14;
      ctx.font = size + "px " + el.getAttribute("font-family");
      const metrics = ctx.measureText(el.textContent);
      const ascent = metrics.fontBoundingBoxAscent || size * 0.8;
      const descent = metrics.fontBoundingBoxDescent || size * 0.2;
      return {
        x: 0,
        y: -ascent,
        width: metrics.width,
        height: ascent + descent,
      };
    };
  }
  return el;
};

Object.assign(globalThis, {
  window: globalThis,
  document: doc,
  DOMParser,
  XMLSerializer,
  PLANTUML_STDLIB_LOADER: (_name, _ok, fail) =>
    fail("External libraries are disabled."),
});

const maxSvgSize = 8192;

function onError(error) {
  const message = String(error.message || error).slice(0, 512);
  postMessage({
    error: message.includes("Diagram too large for browser rendering:")
      ? `Preview exceeds ${maxSvgSize} pixels per side. Narrow the view or export PlantUML.`
      : message,
  });
}

self.onmessage = ({ data }) => {
  renderToString(
    data.split(/\r?\n/),
    (svg) => {
      try {
        postMessage({ svg: cleanSvg(svg) });
      } catch (error) {
        onError(error);
      }
    },
    onError,
    { maxSvgSize },
  );
};
