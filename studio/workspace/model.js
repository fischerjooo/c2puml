// Project paths are relative POSIX paths, with no trailing slash on directories.
// Every mutation produces a complete project or throws before modifying the caller.
const MiB = 1024 * 1024;
export const limits = {
  file: MiB,
  total: 8 * MiB,
  entries: 1000,
  archive: 16 * MiB,
};
const encoder = new TextEncoder();
const invalidPart = /[\\:*?"<>|\u0000-\u001f\u007f]|[. ]$/u;
const reserved = /^(?:aux|con|prn|nul|com[1-9]|lpt[1-9])(?:\.|$)/i;
const ignorePart =
  /^(?:\.git|\.svn|\.hg|node_modules|__MACOSX|\.DS_Store|\.env(?:\..*)?)$/i;
export const ignored = (path) =>
  path.split("/").some((part) => ignorePart.test(part));

export function checkPath(path) {
  const parts = path.split("/");
  if (
    !path ||
    path.length > 512 ||
    parts.length > 32 ||
    ignored(path) ||
    parts.some(
      (part) =>
        !part ||
        part.length > 255 ||
        invalidPart.test(part) ||
        reserved.test(part) ||
        part === "__proto__" ||
        part !== part.trim() ||
        /[\ud800-\udfff]/u.test(part),
    )
  ) {
    throw new Error(
      `Invalid or reserved project path “${path.slice(0, 100)}”. Use a relative path such as src/motor.c.`,
    );
  }
}

export function checkSize(path, size, total) {
  if (size > limits.file)
    throw new Error(`${path} exceeds the 1 MiB file limit.`);
  if (size + total > limits.total)
    throw new Error("Project exceeds 8 MiB of text.");
  return size + total;
}

export function checkCount(count) {
  if (count > limits.entries)
    throw new Error("Limit of 1,000 files and folders exceeded.");
}

export function validateProject(project) {
  const { files, folders = [] } = project;
  const paths = Object.keys(files);
  const dirs = new Set(folders);
  let bytes = 0;
  checkCount(paths.length + dirs.size);
  for (const path of [...paths, ...dirs]) {
    checkPath(path);
    let parent = path;
    while (parent.includes("/")) {
      parent = parent.slice(0, parent.lastIndexOf("/"));
      if (dirs.has(parent)) break;
      dirs.add(parent);
    }
    checkCount(paths.length + dirs.size);
  }
  for (const path of paths) {
    if (dirs.has(path))
      throw new Error(`“${path}” cannot be both a file and a folder.`);
    const value = files[path];
    if (
      typeof value !== "string" ||
      value.includes("\0") ||
      /[\ud800-\udfff]/u.test(value)
    )
      throw new Error(`“${path}” must be UTF-8 text.`);
    bytes = checkSize(
      path,
      value.length > limits.file ? value.length : encoder.encode(value).length,
      bytes,
    );
  }
  return { ...project, files: { ...files }, folders: [...dirs].sort() };
}

export function mergeFiles(project, imported, overwrite = false) {
  const conflicts = Object.keys(imported.files).filter((path) =>
    Object.hasOwn(project.files, path),
  );
  if (conflicts.length && !overwrite) {
    throw Object.assign(new Error(`File already exists: ${conflicts[0]}`), {
      conflicts,
    });
  }
  return validateProject({
    ...project,
    files: { ...project.files, ...imported.files },
    folders: [...(project.folders || []), ...(imported.folders || [])],
  });
}

function exists(project, path) {
  return Object.hasOwn(project.files, path) || project.folders.includes(path);
}

export function addPath(project, path, isFolder = false, text = "") {
  const base = validateProject(project);
  if (exists(base, path)) throw new Error(`“${path}” already exists.`);
  return mergeFiles(
    base,
    isFolder ? { files: {}, folders: [path] } : { files: { [path]: text } },
  );
}

const within = (path, root) => path === root || path.startsWith(root + "/");

export function deletePath(project, path) {
  const base = validateProject(project);
  if (!exists(base, path)) throw new Error(`“${path}” does not exist.`);
  for (const name of Object.keys(base.files)) {
    if (within(name, path)) delete base.files[name];
  }
  base.folders = base.folders.filter((name) => !within(name, path));
  return base;
}

export function movePath(project, from, to, duplicate = false) {
  const base = validateProject(project);
  checkPath(to);
  if (!exists(base, from)) throw new Error(`“${from}” does not exist.`);
  if (exists(base, to)) throw new Error(`“${to}” already exists.`);
  if (within(to, from))
    throw new Error("Choose a destination outside the original path.");
  const rename = (name) => to + name.slice(from.length);
  const files = Object.fromEntries(
    Object.entries(base.files)
      .filter(([name]) => within(name, from))
      .map(([name, text]) => [rename(name), text]),
  );
  const folders = base.folders.filter((name) => within(name, from)).map(rename);
  return mergeFiles(duplicate ? base : deletePath(base, from), {
    files,
    folders,
  });
}
