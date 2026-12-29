import { DOMImplementation, DOMParser, XMLSerializer } from "@xmldom/xmldom";

const NS = "http://www.w3.org/2000/svg";
const shapes = new Set(
  "svg g defs rect circle ellipse line polyline polygon path text tspan title desc linearGradient radialGradient stop".split(
    " ",
  ),
);
const attributes = new Set(
  (
    "id class version width height viewBox x y x1 y1 x2 y2 rx ry r cx cy d points transform " +
    "stroke-width stroke-linecap stroke-linejoin stroke-dasharray stroke-dashoffset stroke-opacity " +
    "opacity fill-opacity fill-rule offset stop-opacity font-family font-size font-style font-weight " +
    "dominant-baseline text-anchor text-decoration textLength lengthAdjust"
  ).split(" "),
);
const paints = new Set(["fill", "stroke", "stop-color"]);

// Exported SVG files may later be opened as standalone documents. Rebuild
// passive geometry and text only. Keep linked labels but drop their links,
// processing instructions (including embedded sources), scripts and CSS.
function copyShape(node, target, doc) {
  if (node.nodeType === 3) {
    target.appendChild(doc.createTextNode(node.data));
    return;
  }
  if (node.nodeType !== 1 || node.namespaceURI !== NS) return;
  const tag = node.tagName === "a" ? "g" : node.tagName;
  if (!shapes.has(tag)) return;
  const out = doc.createElementNS(NS, tag);
  target.appendChild(out);
  for (const { name, value } of Array.from(node.attributes)) {
    if (
      attributes.has(name) ||
      (paints.has(name) &&
        /^(?:#[0-9a-f]{3,8}|[a-z]+|url\(#[\w-]+\))$/i.test(value))
    ) {
      out.setAttribute(name, value);
    }
  }
  if (tag === "text") out.setAttribute("xml:space", "preserve");
  for (let child = node.firstChild; child; child = child.nextSibling)
    copyShape(child, out, doc);
}

export function cleanSvg(svg) {
  if (svg.length > 8 * 1024 * 1024 || new Blob([svg]).size > 8 * 1024 * 1024)
    throw new Error("SVG preview exceeds 8 MiB. Narrow the view or export PlantUML.");
  const root = new DOMParser().parseFromString(
    svg,
    "image/svg+xml",
  ).documentElement;
  if (root.tagName !== "svg" || root.namespaceURI !== NS)
    throw new Error("Invalid PlantUML image.");

  // PlantUML reports syntax errors through the success callback as an image.
  const text = root.getElementsByTagName("text");
  if (
    text[0]?.textContent.startsWith("PlantUML version ") &&
    text[1]?.textContent.startsWith("[From ")
  ) {
    const line = text[1]?.textContent.match(/line (\d+)/)?.[1];
    const reason = text[text.length - 1].textContent.trim();
    throw new Error(`PlantUML${line ? " line " + line : ""}: ${reason}`);
  }
  const doc = new DOMImplementation().createDocument(null, null, null);
  copyShape(root, doc, doc);
  return new XMLSerializer().serializeToString(doc);
}
