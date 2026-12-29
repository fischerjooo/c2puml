# GitHub Actions

Pull requests exercise the same tests and rendering jobs as the default branch.
All Actions dependencies use commit hashes. Dependabot checks them monthly.

| Workflow | Trigger | Result |
| --- | --- | --- |
| [00. Test](00-test.yml) | Pull request to main or master, manual run, or workflow 01 | Linux tests on every Python version from 3.9 through 3.14, Windows tests on 3.12, package checks and workflow 02 |
| [01. Test and coverage](01-test-and-coverage.yml) | Push to main or master, successful workflow 11, or manual run | Runs 00 and calls 03 only after success on the default branch |
| [02. Diagrams](02-puml-to-png.yml) | Workflow 00 or manual run | Checks 4,281 C declarators against GCC, checks both telemetry builds, renders the gallery, validates the guides and tests Studio in Chromium |
| [03. Pages](03-deploy-website.yml) | Called by 01 | Publishes the gallery and reports from the same run to the github-pages environment |
| [10. Release](10-release.yml) | Manual run on main | Builds and tests the distribution, updates the release branch and tag, and attaches the tested packages to a GitHub release |
| [11. Publish to PyPI](11-pypi.yml) | Manual run on main | Verifies the selected release and uploads those packages to PyPI |

Workflows 02 and 10 verify [pinned upstream C projects](../../docs/benchmarks.md)
and archive the qualification JSON. Both verify cached source archives by SHA-256.

Workflow 02 caches the PlantUML jar by version and SHA-256. Each run
verifies the restored file. A miss or invalid file triggers a Maven Central
download, verified before use. Delete a corrupt cache entry in Actions to
allow a fresh save under the same key.

## Review a pull request

Open the **00. Test** run and download **diagrams**. Extract the archive and open
`diagram_index.html` to compare the generated images and PlantUML text.
The **guides** artifact contains the documentation and the tested
[Studio playground](../../studio/README.md). Serve it over HTTP to run
the WebAssembly modules. Studio builds with the latest stable PyPI wheel
verified against the corresponding release tag. Workflow **01** refreshes
the site after workflow **11** succeeds. Rerun **01** manually to refresh
the playground if the package index was still updating during deployment.
Place the unpacked diagrams under `artifacts/output_example/` beside `index.html`
to preview the site locally. The **reports-Linux-3.12** artifact includes `test_reports/test_summary.html`,
JUnit XML, `coverage/htmlcov/index.html` and coverage XML. Reports expire
after seven days. The checks use read-only repository access.

The Linux 3.12 job builds a source distribution and then a wheel from it.
It compares shipped source files, scripts, documentation, examples and tests
with the Git checkout. It runs the packaged tests against the installed wheel
and checks CLI startup, dependencies, type annotations and combined
line and branch coverage (minimum 90%). Other platforms
install directly from the checkout and exercise the CLI against the
committed public API diagram. For a downstream pipeline, see the
[CI integration guide](../../docs/ci.md).

## Reproduce the checks

To reproduce the reports locally, install the development dependencies and
PlantUML with Graphviz. Run from the repository root.

```sh
python -m pip install -e . -r requirements-dev.txt
bash scripts/run_tests_with_coverage.sh reports
python scripts/check_declarators.py
python scripts/render_examples.py site/artifacts/output_example
python .github/pages/build.py site --gallery site/artifacts/output_example
```

Open `site/index.html` to check the guides. The build rejects missing local
links, section anchors and diagram assets. Deployment downloads these same
pages and adds the test and coverage reports under `site/artifacts/`.

Use `--jar PATH` or the `PLANTUML_JAR` environment variable to select a
specific local PlantUML jar. Java must be on the path. Only diagrams from
the current run appear in the gallery. To render your own top-level PlantUML
files in a directory, run `python scripts/render_examples.py diagrams --existing`.

For the package checks, start with a clean Git checkout, a fresh virtual
environment and an empty or absent `dist/`. The helper installs the wheel
and creates the unpack directory. Run these commands in Bash.

```sh
python -m pip install -r requirements-dev.txt
bash scripts/check_dist.sh reports-sdist
python scripts/check_tests_mapping.py
(cd reports-sdist && python -m pytest -q)
```

## Deploy reports

Set the Pages source to **GitHub Actions**. Run **01** from the default
branch to refresh the site manually. A failed test or diagram render blocks
publication. Generated reports stay in run artifacts and Pages. Only the Pages
job requests Pages and identity token write permissions.

Each deployment attempt uploads a separate `github-pages-<attempt>` archive.
The job uses read access to Actions to verify that the run lists the new
archive ID before publishing. If deployment fails, rerun the failed job
to reuse the verified reports and diagrams from that run.

## Release and publish

1. Run **10** from main after reviewing the checks. The workflow verifies
   that the latest **01** run for the exact main commit succeeded. Leave `version_override`
   empty to use the version in `pyproject.toml`, which produces a tag such as
   `v2026.0.0`. For a release candidate, set it to a version such as
   `2026.0.0rc1`. An override only changes the release snapshot. Existing tags
   cannot be reused. The optional `release_notes` field accepts Markdown.
2. Workflow **10** runs the same distribution checks as the Linux test job
   and reruns the packaged tests under Python 3.13. It pushes the release
   branch and tag atomically before creating the GitHub release. Review its
   wheel, source distribution and `SHA256SUMS`.
3. To publish that release, run **11** from main with the exact `tag`,
   including the leading `v`. The workflow compares the downloaded files with
   the checksums in the tag before using the repository secret `PYPI_TOKEN`.
   It then verifies the filenames and SHA-256 digests on the public PyPI index.

For a new stable release, update `version` in `pyproject.toml` and
`__version__` in `src/c2puml/__init__.py` together. The installed package,
CLI and Python API must agree. Choose a version above the previous PyPI
release so pip recognizes the upgrade. Workflow **11** uses the tested
release packages directly. It does not rebuild or accept a branch name.

### Recover an interrupted publication

If the tag was pushed but GitHub release creation failed, download the
`release-<tag>-<attempt>` artifact from **10** within 14 days. Compare its
`SHA256SUMS` with the file in the tag and verify both distributions with
`sha256sum -c ../SHA256SUMS` from the extracted `dist` directory. Complete
the GitHub release on that tag using the verified packages, checksums and
release notes. Preserve the original tag and files.

For a partial PyPI upload, compare any published files with the tagged
checksums first. Rerun **11** on the same tag if they match. The preflight rejects yanked or conflicting files. Matching
filenames are skipped and both public hashes must pass the final check.
If any digest differs, stop and investigate before publishing a new version.

Neither release workflow runs automatically on a push or pull request.
