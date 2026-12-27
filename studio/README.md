# [c2puml Studio](https://fischerjooo.github.io/c2puml/playground/)

The first visit opens an editable motor controller. Change a field in
`include/motor.h` and watch the diagram update. Click **PlantUML** to inspect
the generated text, **Model** to inspect the transformed JSON, or **CLI & Python**
to reproduce the run outside the browser.

On a touchscreen, open **Output → Diagram** and spread two fingers to zoom
in or pinch them together to zoom out. Drag with one finger to pan. Tap the
percentage for actual size or the **Fit diagram** icon to see the whole view.

## Check your version

The footer shows the **Studio** editor version and the **c2puml** Python
version independently. Tap it to check the published build. **Save and
update** saves the active project and loads the new assets. If an older
AUTOSAR example is saved locally, **Open updated example** opens the
new files in a separate project. **Keep saved copy** preserves your current
workspace. You can always reopen it under **Open saved project**.

## Start a project

- Click the project name and select **New project** for an empty workspace.
  Create a file such as `include/motor.h` with the file-plus icon. Parent folders
  are created automatically. Try `int start(unsigned int rpm);`.
- Choose **Import** to add files, a folder or a ZIP at any time. Drop files
  directly onto the workspace to add them to the current project. **Import as
  new project** keeps the old project separate. Conflicts require confirmation.
- **Examples** opens a fresh copy. The project menu can reset an example, rename
  or duplicate the current project, and reopen saved projects. On narrow screens
  use **Files**, **Editor**, **Output** and the overflow menu.
- Right-click an explorer entry or use its **…** menu to rename, move,
  duplicate, delete or download it. Changing a path does not rewrite C includes,
  YAML references or Jinja imports.

## Explore the AUTOSAR Crypto Stack

[Open the architecture](https://fischerjooo.github.io/c2puml/playground/?example=autosar)
or [inspect the job types](https://fischerjooo.github.io/c2puml/playground/?example=autosar&profile=types).
Use the **Profile** selector above the preview to change views. You can bookmark
or share the URL for any built-in profile. The
[example sources](../examples/autosar/) are editable, including the C code,
headers, configuration and Jinja layouts. Opening a link creates a separate
project. Reloading that tab resumes its saved copy. Local edits stay in your browser.

To see what a source edit does, remove `#include "CryIf.h"` from `Csm/Csm.c`.
The corresponding arrow disappears from **architecture**. Restore the line
to put it back. The diagram shows includes and declarations. It cannot
determine call order or prove that a callback ran.

## Apply a transformation file

C files can run on their own. Use **Configure → Transformation file** to
apply optional YAML or JSON rules, with or without a project configuration.
For example, open the AUTOSAR **types** profile, select
`transformations.yaml` and click **Apply**. The resulting `Job` refers to
`JobConfig` and `JobAction`. Select **No additional transformations** to see
the original names. The C files stay unchanged.

Use **New file → Standalone transformations** to create a rules file, or
choose **Use transformations** in an existing file's menu. A single imported
`transformations.yaml`, `.yml` or `.json` is selected automatically when
there is no configuration or existing selection. The separate file runs after
any rules in the active configuration and profile. **CLI & Python** includes
the same selection for local builds.

## Choose a view

The root selector overrides configured roots for the run. With no roots set,
the package normally selects C files. Studio selects all roots for header-only
projects. If a configuration specifies source folders, add new files there or
edit the folders in **Configure → Edit config**. YAML paths are relative to the
entry file. Use the config file's **Form** and **Code** views interchangeably.
The form edits the selected profile or base options and only shows local
settings and defaults for externally inherited values.

Use **Configure** to choose a configuration file, profile or template. For an
example, open **Telemetry packet**, then choose the **timestamped** profile.
To build a layout from scratch use **New file → Jinja diagram template**.
The [template guide](../docs/puml_template.md) describes the available data.
Turn off **Live** to work manually. **Ctrl/Cmd + Enter** runs the project.
Click a problem with a file location to jump there. A failed run leaves the
last valid preview marked as previous. Tree-sitter warnings are best effort.
Use a compiler for complete C validation.

## Save and share

Studio saves workspaces to IndexedDB in this browser profile. Clearing site
data or closing private browsing can remove them. Export a **Project ZIP** for
a backup. A ZIP comment records the selected configuration, root, profile,
transformation file and template for a new or empty Studio project. The files are ordinary text files
and can be extracted without Studio. Export the current SVG, PNG, PlantUML,
JSON or Python recipe, print to PDF, or download all PlantUML files together.

The browser fetches static assets from the site. Processing takes place on
your device. There is no project upload or remote diagram server. As with other
GitHub Pages applications, browser storage is shared by origin. Review untrusted
projects and their configuration before running commands on your own machine.
Imported scripts are treated as text. The Python and CLI recipes run locally
after export.

## Browser requirements and limits

Use a recent desktop Chromium browser for the tested feature set. Studio needs
WebAssembly, module workers, OffscreenCanvas and native compression streams.
The first load downloads the Python runtime, grammar and renderer. Folder access
varies by browser. ZIP import works without folder access.

- UTF-8 text up to 1 MiB per file, 8 MiB total, and 1,000 files and folders.
  ZIP selections can be up to 16 MiB. Binary files, dependency directories,
  version control metadata and environment files are skipped. Nested archives
  are not unpacked. Unsafe paths, encrypted entries and symlinks are rejected.
- One worker runs the released c2puml wheel in Pyodide with `jobs=1`.
  [The binding adapter](runtime/tree_sitter.py) maps Python Tree-sitter calls
  and UTF-8 offsets to the WebAssembly runtime and C grammar. The library owns
  parsing, configuration, transformations and generation. Generation stops after
  60 seconds. The status timer measures the worker call including staging,
  excluding initial downloads and SVG rendering.
- A separate worker runs the browser build of PlantUML. Remote includes,
  linked images and external libraries are disabled. The preview accepts
  up to 1 MiB of PlantUML, 8 MiB of SVG and 8,192 pixels per side, with a
  20-second timeout. SVG exports keep passive geometry and text. PNG exports
  use a white background and at most 4,096 pixels per side. Download PlantUML
  for desktop rendering if the preview cannot display your layout.

## Develop and verify

Use Node 24 and Python 3.12 from this directory.

```sh
npm ci --ignore-scripts
npm run build
npx playwright install --with-deps chromium --only-shell
npm test
npm run serve
```

Open <http://127.0.0.1:4173/>. To use an existing local Chromium executable,
set `CHROMIUM_PATH` before running tests. Unit tests cover configuration,
project operations, storage and archives. Chromium tests exercise real edits,
imports, downloads, diagnostics and the mobile layout. Four browser outputs
must match the native [golden files](../tests/golden/) byte for byte.

`npm run build` uses the pinned release in `wheel.json`.
`npm run build:latest` resolves the current stable PyPI version and checks
the wheel against `SHA256SUMS` from its Git release tag. The Pages workflow
uses that command and deploys the tested `dist/` under `playground/`.
Runtime dependencies are served from the same directory. Rebuild after a
release to test compatibility before publishing updated assets.

Each build writes a content ID to `version.json` and uses it on the editor,
stylesheet, workers and Python package URLs. A changed build prompts the
user to update. The version check reads only a same-origin manifest.
When publishing a Studio release, update the version in `package.json`,
its lockfile and the README links together. Keep the minimum tested PyPI
version and its GitHub wheel checksum in `wheel.json`. A stale PyPI index
cannot select an older version than this pin.
