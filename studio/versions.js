import { $, el, button, modal } from "./ui.js";

export function versionInfo(saveBeforeReload) {
  const versions = $("#versions");
  const current = versions.dataset.build;
  let checking;
  let lastCheck = 0;

  async function check() {
    if (checking) return checking;
    lastCheck = Date.now();
    const url = new URL("version.json", document.baseURI);
    url.searchParams.set("check", String(lastCheck));
    checking = fetch(url, { cache: "no-store", referrerPolicy: "no-referrer" })
      .then(async (response) => {
        if (!response.ok) return null;
        const data = await response.json();
        if (
          !/^[a-f0-9]{12}$/.test(data.build) ||
          !/^\d+\.\d+\.\d+$/.test(data.version)
        )
          return null;
        const changed = data.build !== current;
        versions.classList.toggle("available", changed);
        versions.title = changed
          ? "Studio update available"
          : "Versions and updates";
        return data;
      })
      .catch(() => null)
      .finally(() => {
        checking = null;
      });
    return checking;
  }

  versions.onclick = async () => {
    const d = modal("Versions and updates");
    const editor = el("strong", "", $("#studioVersion").textContent);
    const build = el("span", "", "Build " + current);
    const library = el(
      "a",
      "",
      $("#version").textContent + " · Python library",
    );
    library.href = "https://pypi.org/project/c2puml/";
    library.target = "_blank";
    library.rel = "noopener";
    const details = el("div", "versionDetails");
    const state = el("p", "", "Checking for updates…");
    state.setAttribute("role", "status");
    details.append(editor, build, library, state);
    d.append(details);
    const latest = await check();
    if (!details.isConnected || !d.open) return;
    if (!latest) {
      state.textContent =
        "Could not check for updates. Reopen this panel when online.";
      return;
    }
    const changed = latest.build !== current;
    state.textContent = changed
      ? "Available now · Studio " + latest.version + " · Build " + latest.build
      : "This is the latest Studio build.";
    if (changed) {
      const reload = button(
        "Save and update",
        "RotateCcw",
        async () => {
          reload.disabled = true;
          if (!(await saveBeforeReload())) {
            state.textContent =
              "Your project could not be saved. Export a ZIP before refreshing.";
            reload.disabled = false;
            return;
          }
          // Keep history.state so an example link reopens its edited local copy.
          const url = new URL(location.href);
          url.searchParams.set("build", latest.build);
          history.replaceState(history.state, "", url);
          location.reload();
        },
        "primary",
      );
      details.append(reload);
    }
    details.append(
      el(
        "small",
        "",
        "Saved projects keep their files. Open Examples for a fresh copy.",
      ),
    );
  };

  check();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && Date.now() - lastCheck > 60000) check();
  });
}
