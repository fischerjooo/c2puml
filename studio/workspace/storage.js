import { validateProject } from "./model.js";

let connection;

function open() {
  if (!connection) {
    connection = new Promise((resolve, reject) => {
      const request = indexedDB.open("c2puml-studio", 1);
      request.onupgradeneeded = () => {
        request.result.createObjectStore("projects", { keyPath: "id" });
        request.result.createObjectStore("summaries", { keyPath: "id" });
      };
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => {
          db.close();
          connection = null;
        };
        db.onclose = () => {
          connection = null;
        };
        resolve(db);
      };
      request.onerror = () => reject(request.error);
    }).catch((error) => {
      connection = null;
      throw error;
    });
  }
  return connection;
}

// Commit the file snapshot and its small project picker entry atomically.
// A quota failure must leave the previous version of both intact.
async function transaction(mode, operation) {
  const db = await open();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(["projects", "summaries"], mode);
    tx.onabort = () =>
      reject(tx.error || new Error("Local storage operation was cancelled."));
    try {
      const request = operation(
        tx.objectStore("projects"),
        tx.objectStore("summaries"),
      );
      tx.oncomplete = () => resolve(request?.result);
    } catch (error) {
      tx.abort();
      reject(error);
    }
  });
}

export async function saveProject(project) {
  const snapshot = structuredClone(validateProject(project));
  const { id, name } = snapshot;
  if (!id || !name) throw new Error("A project needs an ID and a name.");
  const updatedAt = Date.now();
  return transaction("readwrite", (projects, summaries) => {
    projects.put({ ...snapshot, updatedAt });
    summaries.put({ id, name, updatedAt });
  });
}

export async function listProjects() {
  const projects = await transaction("readonly", (_, summaries) =>
    summaries.getAll(),
  );
  return projects.sort((a, b) => b.updatedAt - a.updatedAt);
}

export async function loadProject(id) {
  const project = await transaction("readonly", (projects) => projects.get(id));
  return project && validateProject(project);
}

export function deleteProject(id) {
  return transaction("readwrite", (projects, summaries) => {
    projects.delete(id);
    summaries.delete(id);
  });
}
