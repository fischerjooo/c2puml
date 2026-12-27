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
  if (!img.naturalWidth || !surface.clientWidth) return;
  fitted = true;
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
  const next = Math.max(0.02, Math.min(8, value));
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
surface.onwheel = (e) => {
  e.preventDefault();
  const box = img.parentNode.getBoundingClientRect();
  scale(
    zoom * Math.exp(-e.deltaY * 0.0015),
    e.clientX - box.left - box.width / 2,
    e.clientY - box.top - box.height / 2 + 14,
  );
};
let drag;
surface.onpointerdown = (e) => {
  if (e.target.closest("#tools") || e.button !== 0) return;
  surface.setPointerCapture(e.pointerId);
  drag = [e.clientX - x, e.clientY - y];
  surface.classList.add("panning");
};
surface.onpointermove = (e) => {
  if (drag && surface.hasPointerCapture(e.pointerId)) {
    x = e.clientX - drag[0];
    y = e.clientY - drag[1];
    fitted = false;
    draw();
  }
};
surface.onlostpointercapture = () => {
  drag = null;
  surface.classList.remove("panning");
};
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
