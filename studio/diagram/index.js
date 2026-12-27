// One renderer per preview. Superseded or runaway renders must never block
// the editor or overwrite a more recent result.
let worker;
let cancel;

function dispose() {
  worker?.terminate();
  worker = undefined;
  cancel = undefined;
}

export function cancelDiagram() {
  cancel?.();
}

export async function renderDiagram(puml) {
  cancelDiagram();
  if (puml.length > 1024 * 1024 || new Blob([puml]).size > 1024 * 1024) {
    throw new Error(
      "Diagram exceeds the 1 MiB preview limit. Download the PlantUML instead.",
    );
  }
  if (
    /^[ \t]*!(?:include|import|theme\b.*[ \t]from[ \t])|%load_(?:json|yaml)\(|<img[:\s]/im.test(
      puml,
    )
  ) {
    throw new Error(
      "External includes, data and images are disabled in local previews.",
    );
  }
  worker ??= new Worker(
    new URL(
      "diagram/worker.js" + new URL(import.meta.url).search,
      document.baseURI,
    ),
    {
      type: "module",
    },
  );
  const current = worker;
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(
      () => fail(new Error("PlantUML preview exceeded 20 seconds.")),
      20000,
    );
    function fail(error) {
      clearTimeout(timeout);
      if (current === worker) dispose();
      reject(error);
    }
    cancel = () => fail(new DOMException("Rendering canceled", "AbortError"));
    current.onerror = (event) =>
      fail(new Error(event.message || "Cannot load the PlantUML renderer."));
    current.onmessage = ({ data }) => {
      clearTimeout(timeout);
      if (current !== worker) return;
      current.onerror = current.onmessage = null;
      cancel = undefined;
      if (data.error) reject(new Error(data.error));
      else resolve(data.svg);
    };
    current.postMessage(puml);
  });
}
