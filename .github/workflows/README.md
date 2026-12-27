# GitHub Actions

Pull requests exercise the same tests and rendering jobs as the default branch.
All Actions dependencies use commit hashes. Dependabot checks them monthly.

| Workflow | Trigger | Result |
| --- | --- | --- |
| [00. Test](00-test.yml) | Pull request to main or master, manual run, or workflow 01 | Linux tests on Python 3.9, 3.12 and 3.14, Windows tests on 3.12, package checks and workflow 02 |
| [01. Test and coverage](01-test-and-coverage.yml) | Push to main or master, or manual run | Runs 00 and calls 03 only after success on the default branch |
| [02. Diagrams](02-puml-to-png.yml) | Workflow 00 or manual run | Compiles the controller for syntax and renders both examples and the two controller profiles locally |
| [03. Pages](03-deploy-website.yml) | Called by 01 | Publishes the gallery and reports from the same run to the github-pages environment |
| [10. Release](10-release.yml) | Manual run on main | Builds and tests the distribution, updates the release branch and tag, and attaches the tested packages to a GitHub release |
| [11. Publish to PyPI](11-pypi.yml) | Manual run on main | Verifies the selected release and uploads those packages to PyPI |

## Review a pull request

Open the test run and download **diagrams**. Extract the archive and open
`diagram_index.html` to compare the generated images and PlantUML text.
The **reports-Linux-3.12** artifact includes `test_reports/test_summary.html`,
JUnit XML, `coverage/htmlcov/index.html` and coverage XML. Reports expire
after seven days. The checks use read-only repository access.

To reproduce the reports locally, install the development dependencies and
PlantUML with Graphviz. Run from the repository root.

```sh
python -m pip install -e . -r requirements-dev.txt
bash scripts/run_tests_with_coverage.sh reports
python scripts/render_examples.py gallery
```

Use `--jar PATH` or the `PLANTUML_JAR` environment variable to select a
specific local PlantUML jar. Java must be on the path.

## Deploy reports

Set the Pages source to **GitHub Actions**. Run **01** from the default
branch to refresh the site manually. A failed test or diagram render blocks
publication. Generated reports stay in run artifacts and Pages. Only the Pages
job requests Pages and identity token write permissions.

## Release and publish

1. Run **10** from main after reviewing the checks. Leave `version_override`
   empty to use the version in `pyproject.toml`, which produces a tag such as
   `v2026.0.0`. For a release candidate, set it to a version such as
   `2026.0.0rc1`. An override only changes the release snapshot. Existing tags
   cannot be reused. The optional `release_notes` field accepts Markdown.
2. Review the tag, wheel, source distribution and `SHA256SUMS` on GitHub.
3. To publish that release, run **11** from main with the exact `tag`,
   including the leading `v`. The workflow compares the downloaded files with
   the checksums in the tag before using the repository secret `PYPI_TOKEN`.

Neither release workflow runs automatically on a push or pull request.
