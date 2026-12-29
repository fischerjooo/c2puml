# Real-project qualification

[Latest successful main report](https://fischerjooo.github.io/c2puml/benchmarks/) ·
[JSON](https://fischerjooo.github.io/c2puml/benchmarks/results.json) ·
[CI runs](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml)

Every pull request and main build runs the four cases below in workflow 02.
Workflow 10 repeats the native checks on the versioned wheel before tagging.
Open the run summary or download the upstream qualification artifact within
30 days. The report identifies the tested commit and machine. Compare like
profiles on similar hosts.

| Pinned inputs | What must match | Median limit |
| --- | --- | --- |
| Lua 5.4.7, 61 C and header files, overview | 154 public names from GCC preprocessing of lua.h, lauxlib.h and lualib.h | 2 s |
| SQLite 3.46.1, sqlite3.h only, empty defines | 291 names paired with return types from GCC auxiliary declarations | 1.5 s |
| zlib 1.3.1, 26 core files, default Linux profile | 152 definitions and 60 root-to-header memberships | 1.5 s |
| nanopb 0.4.9.1, 7 core files, small profile | 78 definitions and 8 root-to-header memberships | 0.75 s |

For each zlib and nanopb source, compare function definitions with text symbols
in GCC objects at -O0 and diagram header targets with GCC -MM dependencies.
These are transitive sets per root. They do not check every intermediate edge.
The [manifest](../scripts/qualify.py) pins archives, SHA-256 hashes and profiles.
The [compiler checks](../scripts/upstream_gcc.py) define the exact comparison sets.
Lua internal declaration wrappers can still require preprocessing. These checks
do not cover arbitrary macro expansion, all upstream build options, FreeRTOS or Bosch.

Missing and extra entries fail qualification. Precision divides matches by
detected entries, recall divides matches by expected entries and F1 is their
harmonic mean. The API must repeat the same diagrams, CLI output must match
byte for byte and its freshness check must pass. Chromium loads the candidate
wheel in a separate worker and compares all 53 diagrams. Its single worker
timings are informational. The public Studio keeps its released wheel.

## Timing and reproduction

One worker per case measures configuration load through parsing, transformation
and in-memory rendering. One warmup precedes five wall-clock samples. LOC/s
uses physical input lines including comments and blanks divided by median
seconds. Peak RSS is the Python process high-water mark through measurement.
Downloads, GCC, CLI startup and browser checks are outside the timed interval.
The limits allow roughly an order of magnitude over initial shared-host medians
of 168, 54, 87 and 26 ms. Only the median gates speed.

On x86-64 Linux with GCC, binutils, curl and a clean Python 3.12 environment,
run from the repository root.

```sh
python -m pip wheel --no-deps . -w dist
python -m pip install dist/c2puml-*.whl
python scripts/qualify.py --cache ~/.cache/c2puml
python scripts/qualify.py --offline --browser /tmp/corpus.json
```

Use an empty dist directory. The first run downloads verified archives.
Offline mode requires the same cache. A checksum mismatch fails even on a
cache hit. Remove the named corrupt entry before retrying. The JSON report
defaults to qualification.json. Keep the temporary corpus private to the run.

With the [Studio build](../studio/README.md) and Playwright Chromium installed,
run the candidate comparison from the same shell.

```sh
export C2PUML_CORPUS=/tmp/corpus.json
export C2PUML_REPORT="$PWD/qualification.json"
C2PUML_WHEEL=$(realpath dist/c2puml-*.whl)
export C2PUML_WHEEL
(cd studio && npx playwright test upstream.spec.js)
```

The [view script](../scripts/upstream_views.py) generates smaller views of Lua
library entry points, SQLite statement operations and nanopb dependencies.
The report includes Lua's MIT and nanopb's zlib notices. SQLite is public
domain and zlib uses the zlib license. No upstream source tree is shipped.
