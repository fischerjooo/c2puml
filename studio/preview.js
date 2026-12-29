import { $, download, notice } from "./ui.js";
import { renderDiagram, cancelDiagram } from "./diagram/index.js";
const surface = $("#surface"),
  img = $("#preview");
let zoom = 1,
  x = 0,
  y = 0,
  fitted = true,
  svg = "",
  pending = 0;
function draw() {
  img.style.transform = `translate(-50%, -50%) translate(${x}px, ${y}px) scale(${zoom})`;
  $("#percent").textContent = Math.round(zoom * 100) + "%";
}
function fit() {
  // A new image may load in the text view. Let ResizeObserver fit it on reveal.
  fitted = true;
  if (!img.naturalWidth || !surface.clientWidth) return;
  x = 0;
  y = 0;
  zoom = Math.min(
    1.65,
    (surface.clientWidth - 48) / img.naturalWidth,
    (surface.clientHeight - 100) / img.naturalHeight,
  );
  zoom = Math.max(0.01, zoom);
  draw();
}
function scale(value, originX = 0, originY = 0) {
  fitted = false;
  const next = Math.max(0.01, Math.min(8, value));
  x = originX + ((x - originX) * next) / zoom;
  y = originY + ((y - originY) * next) / zoom;
  zoom = next;
  draw();
}
new ResizeObserver(() => {
  if (fitted) fit();
}).observe(surface);
$("#fit").onclick = fit;
$("#minus").onclick = () => scale(zoom / 1.2);
$("#plus").onclick = () => scale(zoom * 1.2);
$("#percent").onclick = () => {
  x = y = 0;
  scale(1);
};
// The image is centered above the toolbar. Measure its unpanned center
// once per gesture so CSS controls the placement, even on small screens.
function center() {
  const box = img.getBoundingClientRect();
  return { x: box.left + box.width / 2 - x, y: box.top + box.height / 2 - y };
}
surface.onwheel = (e) => {
  e.preventDefault();
  const origin = center();
  scale(
    zoom * Math.exp(-e.deltaY * 0.0015),
    e.clientX - origin.x,
    e.clientY - origin.y,
  );
};
const pointers = new Map();
let origin;
function position(e) {
  return { x: e.clientX - origin.x, y: e.clientY - origin.y };
}
surface.onpointerdown = (e) => {
  if (e.target.closest("#tools") || e.button !== 0 || pointers.size >= 2)
    return;
  if (!pointers.size) origin = center();
  surface.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, position(e));
  surface.classList.add("panning");
};
surface.onpointermove = (e) => {
  const previous = pointers.get(e.pointerId);
  if (!previous) return;
  const point = position(e);
  pointers.set(e.pointerId, point);
  if (pointers.size === 1) {
    x += point.x - previous.x;
    y += point.y - previous.y;
    fitted = false;
    draw();
    return;
  }
  // Only one pointer changes per event. Follow half its movement, then
  // zoom around the new midpoint to keep the same detail between the fingers.
  const [a, b] = pointers.values();
  const other = a === point ? b : a;
  const distance = (p) => Math.max(8, Math.hypot(p.x - other.x, p.y - other.y));
  const dx = (point.x - previous.x) / 2;
  const dy = (point.y - previous.y) / 2;
  x += dx;
  y += dy;
  scale(
    (zoom * distance(point)) / distance(previous),
    (point.x + other.x) / 2,
    (point.y + other.y) / 2,
  );
};
function releasePointer(e) {
  pointers.delete(e.pointerId);
  if (!pointers.size) surface.classList.remove("panning");
}
surface.onpointerup =
  surface.onpointercancel =
  surface.onlostpointercapture =
    releasePointer;
surface.ondblclick = (e) => {
  if (!e.target.closest("#tools")) fit();
};
export function cancelPreview() {
  pending++;
  cancelDiagram();
}
export function resetPreview() {
  cancelPreview();
  svg = "";
  if (img.src) URL.revokeObjectURL(img.src);
  img.removeAttribute("src");
  surface.hidden = true;
}
export function hasImage() {
  return !!svg;
}
export async function preview(text) {
  const token = ++pending;
  const source = await renderDiagram(text);
  const url = URL.createObjectURL(
    new Blob([source], { type: "image/svg+xml" }),
  );
  const next = new Image();
  next.src = url;
  try {
    await next.decode();
  } catch {
    URL.revokeObjectURL(url);
    throw Error(
      "Cannot display this SVG. Download the PlantUML to render it locally.",
    );
  }
  if (token !== pending) {
    URL.revokeObjectURL(url);
    return;
  }
  svg = source;
  if (img.src) URL.revokeObjectURL(img.src);
  img.onload = fit;
  img.src = url;
}
export function saveImage(stem, format) {
  if (!svg) return notice("Run the project first.");
  if (format === "svg") return download(stem + ".svg", svg, "image/svg+xml");
  if (format === "pdf") {
    window.print();
    return;
  }
  const canvas = document.createElement("canvas");
  const factor = Math.min(
    2,
    4096 / Math.max(img.naturalWidth, img.naturalHeight),
  );
  canvas.width = img.naturalWidth * factor;
  canvas.height = img.naturalHeight * factor;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "white";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  canvas.toBlob((blob) =>
    blob ? download(stem + ".png", blob) : notice("Could not encode PNG."),
  );
}
