import {
  BlobReader,
  BlobWriter,
  TextReader,
  Uint8ArrayWriter,
  ZipReader,
  ZipWriter,
} from "@zip.js/zip.js/lib/zip-core-native.js";
import {
  checkCount,
  checkPath,
  checkSize,
  ignored,
  limits,
  validateProject,
} from "./model.js";

const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
const binary =
  /\.(?:png|jpe?g|gif|webp|ico|woff2?|ttf|pdf|o|a|bin|so|dll|exe|gz|tar|7z|zip)$/i;

async function* walk(entry, prefix = "") {
  const path = prefix + entry.name;
  if (ignored(path)) {
    yield { path, skipped: true };
    return;
  }
  checkPath(path);
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) =>
      entry.file(resolve, reject),
    );
    yield { path, file };
  } else if (entry.isDirectory) {
    yield { path, directory: true };
    const reader = entry.createReader();
    // Chromium returns directories in batches of up to 100 entries.
    for (;;) {
      const entries = await new Promise((resolve, reject) =>
        reader.readEntries(resolve, reject),
      );
      if (!entries.length) break;
      for (const child of entries) yield* walk(child, path + "/");
    }
  }
}

async function* selections(input) {
  // The drop event's data store is only accessible during the event itself.
  // Capture the entire selection before the first await.
  const entries = Array.from(input.items || [])
    .filter((item) => item.kind === "file")
    .map((item) => item.webkitGetAsEntry?.() || item.getAsFile());
  const files = entries.length ? entries : Array.from(input.files || input);
  checkCount(files.length);
  for (const file of files) {
    if (!file)
      throw new Error("Cannot read the dropped file. Try the file picker.");
    if (file.isDirectory || file.isFile) yield* walk(file);
    else yield { path: file.webkitRelativePath || file.name, file };
  }
}

/** Accept a FileList, an array of Files, or a drop event's DataTransfer. */
export async function importFiles(input) {
  const files = {};
  const folders = [];
  const skipped = [];
  const seen = new Set();
  let total = 0;
  let archives = 0;
  let studio;
  let count = 0;

  async function add(path, directory, size, read) {
    checkCount(++count);
    if (ignored(path)) return skipped.push(path);
    checkPath(path);
    if (seen.has(path)) throw new Error(`Duplicate path in selection: ${path}`);
    seen.add(path);
    if (directory) return folders.push(path);
    if (binary.test(path)) return skipped.push(path);
    total = checkSize(path, size, total);
    const data = await read();
    if (data.includes(0)) return skipped.push(path);
    try {
      files[path] = decoder.decode(data);
    } catch (error) {
      if (!(error instanceof TypeError)) throw error;
      skipped.push(path);
    }
  }

  async function unpack(file) {
    archives += file.size;
    if (archives > limits.archive)
      throw new Error("ZIP selection exceeds 16 MiB.");
    const reader = new ZipReader(new BlobReader(file), {
      useWebWorkers: false,
      checkCrc32: true,
      checkOverlappingEntry: true,
      checkLocalFilename: true,
      // Some Windows ZIP tools use backslashes as separators. Normalize
      // before validation and duplicate detection, never after either check.
      normalizeFilename: (name) => name.replaceAll("\\", "/"),
      filenameValidation: "strict",
    });
    try {
      for await (const entry of reader.getEntriesGenerator()) {
        const path = entry.directory
          ? entry.filename.replace(/\/$/, "")
          : entry.filename;
        if (entry.encrypted || entry.symlink)
          throw new Error(
            `Encrypted files and symbolic links are unsupported: ${path}`,
          );
        // zip.js enforces this declared size during inflation, including for
        // entries with forged metadata. Never recursively unpack nested ZIPs.
        await add(path, entry.directory, entry.uncompressedSize, () =>
          entry.getData(new Uint8ArrayWriter()),
        );
      }
      // A ZIP comment carries only UI selections. Never import project IDs,
      // persisted flags or arbitrary object keys from an archive.
      if (reader.comment?.length && (input.files || input).length === 1) {
        try {
          const meta = JSON.parse(decoder.decode(reader.comment));
          if (meta.format === "c2puml-studio/1") {
            studio = {};
            for (const key of [
              "active",
              "root",
              "config",
              "transformations",
              "template",
            ]) {
              const value = meta[key];
              if (
                typeof value === "string" &&
                (!value || Object.hasOwn(files, value))
              )
                studio[key] = value;
            }
            if (typeof meta.diagram === "string") studio.diagram = meta.diagram;
            if (studio.config && typeof meta.profile === "string")
              studio.profile = meta.profile;
          }
        } catch {
          /* Other tools may write unrelated ZIP comments. */
        }
      }
    } catch (error) {
      throw new Error(`Cannot import ${file.name}: ${error.message}`, {
        cause: error,
      });
    } finally {
      await reader.close();
    }
  }

  for await (const { path, file, directory } of selections(input)) {
    if (/^[^/]+\.zip$/i.test(path) && file && !ignored(path))
      await unpack(file);
    else
      await add(
        path,
        directory,
        file?.size,
        async () => new Uint8Array(await file.arrayBuffer()),
      );
  }
  return validateProject({
    files,
    folders,
    skipped,
    ...(studio ? { studio } : {}),
  });
}

export async function exportZip(project) {
  const { files, folders } = validateProject(project);
  const writer = new ZipWriter(new BlobWriter("application/zip"), {
    useWebWorkers: false,
  });
  for (const path of folders)
    await writer.add(path + "/", undefined, { directory: true });
  for (const [path, text] of Object.entries(files))
    await writer.add(path, new TextReader(text));
  if (typeof project.active !== "string") return writer.close();
  const { active, config, transformations, template, profile, root } = project;
  const comment = new TextEncoder().encode(
    JSON.stringify({
      format: "c2puml-studio/1",
      diagram: project.diagram,
      active,
      config,
      transformations,
      template,
      profile,
      root,
    }),
  );
  return writer.close(comment);
}
